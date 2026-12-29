"""Phase 3.5 Explorer regression tests: feedback, temporal/DST, graph provenance, Bridge outcome_checkin."""
from __future__ import annotations

from contextlib import closing
import hashlib
import json
import os
from pathlib import Path
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import bridge_reader  # noqa: E402
import server  # noqa: E402
from tests import test_explorer  # noqa: E402


def _sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _contains_key_or_value(obj, *, forbidden_key: str, forbidden_values: tuple[str, ...]) -> bool:
    if isinstance(obj, dict):
        for k, v in obj.items():
            if k == forbidden_key:
                return True
            if _contains_key_or_value(v, forbidden_key=forbidden_key, forbidden_values=forbidden_values):
                return True
    elif isinstance(obj, list):
        for item in obj:
            if _contains_key_or_value(item, forbidden_key=forbidden_key, forbidden_values=forbidden_values):
                return True
    elif isinstance(obj, str):
        for val in forbidden_values:
            if val in obj:
                return True
    return False


class Phase35ExplorerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        if test_explorer.SOURCE_AUTHZ is None:
            raise RuntimeError("Could not locate astakos_memory/authz.py for synthetic fixture tests.")

    def _init_home(self, *, telegram_linked: bool = True) -> tuple[Path, object, object, object]:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        home = Path(tmp.name)
        (home / "plugins" / "astakos-memory").mkdir(parents=True)
        shutil.copy2(test_explorer.SOURCE_AUTHZ, home / "plugins" / "astakos-memory" / "authz.py")
        (home / "astakos_memory").mkdir(parents=True)
        links: dict[str, dict[str, str]] = {"desktop": {"local": "owner-1"}}
        if telegram_linked:
            links["telegram"] = {"tg-owner": "owner-1"}
        (home / "astakos_memory" / "owner-links.json").write_text(json.dumps(links), encoding="utf-8")
        policy, ctx, scope = server.load_owner_inspection_scope(home)
        db_path = home / "astakos_memory" / "astakos_memory.db"
        test_explorer._create_schema_v3_db(db_path, ctx.profile_id)
        return home, policy, ctx, scope

    def _add_feedback_table(self, db_path: Path) -> None:
        with closing(sqlite3.connect(str(db_path))) as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS fact_feedback (
                    fact_id            TEXT PRIMARY KEY,
                    profile_id         TEXT NOT NULL,
                    helpful_count      INTEGER NOT NULL DEFAULT 0,
                    irrelevant_count   INTEGER NOT NULL DEFAULT 0,
                    last_feedback_kind TEXT NOT NULL DEFAULT '',
                    last_feedback_at   TEXT NOT NULL DEFAULT '',
                    last_feedback_by   TEXT NOT NULL DEFAULT ''
                )
                """
            )
            conn.commit()

    def _write_bridge_config(self, home: Path, *, recheck_hours: dict | None = None) -> None:
        hours = recheck_hours if recheck_hours is not None else {"outcome_checkin": 24, "repair": 48}
        hours_yaml = "\n".join(f"            {k}: {v}" for k, v in hours.items())
        cfg_text = (
            "plugins:\n"
            "  enabled:\n"
            "    - astakos-followup-bridge\n"
            "  entries:\n"
            "    astakos-followup-bridge:\n"
            "      settings:\n"
            "        owner_id: owner-1\n"
            "        channel: telegram\n"
            "        recipient: tg-owner\n"
            "        language: el\n"
            "        cron_enabled: true\n"
            "        live_delivery_enabled: false\n"
            "        automatic_detection: true\n"
            "        automatic_creation: true\n"
            "        automatic_enrollment: true\n"
            "        automatic_recheck_hours:\n"
            f"{hours_yaml}\n"
        )
        (home / "config.yaml").write_text(cfg_text, encoding="utf-8")

    def test_feedback_unavailable_vs_empty_vs_observed_and_privacy(self) -> None:
        home, policy, ctx, scope = self._init_home(telegram_linked=False)
        db_path = home / "astakos_memory" / "astakos_memory.db"
        now = "2026-12-18T15:00:00+00:00"

        # 1. Missing fact_feedback table degrades gracefully -> unavailable (NOT zero observations).
        snap_missing = server.snapshot(db_path, policy, ctx, now=now, verified_channels=scope.verified_channels)
        self.assertEqual(snap_missing["feedback_summary"]["status"], "unavailable")
        self.assertEqual(snap_missing["feedback_summary"]["reason"], "fact_feedback_table_missing")
        self.assertTrue(all(f["feedback"] is None for f in snap_missing["facts"]))

        # 2. Empty fact_feedback table -> no_observations (distinct from unavailable).
        self._add_feedback_table(db_path)
        snap_empty = server.snapshot(db_path, policy, ctx, now=now, verified_channels=scope.verified_channels)
        self.assertEqual(snap_empty["feedback_summary"]["status"], "no_observations")
        self.assertEqual(snap_empty["feedback_summary"]["facts_with_feedback"], 0)
        self.assertTrue(all(f["feedback"] is not None and f["feedback"]["observed"] is False for f in snap_empty["facts"]))

        # 3. Populated feedback: authorized, zero-count outdated, invalid kind/ts, and forbidden rows.
        with closing(sqlite3.connect(str(db_path))) as conn:
            # Add a revoked fact (count only, content and feedback excluded).
            conn.execute(
                "INSERT INTO facts (id,profile_id,owner_user_id,visibility,scope,session_id,"
                "applicable_channel,origin_channel,memory_type,slot_key,entity,entity_id,attribute,domain,"
                "content,status,revision,observed_at,valid_from,created_at,updated_at) "
                "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                ("f-revoked", ctx.profile_id, "owner-1", "user_private", "global", "",
                 None, "desktop", "fact", "", "RevEnt", "ent-rev", "", "ops",
                 "REVOKED_CONTENT_SENTINEL", "revoked", 1, now, now, now, now),
            )
            conn.execute(
                "INSERT INTO facts (id,profile_id,owner_user_id,visibility,scope,session_id,"
                "applicable_channel,origin_channel,memory_type,slot_key,entity,entity_id,attribute,domain,"
                "content,status,revision,observed_at,valid_from,created_at,updated_at) "
                "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                ("f-other-prof", "other-profile", "owner-1", "user_private", "global", "",
                 None, "desktop", "fact", "", "OtherProf", "ent-op", "", "ops",
                 "OTHER_PROFILE_CONTENT_SENTINEL", "active", 1, now, now, now, now),
            )
            rows = [
                ("f-active-1", ctx.profile_id, 3, 1, "helpful", "2026-10-25T00:30:00+00:00", "SECRET_OWNER_BY_1"),
                ("f-active-2", ctx.profile_id, 0, 0, "outdated", "2026-10-25T01:30:00+00:00", "SECRET_OWNER_BY_2"),
                ("f-active-iso", ctx.profile_id, 0, 2, "not_a_real_kind", "not-a-timestamp", "SECRET_OWNER_BY_3"),
                # Out-of-scope rows that MUST NOT leak or inflate totals:
                ("f-forgotten", ctx.profile_id, 99, 99, "helpful", now, "SECRET_FORGOTTEN_BY"),
                ("f-revoked", ctx.profile_id, 88, 88, "helpful", now, "SECRET_REVOKED_BY"),
                ("f-foreign", ctx.profile_id, 77, 77, "helpful", now, "SECRET_FOREIGN_BY"),
                ("f-session", ctx.profile_id, 66, 66, "helpful", now, "SECRET_SESSION_BY"),
                ("f-tg-secret", ctx.profile_id, 55, 55, "helpful", now, "SECRET_UNVERIFIED_TG_BY"),
                ("f-other-prof", "other-profile", 44, 44, "helpful", now, "SECRET_OTHER_PROF_BY"),
            ]
            conn.executemany(
                "INSERT INTO fact_feedback (fact_id,profile_id,helpful_count,irrelevant_count,"
                "last_feedback_kind,last_feedback_at,last_feedback_by) VALUES (?,?,?,?,?,?,?)",
                rows,
            )
            conn.commit()

        before_hash = _sha256_file(db_path)
        snap = server.snapshot(db_path, policy, ctx, now=now, verified_channels=scope.verified_channels)
        after_hash = _sha256_file(db_path)
        self.assertEqual(before_hash, after_hash)

        # Revoked status count present, content and channel excluded.
        self.assertEqual(snap["statuses"].get("revoked"), 1)
        self.assertFalse(
            _contains_key_or_value(
                snap,
                forbidden_key="last_feedback_by",
                forbidden_values=(
                    "REVOKED_CONTENT_SENTINEL",
                    "OTHER_PROFILE_CONTENT_SENTINEL",
                    "SECRET_OWNER_BY_1",
                    "SECRET_OWNER_BY_2",
                    "SECRET_OWNER_BY_3",
                    "SECRET_FORGOTTEN_BY",
                    "SECRET_REVOKED_BY",
                    "SECRET_FOREIGN_BY",
                    "SECRET_SESSION_BY",
                    "SECRET_UNVERIFIED_TG_BY",
                    "SECRET_OTHER_PROF_BY",
                ),
            )
        )

        fbs = snap["feedback_summary"]
        self.assertEqual(fbs["status"], "observed")
        self.assertEqual(fbs["facts_with_feedback"], 3)
        self.assertEqual(fbs["facts_zero_counts"], 1)
        self.assertEqual(fbs["total_helpful"], 3)
        self.assertEqual(fbs["total_irrelevant"], 3)
        self.assertEqual(fbs["by_kind"], {"helpful": 1, "outdated": 1})
        # EU fall-back DST check: 01:30 UTC on 2026-10-25 is EET (+02:00) = 03:30+02:00.
        self.assertEqual(fbs["last_feedback_at"], "2026-10-25T03:30:00+02:00")

        by_id = {f["id"]: f for f in snap["facts"]}
        # EU DST before fall-back: 00:30 UTC on 2026-10-25 is EEST (+03:00) = 03:30+03:00.
        self.assertEqual(by_id["f-active-1"]["feedback"]["last_feedback_at"], "2026-10-25T03:30:00+03:00")
        self.assertEqual(by_id["f-active-2"]["feedback"], {
            "observed": True,
            "helpful_count": 0,
            "irrelevant_count": 0,
            "last_feedback_kind": "outdated",
            "last_feedback_at": "2026-10-25T03:30:00+02:00",
        })
        self.assertEqual(by_id["f-active-iso"]["feedback"]["last_feedback_kind"], "")
        self.assertIsNone(by_id["f-active-iso"]["feedback"]["last_feedback_at"])
        self.assertFalse(by_id["f-expired"]["feedback"]["observed"])

    def test_temporal_boundaries_dst_invalid_timestamps_and_lineage_filtering(self) -> None:
        home, policy, ctx, scope = self._init_home(telegram_linked=False)
        db_path = home / "astakos_memory" / "astakos_memory.db"
        now = "2026-03-29T00:30:00+00:00"  # Spring-forward day in Europe/Athens (02:30 EET)

        with closing(sqlite3.connect(str(db_path))) as conn:
            # Expiring in 3 days (<=7d), active beyond 7d, invalid valid_until, empty valid_until,
            # future edge, and lineage JSON referencing visible + hidden IDs.
            extra_facts = [
                ("f-exp-soon", ctx.profile_id, "owner-1", "user_private", "global", "", None, "desktop",
                 "temporary_state", "Beacon", "ent-beacon", "Active expiring in 3 days", "active",
                 "2026-03-28T10:00:00+00:00", "2026-04-01T00:30:00+00:00", "[]", "[]"),
                ("f-exp-later", ctx.profile_id, "owner-1", "user_private", "global", "", None, "desktop",
                 "temporary_state", "Beacon", "ent-beacon", "Active expiring in 15 days", "active",
                 "2026-03-28T10:00:00+00:00", "2026-04-13T00:30:00+00:00", "[]", "[]"),
                ("f-invalid-vu", ctx.profile_id, "owner-1", "user_private", "global", "", None, "desktop",
                 "fact", "Glitch", "ent-glitch", "Invalid valid_until must not look permanent", "active",
                 "2026-03-28T10:00:00+00:00", "not-a-date", "[]", "[]"),
                ("f-empty-vu", ctx.profile_id, "owner-1", "user_private", "global", "", None, "desktop",
                 "fact", "Glitch", "ent-glitch", "Empty string valid_until must be invalid", "active",
                 "2026-03-28T10:00:00+00:00", "", "[]", "[]"),
                ("f-lineage", ctx.profile_id, "owner-1", "user_private", "global", "", None, "desktop",
                 "fact", "Vortex", "ent-vortex", "Split/merged lineage test", "active",
                 "2026-03-28T10:00:00+00:00", None,
                 json.dumps(["f-active-1", "f-forgotten", "f-tg-secret", "f-foreign"]),
                 json.dumps(["f-sup-1", "f-session", "f-tg-secret"])),
            ]
            for (fid, prof, owner, vis, sc, sid, app_ch, orig, mtype, ent, eid, content, st, vf, vu, sup_j, mrg_j) in extra_facts:
                conn.execute(
                    "INSERT INTO facts (id,profile_id,owner_user_id,visibility,scope,session_id,"
                    "applicable_channel,origin_channel,memory_type,entity,entity_id,content,status,revision,"
                    "observed_at,valid_from,valid_until,superseded_by_ids_json,merged_from_json,created_at,updated_at) "
                    "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                    (fid, prof, owner, vis, sc, sid, app_ch, orig, mtype, ent, eid, content, st, 1,
                     "2026-03-29T01:15:00+00:00", vf, vu, sup_j, mrg_j, vf, now),
                )
            # Future edge + invalid-timestamp edge
            conn.execute(
                "INSERT INTO entity_relationships (id,profile_id,subject_entity_id,subject_name,predicate,"
                "object_entity_id,object_name,source_fact_id,confidence,polarity,status,valid_from,valid_until,"
                "visibility,session_id,owner_user_id,applicable_channel,created_at,updated_at) "
                "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                ("r-future", ctx.profile_id, "ent-vortex", "Vortex", "scheduled_for", "ent-atlas", "Atlas",
                 "f-future", 0.9, "positive", "active", "2026-12-25T12:00:00+00:00", None,
                 "user_private", "", "owner-1", None, now, now),
            )
            conn.execute(
                "INSERT INTO entity_relationships (id,profile_id,subject_entity_id,subject_name,predicate,"
                "object_entity_id,object_name,source_fact_id,confidence,polarity,status,valid_from,valid_until,"
                "visibility,session_id,owner_user_id,applicable_channel,created_at,updated_at) "
                "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                ("r-invalid-ts", ctx.profile_id, "ent-glitch", "Glitch", "broken_ts", "ent-atlas", "Atlas",
                 "f-invalid-vu", 0.7, "positive", "active", "2026-03-28T10:00:00+00:00", "bad-end",
                 "user_private", "", "owner-1", None, now, now),
            )
            conn.execute(
                "INSERT INTO entity_relationships (id,profile_id,subject_entity_id,subject_name,predicate,"
                "object_entity_id,object_name,source_fact_id,confidence,polarity,status,valid_from,valid_until,"
                "visibility,session_id,owner_user_id,applicable_channel,created_at,updated_at) "
                "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                ("r-exp-mar", ctx.profile_id, "ent-beacon", "Beacon", "old_window", "ent-atlas", "Atlas",
                 "f-exp-soon", 0.85, "positive", "active", "2026-03-01T00:00:00+00:00", "2026-03-20T00:00:00+00:00",
                 "user_private", "", "owner-1", None, now, now),
            )
            conn.commit()

        snap = server.snapshot(db_path, policy, ctx, now=now, verified_channels=scope.verified_channels)
        by_id = {f["id"]: f for f in snap["facts"]}

        # Spring-forward DST check: 01:15 UTC on 2026-03-29 is EEST (+03:00) = 04:15+03:00.
        self.assertEqual(by_id["f-exp-soon"]["observed_at"], "2026-03-29T04:15:00+03:00")
        self.assertTrue(by_id["f-exp-soon"]["expiring_soon"])
        self.assertFalse(by_id["f-exp-later"]["expiring_soon"])
        self.assertEqual(by_id["f-invalid-vu"]["temporal_state"], "invalid_timestamp")
        self.assertEqual(by_id["f-invalid-vu"]["valid_until_state"], "invalid")
        self.assertTrue(by_id["f-invalid-vu"]["timestamp_invalid"])
        self.assertEqual(by_id["f-empty-vu"]["valid_until_state"], "invalid")
        self.assertTrue(by_id["f-empty-vu"]["timestamp_invalid"])
        self.assertEqual(by_id["f-active-1"]["valid_until_state"], "unset")

        # Lineage JSON strictly filtered to authorized visible facts.
        self.assertEqual(by_id["f-lineage"]["superseded_by_ids"], ["f-active-1"])
        self.assertEqual(by_id["f-lineage"]["merged_from"], ["f-sup-1"])

        tm = snap["temporal_summary"]
        self.assertEqual([r["id"] for r in tm["expiring_soon"]], ["f-exp-soon"])
        self.assertEqual(tm["invalid_timestamp_count"], 2)
        self.assertGreaterEqual(tm["future_valid_count"], 1)

        # Graph quality & provenance enrichment.
        hist_edges = {e["id"]: e for e in snap["historical_relations"]}
        self.assertIn("r-future", hist_edges)
        self.assertEqual(hist_edges["r-future"]["temporal_state"], "future")
        self.assertEqual(hist_edges["r-future"]["source_origin_channel"], "desktop")
        self.assertEqual(hist_edges["r-future"]["source_provenance"], "curator")
        self.assertIn("r-invalid-ts", hist_edges)
        self.assertEqual(hist_edges["r-invalid-ts"]["temporal_state"], "invalid_timestamp")
        self.assertTrue(hist_edges["r-invalid-ts"]["timestamp_invalid"])
        self.assertIn("r-exp-mar", hist_edges)
        self.assertEqual(hist_edges["r-exp-mar"]["temporal_state"], "expired")
        self.assertIn("r-exp", hist_edges)
        # r-exp starts in Dec 2026, so as of Mar 2026 it is genuinely future.
        self.assertEqual(hist_edges["r-exp"]["temporal_state"], "future")
        # Out-of-scope edges stay excluded.
        all_edge_ids = {e["id"] for e in snap["relations"]} | set(hist_edges.keys())
        self.assertNotIn("r-tg", all_edge_ids)
        self.assertNotIn("r-foreign", all_edge_ids)
        self.assertNotIn("r-forg", all_edge_ids)

    def test_bridge_outcome_checkin_reasons_and_graceful_config_absence(self) -> None:
        home, policy, ctx, scope = self._init_home(telegram_linked=True)
        br_db = home / "plugin-data" / "astakos-followup-bridge" / "bridge.db"
        test_explorer._create_bridge_v6_db(br_db, ctx.profile_id)
        now = "2026-12-18T12:00:00+00:00"
        past = "2026-12-10T12:00:00+00:00"
        future = "2026-12-20T12:00:00+00:00"

        cfg_scope = bridge_reader._fingerprint([ctx.profile_id, "owner-1", "telegram"])
        with closing(sqlite3.connect(str(br_db))) as conn:
            # Add an outcome_checkin follow-up (scheduled, no delivery yet).
            conn.execute(
                "INSERT INTO followups ("
                "id,dedup_key,profile_id,owner_user_id,visibility,origin_channel,applicable_channel,"
                "delivery_channel,root_fact_id,bound_fact_id,bound_revision,bound_slot_key,"
                "bound_content_sha256,bound_valid_from_utc,bound_valid_until_utc,bound_entity,"
                "bound_attribute,title,trigger_kind,condition_json,timezone,next_eval_at_utc,"
                "deadline_utc,status,sends_count,max_sends,created_at_utc,updated_at_utc"
                ") VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                ("fu-checkin", "k-ci", ctx.profile_id, "owner-1", "user_private", "telegram", "telegram",
                 "telegram", "f-active-1", "f-active-1", 2, "vortex.host",
                 _sha256_text("Vortex is hosted on Atlas."), now, None, "Vortex", "host",
                 "Πώς πήγε η μετάβαση;", "scheduled_recheck",
                 json.dumps({"category": "outcome_checkin", "bridge_m4_review": True}),
                 "Europe/Athens", future, None, "active", 0, 1, now, now),
            )
            # Add an expired follow-up to verify expiry_reason without stale leakage onto active rows.
            conn.execute(
                "INSERT INTO followups ("
                "id,dedup_key,profile_id,owner_user_id,visibility,origin_channel,applicable_channel,"
                "delivery_channel,root_fact_id,bound_fact_id,bound_revision,bound_slot_key,"
                "bound_content_sha256,bound_valid_from_utc,bound_valid_until_utc,bound_entity,"
                "bound_attribute,title,trigger_kind,condition_json,timezone,next_eval_at_utc,"
                "deadline_utc,status,sends_count,max_sends,created_at_utc,updated_at_utc"
                ") VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                ("fu-exp", "k-exp", ctx.profile_id, "owner-1", "user_private", "desktop", None,
                 "telegram", "f-active-1", "f-active-1", 2, "vortex.host",
                 _sha256_text("Vortex is hosted on Atlas."), past, now, "Vortex", "host",
                 "Expired policy check", "scheduled_recheck",
                 json.dumps({"category": "recheck"}),
                 "Europe/Athens", past, None, "expired", 0, 1, past, now),
            )
            # Candidate rows for outcome_checkin (enrolled, proposed disabled, rejected anchor)
            cand_rows = [
                ("c-ci-1", cfg_scope, "ck-1", "f-active-1", 2, "outcome_checkin", "outcome_checkin",
                 "scheduled_recheck", "enrolled", "outcome_checkin", "deterministic", "outcome_checkin",
                 future, None, 1, 1, "fu-checkin", now, now),
                ("c-ci-2", cfg_scope, "ck-2", "f-active-2", 1, "outcome_checkin", "outcome_checkin",
                 "scheduled_recheck", "proposed", "outcome_checkin_policy_disabled", "deterministic", "",
                 None, None, 1, 1, None, now, now),
                ("c-ci-3", cfg_scope, "ck-3", "f-active-iso", 1, "outcome_checkin", "outcome_checkin",
                 "scheduled_recheck", "rejected", "checkin_has_reminder_anchor", "deterministic", "",
                 None, None, 1, 1, None, now, now),
            ]
            conn.executemany(
                "INSERT INTO candidate_cases VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                cand_rows,
            )
            # Reconciliation & structured completion events
            ev_rows = [
                ("fu-ok", now, "STRUCTURED_STATUS_COMPLETED", "reconciler", "desktop", None, "active", "completed",
                 json.dumps({"reason": "structured_status_completed", "category": "outcome_checkin"})),
                ("fu-unc", past, "FACT_REVOKED", "reconciler", "", None, "active", "cancelled",
                 json.dumps({"reason": "bound_fact_revoked"})),
                ("fu-exp", now, "EVENT_POLICY_EXPIRED", "reconciler", "", None, "active", "expired",
                 json.dumps({"reason": "event_policy_expiry_passed"})),
                # Stale expiry event on an active follow-up must NOT surface as expiry_reason.
                ("fu-ok", past, "EVENT_POLICY_EXPIRED", "reconciler", "", None, "active", "active",
                 json.dumps({"reason": "stale_expiry_should_not_show"})),
                ("fu-miss", now, "STRUCTURED_STATUS_CANCELLED", "reconciler", "", None, "active", "cancelled",
                 json.dumps({"reason": "structured_status_cancelled"})),
            ]
            conn.executemany(
                "INSERT INTO followup_events (followup_id,ts_utc,event_type,actor,source_channel,"
                "curator_log_id,old_status,new_status,detail_json) VALUES (?,?,?,?,?,?,?,?,?)",
                ev_rows,
            )
            conn.commit()

        # 1. Without Bridge config: candidate_decisions MUST be None (unavailable, not zero).
        mem_snap = server.snapshot(home / "astakos_memory" / "astakos_memory.db", policy, ctx, now=now, verified_channels=scope.verified_channels)
        br_nocfg = bridge_reader.bridge_snapshot(home, mem_snap, policy, ctx, now=now, verified_channels=scope.verified_channels)
        self.assertEqual(br_nocfg["status"], "ok")
        self.assertIsNone(br_nocfg["outcome_checkin_summary"]["candidate_decisions"])
        self.assertIsNone(br_nocfg["outcome_checkin_summary"]["policy_recheck_hours"])
        self.assertEqual(br_nocfg["outcome_checkin_summary"]["followup_count"], 1)

        # 2. With Bridge config: full outcome_checkin policy, decisions, reasons, and event categories.
        self._write_bridge_config(home, recheck_hours={"outcome_checkin": 24, "repair": 48})
        mem_db = home / "astakos_memory" / "astakos_memory.db"
        mem_before, br_before = _sha256_file(mem_db), _sha256_file(br_db)

        full_snap = server.home_snapshot(home, now=now)
        br = full_snap["bridge"]
        self.assertEqual(_sha256_file(mem_db), mem_before)
        self.assertEqual(_sha256_file(br_db), br_before)

        oc = br["outcome_checkin_summary"]
        self.assertEqual(oc["policy_recheck_hours"], 24)
        self.assertEqual(oc["followup_count"], 1)
        self.assertEqual(oc["delivery_states"], {"scheduled": 1})
        self.assertEqual(oc["candidate_decisions"], {"enrolled": 1, "proposed": 1, "rejected": 1})
        self.assertEqual(oc["candidate_reasons_by_decision"]["proposed"], {"outcome_checkin_policy_disabled": 1})
        self.assertEqual(oc["candidate_reasons_by_decision"]["rejected"], {"checkin_has_reminder_anchor": 1})
        self.assertEqual(br["operational_mode"]["automatic_recheck_hours"], {"outcome_checkin": 24, "repair": 48})

        fus = {f["id"]: f for f in br["followups"]}
        self.assertTrue(fus["fu-checkin"]["is_outcome_checkin"])
        self.assertEqual(fus["fu-checkin"]["scheduling_reason"], "outcome_checkin")
        self.assertIsNone(fus["fu-checkin"]["hold_reason"])
        self.assertIsNone(fus["fu-checkin"]["expiry_reason"])
        self.assertEqual(fus["fu-exp"]["expiry_reason"], "event_policy_expiry_passed")
        self.assertIsNone(fus["fu-ok"]["expiry_reason"])

        # Event categories & reconciliation counts
        self.assertEqual(br["reconciliation_outcomes"].get("FACT_REVOKED"), 1)
        self.assertEqual(br["reconciliation_outcomes"].get("STRUCTURED_STATUS_COMPLETED"), 1)
        self.assertEqual(br["reconciliation_outcomes"].get("STRUCTURED_STATUS_CANCELLED"), 1)
        ev_by_type = {e["event_type"]: e for e in br["events"]}
        self.assertEqual(ev_by_type["STRUCTURED_STATUS_COMPLETED"]["category"], "completion")
        self.assertEqual(ev_by_type["STRUCTURED_STATUS_COMPLETED"]["detail"]["category"], "outcome_checkin")
        self.assertEqual(ev_by_type["STRUCTURED_STATUS_CANCELLED"]["category"], "completion")
        self.assertEqual(ev_by_type["FACT_REVOKED"]["category"], "reconciliation")

        # Verify CLI --check output includes Phase 3.5 aggregate summaries without leaking secrets or DB writes.
        proc = subprocess.run(
            [sys.executable, str(ROOT / "server.py"), "--check", "--home", str(home)],
            capture_output=True,
            text=True,
            check=True,
            env={**os.environ, "PYTHONIOENCODING": "utf-8"},
        )
        summary = json.loads(proc.stdout.splitlines()[0])
        self.assertIn("feedback_summary", summary)
        self.assertEqual(summary["feedback_summary"]["status"], "unavailable")
        self.assertIn("temporal_summary", summary)
        self.assertEqual(summary["bridge"]["outcome_checkin_followups"], 1)
        self.assertEqual(_sha256_file(mem_db), mem_before)
        self.assertEqual(_sha256_file(br_db), br_before)


if __name__ == "__main__":
    unittest.main()
