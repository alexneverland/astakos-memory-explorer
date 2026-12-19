"""Astakos Memory Explorer — strictly read-only recall trace reader (in-DB schema v2)."""
from __future__ import annotations

from collections import Counter
import json
import math
import os
from pathlib import Path
import sqlite3
import stat
import time
from typing import Any

import bridge_reader

SUPPORTED_TRACE_SCHEMA = "2"
TRACE_SCHEMA_META_KEY = "recall_trace_schema_version"
TRACE_AUTHZ_META_KEY = "recall_trace_authorized"
TRACE_LIMIT = 500
RETENTION_CAP = 500
_REPARSE_FLAG = getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400)

SCORE_DEFINITIONS: dict[str, str] = {
    "score": (
        "Υβριδική σύνθετη βαθμολογία ανάκτησης (dense_score * 0.72 + min(0.20, rrf * 6.0) "
        "+ importance * 0.05 + exact_id/Greeklish boost). Δεν αποτελεί ποσοστό βεβαιότητας."
    ),
    "dense_score": (
        "Ακατέργαστη ομοιότητα συνημιτόνου (cosine similarity) μεταξύ query embedding και fact embedding "
        "(multilingual MPNet ONNX). Δεν κανονικοποιείται μεταξύ ερωτημάτων."
    ),
    "fts_rank": (
        "Θέση κατάταξης BM25 από το FTS5 (0-based, εντός των πρώτων 40 λεξικών αποτελεσμάτων· "
        "null όταν δεν υπήρξε λεξική αντιστοίχιση)."
    ),
    "exact_id_hits": (
        "Πλήθος αυστηρών αναγνωριστικών κωδικών του ερωτήματος που βρέθηκαν αυτούσια στη μνήμη."
    ),
}

ACCURACY_DISCLAIMER = (
    "Η συχνότητα ανάκλησης, η καθυστέρηση και ο λόγος επιλογής δεν αποτελούν απόδειξη "
    "πραγματικής ορθότητας ή εσωτερικής χρήσης από το LLM. "
    "Οι ανακλήσεις με μηδενικά αποτελέσματα δεν αποθηκεύονται (για αποφυγή επιπλέον εγγραφών DB), "
    "οπότε ο ρυθμός μηδενικών αποτελεσμάτων δεν μετράται."
)


def _is_reparse_or_symlink(p: Path) -> bool:
    try:
        if p.is_symlink():
            return True
        st = os.lstat(p)
    except FileNotFoundError:
        return False
    except OSError:
        return True
    if stat.S_ISLNK(st.st_mode):
        return True
    attrs = getattr(st, "st_file_attributes", 0)
    if attrs and (attrs & _REPARSE_FLAG):
        return True
    return False


def _is_unsafe_trace_path(db_path: Path) -> bool:
    path = Path(db_path)
    try:
        if _is_reparse_or_symlink(path.parent):
            return True
        if _is_reparse_or_symlink(path):
            return True
        if path.exists() and not path.is_file():
            return True
        for suffix in ("-wal", "-shm", "-journal"):
            comp = Path(str(path) + suffix)
            if _is_reparse_or_symlink(comp):
                return True
            if comp.exists() and not comp.is_file():
                return True
        return False
    except OSError:
        return True


def _read_tracing_authorized_on_conn(conn: sqlite3.Connection) -> bool:
    """Read authoritative SQLite tracing authorization from schema_meta inside the active snapshot."""
    try:
        row = conn.execute(
            "SELECT value FROM schema_meta WHERE key = ?",
            (TRACE_AUTHZ_META_KEY,),
        ).fetchone()
    except sqlite3.Error:
        return False
    return bool(row and str(row[0]) == "1")


def _percentile(sorted_vals: list[float], p: float) -> float | None:
    if not sorted_vals:
        return None
    if len(sorted_vals) == 1:
        return round(sorted_vals[0], 3)
    idx = (len(sorted_vals) - 1) * p
    lo = math.floor(idx)
    hi = math.ceil(idx)
    if lo == hi:
        return round(sorted_vals[lo], 3)
    frac = idx - lo
    return round(sorted_vals[lo] * (1.0 - frac) + sorted_vals[hi] * frac, 3)


def _safe_json_list(raw: Any) -> list[Any] | None:
    if not isinstance(raw, str):
        return None
    try:
        parsed = json.loads(raw)
    except Exception:
        return None
    return parsed if isinstance(parsed, list) else None


def _safe_json_dict(raw: Any) -> dict[str, Any] | None:
    if not isinstance(raw, str):
        return None
    try:
        parsed = json.loads(raw)
    except Exception:
        return None
    return parsed if isinstance(parsed, dict) else None


def _preview(text: Any, max_len: int = 120) -> str:
    s = str(text or "").strip()
    if len(s) <= max_len:
        return s
    return s[: max_len - 1] + "…"


def _unavailable(
    reason: str,
    *,
    tracing_authorized: bool | None,
    tracing_state: str,
    db_present: bool,
    start: float,
    db_size_bytes: int | None = None,
    schema_version: str | None = None,
) -> dict[str, Any]:
    return {
        "status": "unavailable",
        "reason": reason,
        "tracing_authorized": tracing_authorized,
        "tracing_state": tracing_state,
        "db_present": db_present,
        "schema_version": schema_version,
        "score_definitions": dict(SCORE_DEFINITIONS),
        "traces": [],
        "quality_dashboard": None,
        "truncated": False,
        "excluded_traces_count": 0,
        "redacted_items_total": 0,
        "retention_cap": RETENTION_CAP,
        "db_size_bytes": db_size_bytes,
        "trace_storage_bytes": 0,
        "duration_ms": round((time.perf_counter() - start) * 1000, 1),
    }


def _dedupe_authorized_edges(edges: list[dict[str, Any]]) -> list[dict[str, Any]]:
    merged: list[dict[str, Any]] = []
    idx_map: dict[tuple[str, int, str, str], int] = {}
    for e in edges:
        key = (
            str(e["rel_id"]),
            int(e["hop_depth"]),
            str(e.get("anchor_fact_id") or ""),
            str(e.get("target_fact_id") or ""),
        )
        raw_stages = e.get("stages")
        st_list = [str(s) for s in raw_stages if s] if isinstance(raw_stages, list) else [str(e.get("stage") or "structured_1hop")]
        if key not in idx_map:
            idx_map[key] = len(merged)
            item = dict(e)
            item["stages"] = list(dict.fromkeys(st_list))
            item["stage"] = str(e.get("selected_stage") or item["stages"][0]) if e.get("selected") else item["stages"][0]
            item["selected_stage"] = str(e.get("selected_stage") or item["stage"]) if e.get("selected") else None
            merged.append(item)
        else:
            cur = merged[idx_map[key]]
            for st_name in st_list:
                if st_name not in cur["stages"]:
                    cur["stages"].append(st_name)
            if e.get("selected"):
                sel_st = str(e.get("selected_stage") or st_list[0])
                cur["selected"] = True
                cur["selected_stage"] = sel_st
                cur["stage"] = sel_st
    return merged


def _compute_quality_dashboard(traces: list[dict[str, Any]]) -> dict[str, Any]:
    sample_size = len(traces)
    if sample_size == 0:
        return {
            "sample_size": 0,
            "observation_period": None,
            "recall_frequency_per_day": None,
            "zero_result_tracking": "untracked_non_empty_only",
            "zero_result_count": None,
            "zero_result_denominator": None,
            "zero_result_rate": None,
            "redacted_selection_count": 0,
            "candidate_to_selection": {
                "total_candidates": 0,
                "total_selected": 0,
                "ratio": None,
            },
            "strategy_distribution": {},
            "hop_usage": {
                "traces_with_1hop": 0,
                "traces_with_2hop": 0,
                "total_1hop_edges": 0,
                "total_2hop_edges": 0,
            },
            "latency_ms": {
                "median": None,
                "p95": None,
                "min": None,
                "max": None,
            },
            "filtering_reasons": {},
            "rescued_count": 0,
            "relationship_outcomes": {
                "traces_with_traversal": 0,
                "traces_with_selected_edges": 0,
                "traces_with_aborted_overflow": 0,
                "total_traversed_edges": 0,
                "total_selected_edges": 0,
                "total_unselected_edges": 0,
            },
            "traces_with_redactions": 0,
            "accuracy_disclaimer": ACCURACY_DISCLAIMER,
        }

    latencies = sorted(float(t["total_latency_ms"]) for t in traces if t.get("total_latency_ms") is not None)
    parsed_dts = [bridge_reader.parse_instant(t.get("ts_utc")) for t in traces]
    valid_dts = sorted(dt for dt in parsed_dts if dt is not None)

    obs_period: dict[str, Any] | None = None
    freq_per_day: float | None = None
    if valid_dts:
        first_dt = valid_dts[0]
        last_dt = valid_dts[-1]
        span_hours = (last_dt - first_dt).total_seconds() / 3600.0
        obs_period = {
            "first_ts": bridge_reader.to_athens_iso(first_dt.isoformat()),
            "last_ts": bridge_reader.to_athens_iso(last_dt.isoformat()),
            "span_hours": round(span_hours, 2),
        }
        if sample_size >= 2 and span_hours >= (1.0 / 60.0):
            freq_per_day = round(sample_size / (span_hours / 24.0), 2)

    redacted_sel_count = sum(
        1 for t in traces
        if t.get("selection_redacted") or (int(t.get("selected_count") or 0) == 0 and t.get("context_inclusion") is None)
    )
    # Zero-result recalls are intentionally omitted from persistence (no extra write tx on empty reads),
    # so report zero-result stats as untracked (None) rather than misleadingly reporting 0 / 0%.

    total_cands = sum(len(t.get("candidates") or []) for t in traces)
    total_sel = sum(int(t.get("selected_count") or 0) for t in traces)

    strategies: Counter[str] = Counter()
    reasons: Counter[str] = Counter()
    rescued_count = 0
    t_1hop = 0
    t_2hop = 0
    tot_1hop_edges = 0
    tot_2hop_edges = 0
    t_trav = 0
    t_sel_edges = 0
    t_overflow = 0
    tot_edges = 0
    tot_sel_edges = 0
    t_redacted = 0

    for t in traces:
        for s in t.get("strategies") or []:
            strategies[str(s)] += 1
        has_overflow = False
        for rej in t.get("rejections") or []:
            if rej.get("rescued"):
                rescued_count += 1
                continue
            code = str(rej.get("reason_code") or "filtered")
            if code == "bounded_overflow":
                has_overflow = True
            reasons[code] += 1
        if has_overflow:
            t_overflow += 1
        h1 = int(t.get("hop_1_count") or 0)
        h2 = int(t.get("hop_2_count") or 0)
        edges = t.get("traversed_edges") or []
        sel_e = sum(1 for e in edges if e.get("selected"))
        if h1 > 0:
            t_1hop += 1
            tot_1hop_edges += h1
        if h2 > 0:
            t_2hop += 1
            tot_2hop_edges += h2
        if edges:
            t_trav += 1
            tot_edges += len(edges)
        if sel_e > 0:
            t_sel_edges += 1
            tot_sel_edges += sel_e
        if int(t.get("redacted_items_count") or 0) > 0:
            t_redacted += 1

    return {
        "sample_size": sample_size,
        "observation_period": obs_period,
        "recall_frequency_per_day": freq_per_day,
        "zero_result_tracking": "untracked_non_empty_only",
        "zero_result_count": None,
        "zero_result_denominator": None,
        "zero_result_rate": None,
        "redacted_selection_count": redacted_sel_count,
        "candidate_to_selection": {
            "total_candidates": total_cands,
            "total_selected": total_sel,
            "ratio": round(total_sel / total_cands, 4) if total_cands > 0 else None,
        },
        "strategy_distribution": dict(strategies.most_common()),
        "hop_usage": {
            "traces_with_1hop": t_1hop,
            "traces_with_2hop": t_2hop,
            "total_1hop_edges": tot_1hop_edges,
            "total_2hop_edges": tot_2hop_edges,
        },
        "latency_ms": {
            "median": _percentile(latencies, 0.50),
            "p95": _percentile(latencies, 0.95),
            "min": round(latencies[0], 3) if latencies else None,
            "max": round(latencies[-1], 3) if latencies else None,
        },
        "filtering_reasons": dict(reasons.most_common(15)),
        "rescued_count": rescued_count,
        "relationship_outcomes": {
            "traces_with_traversal": t_trav,
            "traces_with_selected_edges": t_sel_edges,
            "traces_with_aborted_overflow": t_overflow,
            "total_traversed_edges": tot_edges,
            "total_selected_edges": tot_sel_edges,
            "total_unselected_edges": max(0, tot_edges - tot_sel_edges),
        },
        "traces_with_redactions": t_redacted,
        "accuracy_disclaimer": ACCURACY_DISCLAIMER,
    }


def _read_traces_from_conn(
    conn: sqlite3.Connection,
    *,
    mem_snap: dict[str, Any],
    owner_id: str,
    profile_id: str,
    vchs: frozenset[str] | None,
    db_size_bytes: int | None,
    start: float,
) -> dict[str, Any]:
    # Read authoritative authorization inside the exact same read-only SQLite snapshot.
    tracing_authorized = _read_tracing_authorized_on_conn(conn)
    has_tbl = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name='recall_traces'"
    ).fetchone()
    if has_tbl is None:
        if tracing_authorized:
            return _unavailable(
                "awaiting_first_trace",
                tracing_authorized=True,
                tracing_state="enabled_awaiting_first_trace",
                db_present=False,
                db_size_bytes=db_size_bytes,
                start=start,
            )
        return _unavailable(
            "recall_traces_table_missing",
            tracing_authorized=False,
            tracing_state="disabled",
            db_present=False,
            db_size_bytes=db_size_bytes,
            start=start,
        )

    meta_row = conn.execute(
        "SELECT value FROM schema_meta WHERE key = ?",
        (TRACE_SCHEMA_META_KEY,),
    ).fetchone()
    schema_ver = str(meta_row[0]) if meta_row and meta_row[0] is not None else ""
    if schema_ver != SUPPORTED_TRACE_SCHEMA:
        return _unavailable(
            "unsupported_trace_schema",
            tracing_authorized=tracing_authorized,
            tracing_state="unavailable",
            db_present=True,
            db_size_bytes=db_size_bytes,
            schema_version=schema_ver or None,
            start=start,
        )

    foreign_owner_rows = int(conn.execute(
        "SELECT COUNT(*) FROM recall_traces WHERE profile_id = ? AND owner_user_id != ?",
        (profile_id, owner_id),
    ).fetchone()[0])
    stats_row = conn.execute(
        "SELECT COUNT(*), COALESCE(SUM(payload_bytes), 0) FROM recall_traces WHERE profile_id = ? AND owner_user_id = ?",
        (profile_id, owner_id),
    ).fetchone()
    owner_total_rows = int(stats_row[0])
    trace_storage_bytes = int(stats_row[1])
    truncated = owner_total_rows > TRACE_LIMIT
    rows = conn.execute(
        """
        SELECT * FROM recall_traces
        WHERE profile_id = ? AND owner_user_id = ?
        ORDER BY seq DESC
        LIMIT ?
        """,
        (profile_id, owner_id, TRACE_LIMIT),
    ).fetchall()

    auth_facts: dict[str, dict[str, Any]] = {
        str(f["id"]): f for f in (mem_snap.get("facts") or []) if f.get("id")
    }
    auth_rels: dict[str, dict[str, Any]] = {
        str(r["id"]): r
        for r in [*(mem_snap.get("relations") or []), *(mem_snap.get("historical_relations") or [])]
        if r.get("id")
    }

    traces: list[dict[str, Any]] = []
    excluded_channel_count = 0
    redacted_items_total = 0

    for row in rows:
        if str(row["profile_id"] or "") != profile_id or str(row["owner_user_id"] or "") != owner_id:
            excluded_channel_count += 1
            continue
        auth_ch = str(row["authorized_channel"] or "").strip().lower()
        if auth_ch and (vchs is None or auth_ch not in vchs):
            excluded_channel_count += 1
            continue

        raw_strats = _safe_json_list(row["strategies_json"])
        raw_cands = _safe_json_list(row["candidates_json"])
        raw_rejs = _safe_json_list(row["rejections_json"])
        raw_edges = _safe_json_list(row["traversed_edges_json"])
        raw_sels = _safe_json_list(row["selected_fact_ids_json"])
        raw_timings = _safe_json_dict(row["stage_timings_ms_json"])
        if None in (raw_strats, raw_cands, raw_rejs, raw_edges, raw_sels, raw_timings):
            excluded_channel_count += 1
            continue

        trace_redacted = int(row["redacted_fact_count"] or 0)

        cands_out: list[dict[str, Any]] = []
        sel_set_raw = {str(s) for s in raw_sels if s}
        for c in raw_cands:
            if not isinstance(c, dict):
                continue
            fid = str(c.get("fact_id") or "")
            fact = auth_facts.get(fid)
            if fact is None:
                trace_redacted += 1
                continue
            cands_out.append({
                "fact_id": fid,
                "rank": c.get("rank"),
                "score": c.get("score"),
                "dense_score": c.get("dense_score"),
                "fts_rank": c.get("fts_rank"),
                "exact_id_hits": int(c.get("exact_id_hits") or 0),
                "is_bridge": bool(c.get("is_bridge")),
                "hop": int(c.get("hop") or 0),
                "stage": str(c.get("stage") or "dense_fts"),
                "selected": fid in sel_set_raw,
                "entity": fact.get("entity") or "",
                "memory_type": fact.get("memory_type") or "",
                "applicable_channel": fact.get("applicable_channel") or "",
                "effective_status": fact.get("effective_status") or "",
                "content_preview": _preview(fact.get("content")),
            })

        sels_out: list[dict[str, Any]] = []
        for raw_fid in raw_sels:
            fid = str(raw_fid or "")
            fact = auth_facts.get(fid)
            if fact is None:
                trace_redacted += 1
                continue
            sels_out.append({
                "fact_id": fid,
                "entity": fact.get("entity") or "",
                "memory_type": fact.get("memory_type") or "",
                "applicable_channel": fact.get("applicable_channel") or "",
                "effective_status": fact.get("effective_status") or "",
                "content_preview": _preview(fact.get("content")),
            })

        rejs_out: list[dict[str, Any]] = []
        for r in raw_rejs:
            if not isinstance(r, dict):
                continue
            fid = str(r.get("fact_id") or "")
            rescued = bool(r.get("rescued"))
            if fid:
                fact = auth_facts.get(fid)
                if fact is None:
                    trace_redacted += 1
                    continue
                rejs_out.append({
                    "fact_id": fid,
                    "reason_code": str(r.get("reason_code") or "filtered"),
                    "stage": str(r.get("stage") or "gate_select"),
                    "rescued": rescued,
                    "entity": fact.get("entity") or "",
                    "content_preview": _preview(fact.get("content"), 90),
                })
            else:
                rejs_out.append({
                    "fact_id": "",
                    "reason_code": str(r.get("reason_code") or "filtered"),
                    "stage": str(r.get("stage") or "bounded"),
                    "rescued": rescued,
                    "entity": "",
                    "content_preview": "",
                })

        edges_raw_auth: list[dict[str, Any]] = []
        for e in raw_edges:
            if not isinstance(e, dict):
                continue
            rid = str(e.get("rel_id") or "")
            sfid = str(e.get("source_fact_id") or "")
            afid = str(e.get("anchor_fact_id") or "")
            tfid = str(e.get("target_fact_id") or "")
            rel = auth_rels.get(rid)
            sfact = auth_facts.get(sfid)
            afact = auth_facts.get(afid) if afid else None
            tfact = auth_facts.get(tfid) if tfid else None
            # Fail-closed: require live authorized relationship, source fact, and any recorded anchor/target fact.
            if (
                rel is None
                or sfact is None
                or (afid and afact is None)
                or (tfid and tfact is None)
            ):
                trace_redacted += 1
                continue
            raw_stages = e.get("stages")
            st_list = [str(s) for s in raw_stages if s] if isinstance(raw_stages, list) else [str(e.get("stage") or "structured_1hop")]
            edges_raw_auth.append({
                "rel_id": rid,
                "source_fact_id": sfid,
                "anchor_fact_id": afid,
                "anchor_preview": _preview(afact.get("content"), 90) if afact is not None else "",
                "target_fact_id": tfid,
                "target_preview": _preview(tfact.get("content"), 90) if tfact is not None else "",
                # All readable labels resolved strictly at read time from live authorized relationship row.
                "subject_entity_id": str(rel.get("subject_entity_id") or ""),
                "object_entity_id": str(rel.get("object_entity_id") or ""),
                "subject_name": str(rel.get("subject_name") or ""),
                "object_name": str(rel.get("object_name") or ""),
                "predicate": str(rel.get("predicate") or ""),
                "polarity": str(rel.get("polarity") or "positive"),
                "effective_status": str(rel.get("effective_status") or rel.get("status") or "active"),
                "direction": "incoming" if e.get("direction") == "incoming" else "outgoing",
                "hop_depth": 2 if int(e.get("hop_depth") or 1) >= 2 else 1,
                "stage": str(e.get("stage") or (st_list[0] if st_list else "structured_1hop")),
                "stages": list(dict.fromkeys(st_list)),
                "selected": bool(e.get("selected")),
                "selected_stage": str(e.get("selected_stage")) if e.get("selected_stage") else None,
                "source_preview": _preview(sfact.get("content"), 110),
            })

        edges_out = _dedupe_authorized_edges(edges_raw_auth)
        hop_1_count = len({e["rel_id"] for e in edges_out if e["hop_depth"] == 1})
        hop_2_count = len({e["rel_id"] for e in edges_out if e["hop_depth"] == 2})
        max_hop = 2 if hop_2_count > 0 else (1 if hop_1_count > 0 else 0)

        ctx_inc = row["context_inclusion"]
        if ctx_inc not in {"prefetch_injected", "tool_returned", "empty"}:
            ctx_inc = None

        selection_redacted = False
        if (len(raw_sels) > 0 and len(sels_out) == 0) or (ctx_inc is None and len(sels_out) == 0):
            ctx_inc = None
            selection_redacted = True

        redacted_items_total += trace_redacted
        ts_utc = str(row["ts_utc"] or "")
        ts_athens = bridge_reader.to_athens_iso(ts_utc) or ts_utc
        date_athens = ts_athens[:10] if len(ts_athens) >= 10 else ""
        session_scoped = bool(row["session_scoped"])
        redacted_only = (session_scoped or selection_redacted) and not sels_out and not cands_out and trace_redacted > 0

        timings_clean = {
            k: (round(float(raw_timings[k]), 3) if isinstance(raw_timings.get(k), (int, float)) else None)
            for k in (
                "query_prep_ms",
                "dense_fts_ms",
                "structured_expand_ms",
                "gate_select_ms",
                "bounded_expand_ms",
                "format_ms",
            )
        }

        traces.append({
            "trace_id": str(row["trace_id"] or ""),
            "ts_utc": ts_utc,
            "ts_athens": ts_athens,
            "date_athens": date_athens,
            "authorized_channel": auth_ch or "channel-neutral",
            "entry_point": str(row["entry_point"] or "prefetch"),
            "scoring_version": str(row["scoring_version"] or "hybrid_v1"),
            "strategies": [str(s) for s in raw_strats if isinstance(s, str)],
            "candidates": cands_out,
            "rejections": rejs_out,
            "traversed_edges": edges_out,
            "selected_facts": sels_out,
            "selected_count": len(sels_out),
            "selection_redacted": selection_redacted,
            "hop_1_count": hop_1_count,
            "hop_2_count": hop_2_count,
            "max_hop": max_hop,
            "context_inclusion": ctx_inc,
            "stage_timings_ms": timings_clean,
            "total_latency_ms": round(float(row["total_latency_ms"] or 0.0), 3),
            "redacted_items_count": trace_redacted,
            "redacted_only": redacted_only,
            "payload_bytes": int(row["payload_bytes"] or 0),
        })

    if owner_total_rows == 0:
        tracing_state = "enabled_awaiting_first_trace" if tracing_authorized else "disabled"
    else:
        tracing_state = "enabled_with_traces" if tracing_authorized else "disabled_with_traces"

    return {
        "status": "ok",
        "reason": None,
        "tracing_authorized": tracing_authorized,
        "tracing_state": tracing_state,
        "db_present": True,
        "schema_version": SUPPORTED_TRACE_SCHEMA,
        "score_definitions": dict(SCORE_DEFINITIONS),
        "traces": traces,
        "quality_dashboard": _compute_quality_dashboard(traces),
        "truncated": truncated,
        "excluded_traces_count": excluded_channel_count + foreign_owner_rows,
        "redacted_items_total": redacted_items_total,
        "retention_cap": RETENTION_CAP,
        "db_size_bytes": db_size_bytes,
        "trace_storage_bytes": trace_storage_bytes,
        "duration_ms": round((time.perf_counter() - start) * 1000, 1),
    }


def recall_traces_snapshot(
    home: Path,
    mem_snap: dict[str, Any],
    ctx: Any,
    *,
    verified_channels: frozenset[str] | set[str] | None = None,
    conn: sqlite3.Connection | None = None,
) -> dict[str, Any]:
    """Read and live-reauthorize recall traces from optional table inside astakos_memory.db (read-only)."""
    start = time.perf_counter()
    home_path = Path(home)
    db_path = home_path / "astakos_memory" / "astakos_memory.db"
    if _is_unsafe_trace_path(db_path):
        return _unavailable(
            "unsafe_trace_db_path",
            tracing_authorized=None,
            tracing_state="unavailable",
            db_present=db_path.exists() or db_path.is_symlink(),
            start=start,
        )
    if conn is None and not db_path.is_file():
        return _unavailable(
            "recall_traces_table_missing",
            tracing_authorized=False,
            tracing_state="disabled",
            db_present=False,
            start=start,
        )

    try:
        db_size_bytes = db_path.stat().st_size if db_path.is_file() else None
    except OSError:
        db_size_bytes = None

    owner_id = str(getattr(ctx, "user_id", "") or "").strip()
    profile_id = str(getattr(ctx, "profile_id", "") or "").strip()
    if not owner_id or not profile_id:
        return _unavailable(
            "missing_owner_or_profile",
            tracing_authorized=None,
            tracing_state="unavailable",
            db_present=db_path.is_file(),
            db_size_bytes=db_size_bytes,
            start=start,
        )

    vchs = (
        frozenset(str(c).strip().lower() for c in verified_channels if str(c).strip())
        if verified_channels is not None
        else None
    )

    if conn is not None:
        try:
            return _read_traces_from_conn(
                conn,
                mem_snap=mem_snap,
                owner_id=owner_id,
                profile_id=profile_id,
                vchs=vchs,
                db_size_bytes=db_size_bytes,
                start=start,
            )
        except sqlite3.Error:
            return _unavailable(
                "recall_traces_db_unreadable",
                tracing_authorized=None,
                tracing_state="unavailable",
                db_present=db_path.is_file(),
                db_size_bytes=db_size_bytes,
                start=start,
            )

    local_conn: sqlite3.Connection | None = None
    try:
        uri = f"{db_path.resolve().as_uri()}?mode=ro"
        local_conn = sqlite3.connect(uri, uri=True, timeout=1.0, isolation_level=None)
        local_conn.row_factory = sqlite3.Row
        local_conn.execute("PRAGMA query_only=ON")
        local_conn.execute("PRAGMA trusted_schema=OFF")
        local_conn.execute("BEGIN")
        try:
            return _read_traces_from_conn(
                local_conn,
                mem_snap=mem_snap,
                owner_id=owner_id,
                profile_id=profile_id,
                vchs=vchs,
                db_size_bytes=db_size_bytes,
                start=start,
            )
        finally:
            try:
                local_conn.execute("ROLLBACK")
            except Exception:
                pass
    except sqlite3.Error:
        return _unavailable(
            "recall_traces_db_unreadable",
            tracing_authorized=None,
            tracing_state="unavailable",
            db_present=True,
            db_size_bytes=db_size_bytes,
            start=start,
        )
    finally:
        if local_conn is not None:
            try:
                local_conn.close()
            except Exception:
                pass


def safe_check_summary(trace_snap: dict[str, Any]) -> dict[str, Any]:
    qd = trace_snap.get("quality_dashboard") or {}
    lat = qd.get("latency_ms") or {}
    return {
        "status": trace_snap.get("status"),
        "reason": trace_snap.get("reason"),
        "tracing_authorized": trace_snap.get("tracing_authorized"),
        "tracing_state": trace_snap.get("tracing_state"),
        "db_present": trace_snap.get("db_present"),
        "trace_count": len(trace_snap.get("traces") or []),
        "truncated": bool(trace_snap.get("truncated")),
        "excluded_traces_count": trace_snap.get("excluded_traces_count", 0),
        "redacted_items_total": trace_snap.get("redacted_items_total", 0),
        "zero_result_tracking": qd.get("zero_result_tracking", "untracked_non_empty_only"),
        "zero_result_count": None,
        "zero_result_denominator": None,
        "redacted_selection_count": qd.get("redacted_selection_count", 0),
        "median_latency_ms": lat.get("median"),
        "p95_latency_ms": lat.get("p95"),
        "db_size_bytes": trace_snap.get("db_size_bytes"),
        "trace_storage_bytes": trace_snap.get("trace_storage_bytes", 0),
    }
