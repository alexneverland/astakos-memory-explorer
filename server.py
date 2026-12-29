"""Astakos Memory Explorer — local, read-only companion (schema 3)."""
from __future__ import annotations
import argparse
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import math
import os
from pathlib import Path
import runpy
import secrets
import sqlite3
import time
import webbrowser

import bridge_reader
import recall_trace_reader

ROOT = Path(__file__).resolve().parent
DEFAULT_HOME = Path(os.environ.get("LOCALAPPDATA", str(Path.home()))) / "hermes"
LIMIT = 3000
ACTIVITY_LIMIT = 300
METRIC_EVENTS_LIMIT = 200
UPCOMING_EXPIRY_DAYS = 7
FEEDBACK_KINDS = frozenset({"helpful", "irrelevant", "outdated"})
OWNER_LINK_TRANSPORTS = frozenset({"desktop", "local", "telegram", "whatsapp"})
KNOWN_OWNER_CHANNELS = frozenset({"desktop", "telegram", "whatsapp"})
RELATIONSHIP_QUALITY_KEYS = (
    "proposed",
    "validated",
    "evidence_validated",
    "persisted",
    "unchanged",
    "duplicate_add",
    "rejected_evidence",
    "rejected_conflict",
    "rejected_identity",
    "rejected_limit",
    "rejected_secret",
    "rejected_shape",
    "rejected_value",
    "recalled_1_hop",
    "recalled_2_hop",
)
RECALL_AVAILABLE_FIELDS = (
    "facts.recall_count",
    "facts.last_recalled_at",
    "curator_metrics.relationship:recalled_1_hop",
    "curator_metrics.relationship:recalled_2_hop",
)
RECALL_UNAVAILABLE_FIELDS = (
    "per_turn_retrieved_fact_ids",
    "retrieval_method",
    "semantic_and_lexical_scores",
    "traversed_relationship_paths",
    "ranking_and_selection_outcomes",
)
STATIC_ASSETS = {
    "/": ("index.html", "text/html; charset=utf-8"),
    "/app.js": ("app.js", "text/javascript; charset=utf-8"),
    "/style.css": ("style.css", "text/css; charset=utf-8"),
}

def instant(value):
    dt = datetime.fromisoformat(value)
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)

def current(start, end, now):
    try:
        t = instant(now)
        return instant(start) <= t and (end is None or t < instant(end))
    except (ValueError, TypeError, OverflowError):
        return False

def effective(row, now):
    if row["status"] != "active":
        return row["status"]
    if current(row["valid_from"], row["valid_until"], now):
        return "active"
    try:
        return "future" if instant(row["valid_from"]) > instant(now) else "expired"
    except (ValueError, TypeError, OverflowError):
        return "expired"


def _parse_json_id_list(raw) -> list[str]:
    if not raw or not isinstance(raw, str):
        return []
    try:
        data = json.loads(raw)
    except (ValueError, TypeError):
        return []
    if not isinstance(data, list):
        return []
    out: list[str] = []
    seen: set[str] = set()
    for item in data:
        if isinstance(item, str):
            val = item.strip()
            if val and val not in seen:
                seen.add(val)
                out.append(val)
    return out


def _temporal_meta(valid_from, valid_until, status: str, now_dt: datetime) -> dict:
    """Compute honest temporal metadata without inferring permanent validity from unset/invalid timestamps."""
    vf_dt = bridge_reader.parse_instant(valid_from)
    vu_empty = valid_until is None
    vu_dt = None if vu_empty else bridge_reader.parse_instant(valid_until)
    vf_valid = vf_dt is not None
    vu_state = "unset" if vu_empty else ("valid" if vu_dt is not None else "invalid")
    timestamp_invalid = (not vf_valid) or (vu_state == "invalid")
    expiring_soon = False
    days_until_expiry = None
    starts_in_days = None
    if status != "active":
        temporal_state = status
    elif timestamp_invalid:
        temporal_state = "invalid_timestamp"
    elif vf_dt > now_dt:
        temporal_state = "future"
        starts_in_days = round((vf_dt - now_dt).total_seconds() / 86400.0, 2)
    elif vu_dt is not None and now_dt >= vu_dt:
        temporal_state = "expired"
    else:
        temporal_state = "active"
        if vu_dt is not None:
            remaining_days = (vu_dt - now_dt).total_seconds() / 86400.0
            days_until_expiry = round(remaining_days, 2)
            expiring_soon = vu_dt <= (now_dt + timedelta(days=UPCOMING_EXPIRY_DAYS))
    return {
        "valid_from_valid": vf_valid,
        "valid_until_state": vu_state,
        "timestamp_invalid": timestamp_invalid,
        "temporal_state": temporal_state,
        "expiring_soon": expiring_soon,
        "days_until_expiry": days_until_expiry,
        "starts_in_days": starts_in_days,
    }

@dataclass(frozen=True)
class OwnerInspectionScope:
    """Dedicated local read-only owner-wide scope (NOT a conversational channel)."""

    profile_id: str
    owner_user_id: str
    verified_channels: frozenset[str]

    @property
    def scope_label(self) -> str:
        return "Owner-wide • " + ", ".join(sorted(self.verified_channels))


def _load_validated_owner_links(home: Path) -> tuple[dict[str, dict[str, str]], str]:
    """Validate owner-links.json strictly fail-closed and return (links, primary_owner)."""
    path = Path(home) / "astakos_memory" / "owner-links.json"
    links = json.loads(path.read_text(encoding="utf-8-sig"))
    if not isinstance(links, dict):
        raise ValueError("owner-links.json must be a mapping.")
    cleaned: dict[str, dict[str, str]] = {}
    for transport, mapping in links.items():
        if transport not in OWNER_LINK_TRANSPORTS or not isinstance(mapping, dict):
            raise ValueError(f"Invalid owner-links transport: {transport!r}")
        ch_map: dict[str, str] = {}
        for actor, owner in mapping.items():
            if (
                not isinstance(actor, str) or not actor or actor != actor.strip()
                or actor.startswith("bot:")
                or not isinstance(owner, str) or not owner or owner != owner.strip()
            ):
                raise ValueError("Invalid owner-links identity entry.")
            ch_map[actor] = owner
        cleaned[transport] = ch_map
    desktop = cleaned.get("desktop")
    if not desktop or len(set(desktop.values())) != 1 or len(desktop) != 1:
        raise ValueError("A single configured desktop owner is required.")
    primary_owner = next(iter(desktop.values()))
    return cleaned, primary_owner


def load_scope(home):
    # Backward-compatible channel-neutral scope loader (used by Phase 1 tests).
    _, owner = _load_validated_owner_links(home)
    policy = runpy.run_path(str(home / "plugins" / "astakos-memory" / "authz.py"))
    ctx = policy["AccessContext"](
        profile_id=policy["canonical_profile_id"](home),
        user_id=owner, verified_channel=None, session_id="")
    return policy, ctx


def load_owner_inspection_scope(home):
    """Resolve the verified local owner's owner-wide read-only inspection scope."""
    cleaned_links, owner = _load_validated_owner_links(home)
    policy = runpy.run_path(str(home / "plugins" / "astakos-memory" / "authz.py"))
    profile_id = policy["canonical_profile_id"](home)
    if not profile_id or not owner:
        raise ValueError("Missing local owner or profile.")
    # Only include channels explicitly mapped to the verified primary owner.
    verified_channels = {"desktop"}
    for ch in ("telegram", "whatsapp"):
        if ch in KNOWN_OWNER_CHANNELS and owner in cleaned_links.get(ch, {}).values():
            verified_channels.add(ch)
    # session_id="" ensures visibility='session' is always denied fail-closed.
    ctx = policy["AccessContext"](
        profile_id=profile_id, user_id=owner, verified_channel=None, session_id=""
    )
    scope = OwnerInspectionScope(
        profile_id=profile_id,
        owner_user_id=owner,
        verified_channels=frozenset(verified_channels),
    )
    return policy, ctx, scope


def _owner_wide_sql_filter(policy, ctx, verified_channels: tuple[str, ...], *, alias: str = "f"):
    """Compose authz.sql_read_filter (profile/owner/session) with verified channel allowlist."""
    identity_sql, identity_args = policy["sql_read_filter"](ctx, alias=alias)
    p = f"{alias}." if alias else ""
    if verified_channels:
        ph = ",".join("?" for _ in verified_channels)
        ch_sql = f"(COALESCE(TRIM({p}applicable_channel), '') = '' OR LOWER(TRIM({p}applicable_channel)) IN ({ph}))"
        ch_args = verified_channels
    else:
        ch_sql = f"COALESCE(TRIM({p}applicable_channel), '') = ''"
        ch_args = ()
    return f"({identity_sql}) AND {ch_sql}", (*identity_args, *ch_args)


def _rel_row_authorized(rel: dict, ctx, vchs: tuple[str, ...] | None) -> bool:
    """Python defense-in-depth re-check for entity_relationships rows."""
    if not ctx.profile_id or str(rel.get("profile_id") or "") != ctx.profile_id:
        return False
    vis = str(rel.get("visibility") or "").strip().lower()
    owner = str(rel.get("owner_user_id") or "")
    if vis == "session":
        return False
    if vis == "user_private":
        if not ctx.user_id or not owner or owner != ctx.user_id:
            return False
    elif vis == "global":
        if owner and owner != ctx.user_id:
            return False
    else:
        return False
    app_ch = str(rel.get("applicable_channel") or "").strip().lower()
    if app_ch:
        if vchs is None or app_ch not in vchs:
            return False
    return True


def _build_relationship_quality(outcomes: dict[str, int]) -> dict:
    """Summarize actual emitted relationship metrics with compatible-denominator rates only."""
    proposed = int(outcomes.get("proposed", 0))
    evidence_validated = int(outcomes.get("evidence_validated", 0))
    rejected_evidence = int(outcomes.get("rejected_evidence", 0))
    known = {k: int(outcomes[k]) for k in RELATIONSHIP_QUALITY_KEYS if k in outcomes}
    extra = {k: int(v) for k, v in sorted(outcomes.items()) if k not in RELATIONSHIP_QUALITY_KEYS}
    return {
        "counts": known,
        "other_counts": extra,
        "sample_size": proposed,
        "small_sample": proposed < 20,
        "evidence_rejection_rate": round(rejected_evidence / proposed, 4) if proposed > 0 else None,
        "evidence_validation_rate": round(evidence_validated / proposed, 4) if proposed > 0 else None,
        "rate_denominator": "proposed" if proposed > 0 else None,
        "rate_note": (
            "Υπολογίζονται μόνο ποσοστά με συμβατό παρονομαστή (proposed). "
            "Το validated περιλαμβάνει διατηρημένες ακμές split ή αξιόπιστες δομημένες εγγραφές· "
            "δεν υπολογίζεται τεχνητό ποσοστό persisted/proposed."
        ),
    }


def _activity_category_for_mem_action(action: str) -> str:
    act = str(action or "").upper()
    if act == "ADD":
        return "memory_create"
    if act in {"SPLIT_UPDATE", "MERGE"}:
        return "memory_split_merge"
    if act == "RELATIONSHIP_ENRICHMENT":
        return "relationship_enrichment"
    return "memory_update"


def build_live_activity(mem_snap: dict, bridge_snap: dict) -> list[dict]:
    """Assemble a bounded, deterministic-UID chronological feed across Memory, Relationships, and Bridge."""
    items: list[dict] = []
    fact_map = {f["id"]: f for f in (mem_snap.get("facts") or [])}

    for ev in mem_snap.get("events") or []:
        tid = ev.get("target_id")
        fact = fact_map.get(tid)
        ch = (fact.get("applicable_channel") or "channel-neutral") if fact else "channel-neutral"
        act = str(ev.get("action") or "")
        items.append({
            "uid": f"mem_log:{ev.get('id')}",
            "ts": ev.get("ts"),
            "source_group": "memory",
            "category": _activity_category_for_mem_action(act),
            "event_type": act,
            "severity": "warning" if act in {"FORGET", "HOLD_IMPORT"} else "info",
            "channel": ch,
            "actor": ev.get("source") or "curator",
            "summary": (
                f"[{fact['entity']}] {fact['content'][:110]}"
                if fact and fact.get("entity")
                else (fact["content"][:110] if fact else str(tid or ""))
            ),
            "fact_id": tid if fact else None,
            "followup_id": None,
            "detail": {"origin_channel": fact.get("origin_channel") or ""} if fact else {},
        })

    for rel in [*(mem_snap.get("relations") or []), *(mem_snap.get("historical_relations") or [])]:
        eff = rel.get("effective_status") or rel.get("status") or "active"
        pol = rel.get("polarity") or "positive"
        ch = rel.get("applicable_channel") or "channel-neutral"
        items.append({
            "uid": f"rel_row:{rel.get('id')}:{eff}",
            "ts": rel.get("updated_at") or rel.get("valid_from"),
            "source_group": "relationships",
            "category": "relationship_lifecycle",
            "event_type": f"REL_{eff.upper()}",
            "severity": "warning" if eff in {"expired", "superseded"} else "info",
            "channel": ch,
            "actor": "entity_relationships",
            "summary": f"{rel.get('subject_name')} —{rel.get('predicate')}→ {rel.get('object_name')}" + (" [negated]" if pol == "negated" else ""),
            "fact_id": rel.get("source_fact_id"),
            "followup_id": None,
            "detail": {"polarity": pol, "status": eff},
        })

    for rm in mem_snap.get("relationship_metric_events") or []:
        metric = str(rm.get("metric") or "")
        is_rej = metric.startswith("rejected_")
        items.append({
            "uid": f"rel_metric:{rm.get('id')}",
            "ts": rm.get("ts"),
            "source_group": "relationships",
            "category": "relationship_validation",
            "event_type": f"relationship:{metric}",
            "severity": "warning" if is_rej else "info",
            "channel": "profile",
            "actor": "curator_metrics",
            "summary": f"relationship:{metric} (ops_applied={rm.get('ops_applied', 0)})",
            "fact_id": None,
            "followup_id": None,
            "detail": {"ops_applied": rm.get("ops_applied", 0)},
        })

    if bridge_snap and bridge_snap.get("status") == "ok":
        fu_map = {f["id"]: f for f in (bridge_snap.get("followups") or [])}
        for cand in bridge_snap.get("recent_candidates") or []:
            dec = str(cand.get("decision") or "")
            items.append({
                "uid": f"br_cand:{cand.get('id')}:{cand.get('state_version', 1)}",
                "ts": cand.get("updated_at") or cand.get("created_at"),
                "source_group": "bridge_candidates",
                "category": "bridge_candidate",
                "event_type": f"CANDIDATE_{dec.upper()}",
                "severity": "warning" if dec in {"rejected", "revoked", "stale"} else "info",
                "channel": "bridge",
                "actor": "candidate_processor",
                "summary": f"Υποψήφιος: {dec}" + (f" ({cand['reason']})" if cand.get("reason") else ""),
                "fact_id": cand.get("source_fact_id") if cand.get("source_authorized") else None,
                "followup_id": cand.get("followup_id"),
                "detail": {"category": cand.get("category") or "", "trigger_kind": cand.get("trigger_kind") or ""},
            })

        for ev in bridge_snap.get("events") or []:
            fu = fu_map.get(ev.get("followup_id"))
            ch = (fu.get("applicable_channel") or "channel-neutral") if fu else "channel-neutral"
            title = (
                "[Πηγή μη εξουσιοδοτημένη]"
                if (fu and fu.get("title_redacted"))
                else ((fu.get("title") or ev.get("followup_id")) if fu else ev.get("followup_id"))
            )
            items.append({
                "uid": f"br_ev:{ev.get('id')}",
                "ts": ev.get("ts"),
                "source_group": "bridge",
                "category": "bridge_delivery" if ev.get("category") == "delivery" else "bridge_lifecycle",
                "event_type": ev.get("event_type"),
                "severity": ev.get("severity") or "info",
                "channel": ch,
                "actor": ev.get("actor") or "bridge",
                "summary": str(title or ""),
                "fact_id": fu.get("bound_fact_id") if (fu and fu.get("source_authorized")) else None,
                "followup_id": ev.get("followup_id"),
                "detail": ev.get("detail") or {},
            })

        for att in bridge_snap.get("attempts") or []:
            fu = fu_map.get(att.get("followup_id"))
            ch = (fu.get("applicable_channel") or "channel-neutral") if fu else "channel-neutral"
            ds = str(att.get("delivery_state") or "")
            sev = "error" if ds in {"failed", "refused"} else ("warning" if ds in {"uncertain_unconfirmed", "attempted_unconfirmed"} else "info")
            items.append({
                "uid": f"br_att:{att.get('attempt_id')}:{att.get('status')}",
                "ts": att.get("finished_at") or att.get("created_at"),
                "source_group": "bridge",
                "category": "bridge_delivery",
                "event_type": f"DELIVERY_{ds.upper()}",
                "severity": sev,
                "channel": ch,
                "actor": att.get("target_channel") or "delivery",
                "summary": (
                    "[Πηγή μη εξουσιοδοτημένη]"
                    if (fu and fu.get("title_redacted"))
                    else ((fu.get("title") or att.get("followup_id")) if fu else att.get("followup_id"))
                ),
                "fact_id": fu.get("bound_fact_id") if (fu and fu.get("source_authorized")) else None,
                "followup_id": att.get("followup_id"),
                "detail": {"message_id": att.get("message_id"), "error_code": att.get("error_code")},
            })

        for rc in bridge_snap.get("receipt_evidence") or []:
            fu = fu_map.get(rc.get("followup_id"))
            ch = (fu.get("applicable_channel") or "channel-neutral") if fu else "channel-neutral"
            kind = str(rc.get("evidence_kind") or "")
            items.append({
                "uid": f"br_rcpt:{rc.get('id')}",
                "ts": rc.get("recorded_at") or rc.get("observed_at"),
                "source_group": "bridge",
                "category": "bridge_delivery",
                "event_type": kind.upper(),
                "severity": "info" if kind == "late_confirmed_receipt" else "warning",
                "channel": ch,
                "actor": rc.get("target_channel") or "receipt",
                "summary": (
                    "[Πηγή μη εξουσιοδοτημένη]"
                    if (fu and fu.get("title_redacted"))
                    else ((fu.get("title") or rc.get("followup_id")) if fu else rc.get("followup_id"))
                ),
                "fact_id": fu.get("bound_fact_id") if (fu and fu.get("source_authorized")) else None,
                "followup_id": rc.get("followup_id"),
                "detail": {"error_code": rc.get("error_code"), "message_id": rc.get("message_id")},
            })

    items.sort(key=lambda x: str(bridge_reader.parse_instant(x.get("ts")) or datetime.min.replace(tzinfo=timezone.utc)), reverse=True)
    return items[:ACTIVITY_LIMIT]

def snapshot(db, policy, ctx, now=None, *, verified_channels=None, include_traces_home=None):
    if not ctx.profile_id or not ctx.user_id:
        raise ValueError("Missing local owner scope.")
    start = time.perf_counter()
    now = now or datetime.now(timezone.utc).isoformat()
    norm_vchs = (
        tuple(sorted({
            str(ch).strip().lower() for ch in verified_channels
            if isinstance(ch, str) and str(ch).strip().lower() in KNOWN_OWNER_CHANNELS
        }))
        if verified_channels is not None
        else None
    )
    # Do NOT use immutable=1: Hermes uses a live WAL. No migrations or store
    # constructors; the original database is opened in read-only URI mode.
    conn = sqlite3.connect(Path(db).resolve().as_uri() + "?mode=ro", uri=True, timeout=2)
    conn.row_factory = sqlite3.Row
    try:
        conn.execute("PRAGMA query_only=ON")
        conn.execute("PRAGMA trusted_schema=OFF")
        conn.execute("BEGIN")
        version = conn.execute("SELECT value FROM schema_meta WHERE key='schema_version'").fetchone()
        if not version or version[0] != "3":
            raise ValueError("Unsupported memory schema; expected 3.")
        if norm_vchs is not None:
            where, args = _owner_wide_sql_filter(policy, ctx, norm_vchs, alias="f")
            rel_where, rel_args = _owner_wide_sql_filter(policy, ctx, norm_vchs, alias="r")
            scope_desc = "Owner-wide • " + ", ".join(norm_vchs)
        else:
            where, args = policy["sql_retrieval_filter"](ctx, alias="f")
            rel_where, rel_args = policy["sql_retrieval_filter"](ctx, alias="r")
            scope_desc = "Local linked owner • channel-neutral only"

        now_dt = bridge_reader.parse_instant(now) or datetime.now(timezone.utc)
        statuses = {}
        fact_channels = {}
        for row in conn.execute(
            f"SELECT status,valid_from,valid_until,applicable_channel FROM facts f WHERE {where}", args):
            status = effective(row, now)
            statuses[status] = statuses.get(status, 0) + 1
            if status not in ("forgotten", "revoked"):
                ch_key = str(row["applicable_channel"] or "").strip().lower() or "channel-neutral"
                fact_channels[ch_key] = fact_channels.get(ch_key, 0) + 1

        fact_cols = {str(r[1]) for r in conn.execute("PRAGMA table_info(facts)")}
        fields_list = [
            "id", "profile_id", "owner_user_id", "visibility", "scope", "session_id", "applicable_channel",
            "entity_id", "entity", "attribute", "domain", "memory_type", "slot_key",
            "content", "verification_state", "confidence", "importance", "status", "revision",
            "valid_from", "valid_until", "created_at", "updated_at", "origin_channel",
            "provenance_source", "recall_count", "last_recalled_at", "superseded_by",
        ]
        for opt_col in ("observed_at", "superseded_by_ids_json", "merged_from_json"):
            if opt_col in fact_cols:
                fields_list.append(opt_col)
        fields = ",".join(fields_list)
        facts = []
        for row in conn.execute(
            f"SELECT {fields} FROM facts f WHERE ({where}) "
            "AND status IN ('active','superseded','archived') "
            "ORDER BY updated_at DESC,id LIMIT ?", (*args, LIMIT + 1)):
            raw_item = dict(row)
            ok_read, _ = policy["can_read_fact"](ctx, raw_item)
            if not ok_read:
                continue
            app_ch = str(raw_item.get("applicable_channel") or "").strip().lower()
            if app_ch and (norm_vchs is None or app_ch not in norm_vchs):
                continue
            # Strip internal authz columns before returning payload to browser.
            for priv in ("profile_id", "owner_user_id", "visibility", "scope", "session_id"):
                raw_item.pop(priv, None)
            raw_sup_ids = _parse_json_id_list(raw_item.pop("superseded_by_ids_json", None))
            raw_merged_from = _parse_json_id_list(raw_item.pop("merged_from_json", None))
            raw_item["applicable_channel"] = app_ch
            raw_item["effective_status"] = effective(raw_item, now)
            raw_item.update(_temporal_meta(raw_item.get("valid_from"), raw_item.get("valid_until"), raw_item["status"], now_dt))
            raw_item["_superseded_by_ids"] = raw_sup_ids
            raw_item["_merged_from"] = raw_merged_from
            if norm_vchs is not None:
                for ts_key in ("valid_from", "valid_until", "observed_at", "created_at", "updated_at", "last_recalled_at"):
                    if raw_item.get(ts_key):
                        raw_item[ts_key] = bridge_reader.to_athens_iso(raw_item[ts_key]) or raw_item[ts_key]
            facts.append(raw_item)
        truncated = len(facts) > LIMIT
        facts = facts[:LIMIT]
        visible = {f["id"] for f in facts}
        fact_by_id = {f["id"]: f for f in facts}
        for f in facts:
            if f["superseded_by"] not in visible:
                f["superseded_by"] = None
            f["superseded_by_ids"] = [fid for fid in f.pop("_superseded_by_ids", ()) if fid in visible]
            f["merged_from"] = [fid for fid in f.pop("_merged_from", ()) if fid in visible]

        # Optional fact_feedback table (never select last_feedback_by or raw owner identifiers).
        has_feedback_table = conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='fact_feedback'"
        ).fetchone() is not None
        if has_feedback_table:
            feedback_by_id: dict[str, dict] = {}
            fb_by_kind: dict[str, int] = {}
            fb_total_helpful = 0
            fb_total_irrelevant = 0
            fb_zero_counts = 0
            fb_latest_dt = None
            fb_latest_ts = None
            for frow in conn.execute(
                f"SELECT fb.fact_id, fb.helpful_count, fb.irrelevant_count, "
                f"fb.last_feedback_kind, fb.last_feedback_at "
                f"FROM fact_feedback fb "
                f"JOIN facts f ON f.id = fb.fact_id AND f.profile_id = fb.profile_id "
                f"WHERE fb.profile_id = ? AND ({where}) "
                f"AND f.status IN ('active','superseded','archived')",
                (ctx.profile_id, *args),
            ):
                fid = str(frow["fact_id"] or "")
                if fid not in visible:
                    continue
                h_cnt = max(0, int(frow["helpful_count"] or 0))
                i_cnt = max(0, int(frow["irrelevant_count"] or 0))
                raw_kind = str(frow["last_feedback_kind"] or "").strip().lower()
                kind = raw_kind if raw_kind in FEEDBACK_KINDS else ""
                raw_fb_ts = frow["last_feedback_at"]
                fb_dt = bridge_reader.parse_instant(raw_fb_ts)
                fb_athens = fb_dt.astimezone(bridge_reader.athens_tz()).isoformat() if fb_dt is not None else None
                feedback_by_id[fid] = {
                    "observed": True,
                    "helpful_count": h_cnt,
                    "irrelevant_count": i_cnt,
                    "last_feedback_kind": kind,
                    "last_feedback_at": fb_athens,
                }
                fb_total_helpful += h_cnt
                fb_total_irrelevant += i_cnt
                if h_cnt == 0 and i_cnt == 0:
                    fb_zero_counts += 1
                if kind:
                    fb_by_kind[kind] = fb_by_kind.get(kind, 0) + 1
                if fb_dt is not None and (fb_latest_dt is None or fb_dt > fb_latest_dt):
                    fb_latest_dt = fb_dt
                    fb_latest_ts = fb_athens
            for f in facts:
                f["feedback"] = feedback_by_id.get(f["id"], {
                    "observed": False,
                    "helpful_count": None,
                    "irrelevant_count": None,
                    "last_feedback_kind": "",
                    "last_feedback_at": None,
                })
            feedback_summary = {
                "status": "observed" if feedback_by_id else "no_observations",
                "reason": None,
                "facts_with_feedback": len(feedback_by_id),
                "facts_zero_counts": fb_zero_counts,
                "total_helpful": fb_total_helpful,
                "total_irrelevant": fb_total_irrelevant,
                "by_kind": fb_by_kind,
                "last_feedback_at": fb_latest_ts,
                "note": (
                    "Η ανατροφοδότηση (fact_feedback) αντανακλά σήματα σχετικότητας/χρησιμότητας και δεν αποδεικνύει ορθότητα ή ανακρίβεια ενός γεγονότος. "
                    "Η ένδειξη outdated ενημερώνει το last_feedback_kind χωρίς να αυξάνει τα helpful/irrelevant counts. "
                    "Το last_feedback_by δεν εκτίθεται ποτέ."
                ),
            }
        else:
            for f in facts:
                f["feedback"] = None
            feedback_summary = {
                "status": "unavailable",
                "reason": "fact_feedback_table_missing",
                "facts_with_feedback": 0,
                "facts_zero_counts": 0,
                "total_helpful": 0,
                "total_irrelevant": 0,
                "by_kind": {},
                "last_feedback_at": None,
                "note": "Ο πίνακας fact_feedback δεν υπάρχει σε αυτή τη βάση (διακρίνεται από την απουσία παρατηρήσεων ή τα μηδενικά counts).",
            }

        def _temporal_preview(f: dict) -> dict:
            txt = str(f.get("content") or "")
            return {
                "id": f["id"],
                "entity": f.get("entity") or "",
                "attribute": f.get("attribute") or "",
                "memory_type": f.get("memory_type") or "",
                "applicable_channel": f.get("applicable_channel") or "",
                "valid_from": f.get("valid_from"),
                "valid_until": f.get("valid_until"),
                "days_until_expiry": f.get("days_until_expiry"),
                "starts_in_days": f.get("starts_in_days"),
                "content_preview": (txt[:139] + "…") if len(txt) > 140 else txt,
            }

        expiring_soon_facts = sorted(
            [f for f in facts if f.get("expiring_soon")],
            key=lambda x: (bridge_reader.parse_instant(x.get("valid_until")) or datetime.max.replace(tzinfo=timezone.utc), x["id"]),
        )
        future_valid_facts = sorted(
            [f for f in facts if f.get("temporal_state") == "future"],
            key=lambda x: (bridge_reader.parse_instant(x.get("valid_from")) or datetime.max.replace(tzinfo=timezone.utc), x["id"]),
        )
        temporal_summary = {
            "expiring_soon_days": UPCOMING_EXPIRY_DAYS,
            "expiring_soon_count": len(expiring_soon_facts),
            "future_valid_count": len(future_valid_facts),
            "expired_count": sum(1 for f in facts if f.get("temporal_state") == "expired"),
            "superseded_count": sum(1 for f in facts if f.get("temporal_state") == "superseded"),
            "archived_count": sum(1 for f in facts if f.get("temporal_state") == "archived"),
            "invalid_timestamp_count": sum(1 for f in facts if f.get("timestamp_invalid")),
            "unset_valid_until_count": sum(1 for f in facts if f.get("valid_until_state") == "unset" and f.get("status") == "active"),
            "active_with_expiry_count": sum(1 for f in facts if f.get("valid_until_state") == "valid" and f.get("temporal_state") == "active"),
            "expiring_soon": [_temporal_preview(f) for f in expiring_soon_facts[:30]],
            "future_valid": [_temporal_preview(f) for f in future_valid_facts[:30]],
            "note": "Η απουσία ή η μη έγκυρη τιμή valid_until δεν ερμηνεύεται ως μόνιμη εγκυρότητα. Τα χρονικά παράθυρα υπολογίζονται σε Europe/Athens με κανόνες θερινής/χειμερινής ώρας.",
        }

        relationship_statuses: dict[str, int] = {}
        for row in conn.execute(
            f"SELECT profile_id,visibility,owner_user_id,applicable_channel,status,valid_from,valid_until "
            f"FROM entity_relationships r WHERE {rel_where}",
            rel_args,
        ):
            if not _rel_row_authorized(dict(row), ctx, norm_vchs):
                continue
            rstatus = effective(row, now)
            relationship_statuses[rstatus] = relationship_statuses.get(rstatus, 0) + 1

        edges = []
        historical_edges = []
        active_ids = {f["id"] for f in facts if f["effective_status"] == "active"}
        rows = conn.execute(
            f"SELECT r.* FROM entity_relationships r "
            f"JOIN facts f ON f.id=r.source_fact_id AND ({where}) AND f.status IN ('active','superseded','archived') "
            f"WHERE ({rel_where}) AND r.status IN ('active','superseded','archived') "
            "ORDER BY r.updated_at DESC LIMIT ?", (*args, *rel_args, LIMIT + 1))
        relationships_truncated = False
        for index, row in enumerate(rows):
            if index >= LIMIT:
                relationships_truncated = True
                break
            rel = dict(row)
            if not _rel_row_authorized(rel, ctx, norm_vchs):
                continue
            app_ch = str(rel.get("applicable_channel") or "").strip().lower()
            r_eff = effective(rel, now)
            sfid = rel["source_fact_id"]
            # Never expose relationship labels without a readable source in this snapshot.
            if sfid not in visible:
                continue
            src_fact = fact_by_id.get(sfid) or {}
            rel_tmeta = _temporal_meta(rel["valid_from"], rel["valid_until"], rel["status"], now_dt)
            rel_payload = {
                "id": rel["id"],
                "subject_entity_id": rel["subject_entity_id"],
                "subject_name": rel["subject_name"],
                "predicate": rel["predicate"],
                "object_entity_id": rel["object_entity_id"],
                "object_name": rel["object_name"],
                "polarity": rel["polarity"],
                "confidence": rel["confidence"],
                "status": rel["status"],
                "effective_status": r_eff,
                "temporal_state": rel_tmeta["temporal_state"],
                "valid_from_valid": rel_tmeta["valid_from_valid"],
                "valid_until_state": rel_tmeta["valid_until_state"],
                "timestamp_invalid": rel_tmeta["timestamp_invalid"],
                "applicable_channel": app_ch,
                "source_fact_id": sfid if sfid in visible else None,
                "source_origin_channel": src_fact.get("origin_channel") or "",
                "source_provenance": src_fact.get("provenance_source") or "",
                "source_verification_state": src_fact.get("verification_state") or "",
                "source_effective_status": src_fact.get("effective_status") or "",
                "valid_from": (bridge_reader.to_athens_iso(rel["valid_from"]) or rel["valid_from"]) if norm_vchs is not None else rel["valid_from"],
                "valid_until": (bridge_reader.to_athens_iso(rel["valid_until"]) or rel["valid_until"]) if (norm_vchs is not None and rel["valid_until"]) else rel["valid_until"],
                "created_at": (bridge_reader.to_athens_iso(rel["created_at"]) or rel["created_at"]) if (norm_vchs is not None and rel.get("created_at")) else rel.get("created_at"),
                "updated_at": (bridge_reader.to_athens_iso(rel["updated_at"]) or rel["updated_at"]) if (norm_vchs is not None and rel.get("updated_at")) else rel.get("updated_at"),
            }
            if rel["status"] == "active" and sfid in active_ids and current(rel["valid_from"], rel["valid_until"], now):
                # Preserve polarity in the visualization; never infer or persist edges.
                edges.append(rel_payload)
            else:
                historical_edges.append(rel_payload)

        # Audit records without a readable target may include private content.
        # Only expose timestamp/action/source for authorized, displayed targets.
        events = []
        for row in conn.execute(
            f"SELECT l.id,l.ts,l.action,l.target_id,l.source FROM curator_log l "
            f"JOIN facts f ON f.id=l.target_id WHERE l.profile_id=? AND ({where}) "
            "AND f.status IN ('active','superseded','archived') "
            "ORDER BY l.id DESC LIMIT 200", (ctx.profile_id, *args)):
            item = dict(row)
            if item["target_id"] in visible:
                if norm_vchs is not None and item.get("ts"):
                    item["ts"] = bridge_reader.to_athens_iso(item["ts"]) or item["ts"]
                events.append(item)

        # Curator metrics are intentionally profile-wide aggregate telemetry,
        # as in AstakosStore.get_diagnostics. No per-turn content or identifiers.
        metrics = []
        for row in conn.execute(
            "SELECT outcome,COUNT(*) AS count,AVG(latency_ms) AS avg_ms,"
            "SUM(ops_applied) AS ops FROM curator_metrics WHERE profile_id=? "
            "AND outcome NOT LIKE 'relationship:%' "
            "GROUP BY outcome ORDER BY count DESC, outcome ASC",
            (ctx.profile_id,),
        ):
            avg_ms = row["avg_ms"]
            safe_avg = (
                round(float(avg_ms), 1)
                if avg_ms is not None and math.isfinite(float(avg_ms))
                else None
            )
            metrics.append({
                "outcome": row["outcome"],
                "count": int(row["count"] or 0),
                "avg_ms": safe_avg,
                "ops": int(row["ops"] or 0),
            })

        relationship_outcomes = {
            str(row["key"]): int(row["total"] or 0)
            for row in conn.execute(
                "SELECT substr(outcome,14) AS key,SUM(ops_applied) AS total "
                "FROM curator_metrics WHERE profile_id=? AND outcome LIKE 'relationship:%' "
                "GROUP BY outcome ORDER BY key",
                (ctx.profile_id,),
            )
        }

        # Timestamped relationship metric events & daily trends (only from real persisted rows).
        relationship_metric_events = []
        daily_buckets: dict[str, dict[str, int]] = {}
        for row in conn.execute(
            "SELECT id,ts,substr(outcome,14) AS metric,ops_applied "
            "FROM curator_metrics WHERE profile_id=? AND outcome LIKE 'relationship:%' "
            "ORDER BY id DESC LIMIT ?",
            (ctx.profile_id, METRIC_EVENTS_LIMIT),
        ):
            ts_athens = bridge_reader.to_athens_iso(row["ts"]) or row["ts"]
            metric = str(row["metric"])
            ops = int(row["ops_applied"] or 0)
            relationship_metric_events.append({
                "id": int(row["id"]),
                "ts": ts_athens,
                "metric": metric,
                "ops_applied": ops,
            })
            day = str(ts_athens or "")[:10]
            if len(day) == 10 and day[4] == "-" and day[7] == "-":
                bucket = daily_buckets.setdefault(day, {})
                bucket[metric] = bucket.get(metric, 0) + ops

        relationship_daily_trends = [
            {"day": day, "counts": daily_buckets[day]}
            for day in sorted(daily_buckets.keys())
        ]

        # Recall telemetry strictly from persisted schema v3 fields (zero invented fields).
        recalled_facts = [f for f in facts if int(f.get("recall_count") or 0) > 0]
        total_recall_hits = sum(int(f.get("recall_count") or 0) for f in recalled_facts)
        latest_recall_ts = None
        latest_recall_dt = None
        for f in recalled_facts:
            lr = f.get("last_recalled_at")
            dt = bridge_reader.parse_instant(lr)
            if dt is not None and (latest_recall_dt is None or dt > latest_recall_dt):
                latest_recall_dt = dt
                latest_recall_ts = bridge_reader.to_athens_iso(lr) or lr

        def _recall_row(f: dict) -> dict:
            txt = str(f.get("content") or "")
            return {
                "id": f["id"],
                "entity": f.get("entity") or "",
                "memory_type": f.get("memory_type") or "",
                "applicable_channel": f.get("applicable_channel") or "",
                "origin_channel": f.get("origin_channel") or "",
                "effective_status": f.get("effective_status") or "",
                "recall_count": int(f.get("recall_count") or 0),
                "last_recalled_at": f.get("last_recalled_at"),
                "content_preview": (txt[:139] + "…") if len(txt) > 140 else txt,
            }

        recent_recalled = sorted(
            [f for f in recalled_facts if f.get("last_recalled_at")],
            key=lambda x: str(bridge_reader.parse_instant(x.get("last_recalled_at")) or datetime.min.replace(tzinfo=timezone.utc)),
            reverse=True,
        )[:30]
        top_recalled = sorted(
            recalled_facts,
            key=lambda x: (int(x.get("recall_count") or 0), str(x.get("last_recalled_at") or "")),
            reverse=True,
        )[:20]

        recall_telemetry = {
            "available_fields": list(RECALL_AVAILABLE_FIELDS),
            "unavailable_fields": list(RECALL_UNAVAILABLE_FIELDS),
            "facts_recalled_count": len(recalled_facts),
            "total_recall_hits": total_recall_hits,
            "last_recalled_at": latest_recall_ts,
            "recalled_1_hop": relationship_outcomes.get("recalled_1_hop") if "recalled_1_hop" in relationship_outcomes else None,
            "recalled_2_hop": relationship_outcomes.get("recalled_2_hop") if "recalled_2_hop" in relationship_outcomes else None,
            "recent_recalled": [_recall_row(f) for f in recent_recalled],
            "top_recalled": [_recall_row(f) for f in top_recalled],
        }

        result = {
            "schema": 3,
            "scope": scope_desc,
            "verified_channels": list(norm_vchs) if norm_vchs is not None else [],
            "as_of": (bridge_reader.to_athens_iso(now) or now) if norm_vchs is not None else now,
            "statuses": statuses,
            "fact_channels": fact_channels,
            "facts": facts,
            "relations": edges,
            "historical_relations": historical_edges,
            "events": events,
            "metrics": metrics,
            "relationship_outcomes": relationship_outcomes,
            "relationship_quality": _build_relationship_quality(relationship_outcomes),
            "relationship_metric_events": relationship_metric_events,
            "relationship_daily_trends": relationship_daily_trends,
            "relationship_statuses": relationship_statuses,
            "recall_telemetry": recall_telemetry,
            "feedback_summary": feedback_summary,
            "temporal_summary": temporal_summary,
            "truncated": truncated,
            "relationships_truncated": relationships_truncated,
            "duration_ms": round((time.perf_counter() - start) * 1000, 1),
        }
        if include_traces_home is not None:
            result["recall_traces"] = recall_trace_reader.recall_traces_snapshot(
                include_traces_home,
                result,
                ctx,
                verified_channels=norm_vchs,
                conn=conn,
            )
        return result
    finally:
        conn.close()


def home_snapshot(home, now=None):
    policy, ctx, scope = load_owner_inspection_scope(home)
    mem_snap = snapshot(
        home / "astakos_memory" / "astakos_memory.db",
        policy,
        ctx,
        now=now,
        verified_channels=scope.verified_channels,
        include_traces_home=home,
    )
    mem_snap["display_timezone"] = "Europe/Athens"
    mem_snap["bridge"] = bridge_reader.bridge_snapshot(
        home,
        mem_snap,
        policy,
        ctx,
        now=now or mem_snap["as_of"],
        verified_channels=scope.verified_channels,
    )
    mem_snap["live_activity"] = build_live_activity(mem_snap, mem_snap["bridge"])
    return mem_snap

def validate_static_assets(root=ROOT):
    static_dir = Path(root) / "static"
    for name, _ in STATIC_ASSETS.values():
        asset_path = static_dir / name
        if not asset_path.is_file():
            raise FileNotFoundError(f"Missing required static asset: {asset_path}")

def create_server(home, port=8766, *, token=None):
    # Validate assets, scope, and schema before opening a listener.
    validate_static_assets(ROOT)
    home_snapshot(home)
    eff_token = token or secrets.token_urlsafe(32)
    static_dir = ROOT / "static"

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass  # No user content, auth token or request URLs in logs.

        def reply(self, status, body, mime):
            self.send_response(status)
            self.send_header("Content-Type", mime)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("X-Frame-Options", "DENY")
            self.send_header("Referrer-Policy", "no-referrer")
            self.send_header("Content-Security-Policy",
                "default-src 'none'; script-src 'self'; style-src 'self'; "
                "connect-src 'self'; img-src 'self'; base-uri 'none'; frame-ancestors 'none'; form-action 'none'")
            self.end_headers()
            self.wfile.write(body)

        def json(self, status, value):
            self.reply(status, json.dumps(value, ensure_ascii=False, allow_nan=False).encode("utf-8"),
                       "application/json; charset=utf-8")

        def do_GET(self):
            bound_port = self.server.server_address[1]
            expected_host = f"127.0.0.1:{bound_port}"
            expected_origin = f"http://{expected_host}"
            if self.headers.get("Host") != expected_host or self.headers.get("Origin") not in (None, expected_origin):
                return self.json(403, {"error": "Local origin required."})
            if self.path in STATIC_ASSETS:
                name, mime = STATIC_ASSETS[self.path]
                try:
                    body = (static_dir / name).read_bytes()
                except OSError:
                    return self.json(500, {"error": "Static asset unavailable."})
                return self.reply(200, body, mime)
            if self.path != "/api/state":
                return self.json(404, {"error": "Not found."})
            if not secrets.compare_digest(self.headers.get("Authorization", ""), "Bearer " + eff_token):
                return self.json(401, {"error": "Open the app using its local launcher."})
            try:
                self.json(200, home_snapshot(home))
            except Exception:
                self.json(503, {"error": "Memory is unavailable or scope/schema validation failed."})

    httpd = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    return httpd, httpd.server_address[1], eff_token

def serve(home, port, open_browser):
    httpd, actual_port, token = create_server(home, port)
    origin = f"http://127.0.0.1:{actual_port}"
    with httpd:
        print(f"Memory Explorer listening on {origin} (local only). Ctrl+C to stop.", flush=True)
        if open_browser:
            webbrowser.open(origin + "/#" + token)
        else:
            print("Open this local URL in your browser: " + origin + "/#" + token, flush=True)
        try:
            httpd.serve_forever()
        except KeyboardInterrupt:
            pass

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--home", type=Path, default=DEFAULT_HOME)
    parser.add_argument("--port", type=int, default=8766)
    parser.add_argument("--open", action="store_true")
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    if args.check:
        result = home_snapshot(args.home)
        rec = result.get("recall_telemetry") or {}
        rq = result.get("relationship_quality") or {}
        fbs = result.get("feedback_summary") or {}
        tms = result.get("temporal_summary") or {}
        print(json.dumps({
            **{
                k: result[k]
                for k in (
                    "schema", "scope", "verified_channels", "display_timezone",
                    "statuses", "fact_channels", "relationship_statuses",
                    "relationship_outcomes", "duration_ms",
                )
            },
            "relationship_quality_summary": {
                "sample_size": rq.get("sample_size"),
                "evidence_rejection_rate": rq.get("evidence_rejection_rate"),
                "evidence_validation_rate": rq.get("evidence_validation_rate"),
                "trend_days": len(result.get("relationship_daily_trends") or []),
            },
            "feedback_summary": {
                "status": fbs.get("status"),
                "reason": fbs.get("reason"),
                "facts_with_feedback": fbs.get("facts_with_feedback"),
                "facts_zero_counts": fbs.get("facts_zero_counts"),
                "total_helpful": fbs.get("total_helpful"),
                "total_irrelevant": fbs.get("total_irrelevant"),
                "by_kind": fbs.get("by_kind"),
                "last_feedback_at": fbs.get("last_feedback_at"),
            },
            "temporal_summary": {
                "expiring_soon_days": tms.get("expiring_soon_days"),
                "expiring_soon_count": tms.get("expiring_soon_count"),
                "future_valid_count": tms.get("future_valid_count"),
                "expired_count": tms.get("expired_count"),
                "superseded_count": tms.get("superseded_count"),
                "archived_count": tms.get("archived_count"),
                "invalid_timestamp_count": tms.get("invalid_timestamp_count"),
                "unset_valid_until_count": tms.get("unset_valid_until_count"),
                "active_with_expiry_count": tms.get("active_with_expiry_count"),
            },
            "recall_summary": {
                "facts_recalled_count": rec.get("facts_recalled_count"),
                "total_recall_hits": rec.get("total_recall_hits"),
                "recalled_1_hop": rec.get("recalled_1_hop"),
                "recalled_2_hop": rec.get("recalled_2_hop"),
            },
            "live_activity_count": len(result.get("live_activity") or []),
            "recall_traces": recall_trace_reader.safe_check_summary(result.get("recall_traces") or {}),
            "bridge": bridge_reader.safe_check_summary(result.get("bridge") or {}),
        }, ensure_ascii=False))
        print("Visible records:", len(result["facts"]), "Explicit relations:", len(result["relations"]),
              "Historical relations:", len(result["historical_relations"]),
              "Authorized history events:", len(result["events"]),
              "Live activity items:", len(result["live_activity"]))
        br = result.get("bridge") or {}
        if br.get("status") == "ok":
            print("Bridge followups:", len(br["followups"]), "Channels:", br.get("channels"),
                  "Attempts:", len(br["attempts"]), "Receipt evidence:", len(br["receipt_evidence"]),
                  "Bridge events:", len(br["events"]))
        else:
            print("Bridge unavailable:", br.get("reason"))
        rt = result.get("recall_traces") or {}
        if rt.get("status") == "ok":
            print("Recall traces:", len(rt.get("traces") or []),
                  "Excluded:", rt.get("excluded_traces_count", 0),
                  "Redacted items:", rt.get("redacted_items_total", 0))
        else:
            print("Recall traces unavailable:", rt.get("reason"))
        return
    serve(args.home, args.port, args.open)

if __name__ == "__main__":
    main()
