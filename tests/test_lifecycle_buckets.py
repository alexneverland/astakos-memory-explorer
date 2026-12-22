"""Tests for Explorer operational buckets, upcoming_actions hygiene, and expiry event telemetry."""

from __future__ import annotations

import json
from pathlib import Path
import shutil
import sqlite3
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import bridge_reader  # noqa: E402
import server  # noqa: E402
from tests.test_explorer import (  # noqa: E402
    SOURCE_AUTHZ,
    _create_bridge_v6_db,
    _create_schema_v3_db,
    _write_bridge_config,
)


class TestOperationalBuckets(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.home = Path(self._tmp.name)
        (self.home / "plugins" / "astakos-memory").mkdir(parents=True)
        shutil.copy2(SOURCE_AUTHZ, self.home / "plugins" / "astakos-memory" / "authz.py")
        (self.home / "astakos_memory").mkdir(parents=True)
        _write_bridge_config(self.home)
        policy, ctx = server.load_scope(self.home)
        self.policy = policy
        self.ctx = ctx
        self.profile_id = ctx.profile_id
        self.mem_db = self.home / "astakos_memory" / "astakos_memory.db"
        self.bridge_db = self.home / "plugin-data" / "astakos-followup-bridge" / "bridge.db"
        _create_schema_v3_db(self.mem_db, self.profile_id)
        _create_bridge_v6_db(self.bridge_db, self.profile_id, empty=True)

    def _seed_fact(self, fid: str, *, owner: str = "owner-1", content: str = "Authorized tournament fact") -> None:
        conn = sqlite3.connect(str(self.mem_db))
        try:
            conn.execute(
                """INSERT INTO facts (
                       id, profile_id, owner_user_id, visibility, scope, session_id,
                       applicable_channel, origin_channel, memory_type, slot_key, entity, attribute,
                       content, status, revision, observed_at, valid_from, created_at, updated_at
                   ) VALUES (?, ?, ?, 'user_private', 'global', '', NULL, 'telegram', 'fact', ?, 'Ent', 'attr', ?, 'active', 1, '2026-12-15T10:00:00+00:00', '2026-12-15T10:00:00+00:00', '2026-12-15T10:00:00+00:00', '2026-12-15T10:00:00+00:00')""",
                (fid, self.profile_id, owner, f"slot.{fid}", content),
            )
            conn.commit()
        finally:
            conn.close()

    def _seed_fu(
        self,
        fu_id: str,
        fact_id: str,
        *,
        status: str = "active",
        sends_count: int = 0,
        max_sends: int = 1,
        next_eval: str = "2026-12-23T10:00:00+00:00",
        condition: dict | None = None,
        close_reason: str = "",
        event_type: str | None = None,
        event_detail: dict | None = None,
    ) -> None:
        conn = sqlite3.connect(str(self.bridge_db))
        try:
            conn.execute(
                """INSERT INTO followups (
                       id, dedup_key, profile_id, owner_user_id, visibility, origin_channel,
                       applicable_channel, delivery_channel, root_fact_id, bound_fact_id, bound_revision,
                       bound_slot_key, bound_content_sha256, title, trigger_kind, condition_json,
                       timezone, next_eval_at_utc, status, close_reason, sends_count, max_sends,
                       created_at_utc, updated_at_utc
                   ) VALUES (?, ?, ?, 'owner-1', 'user_private', 'telegram', NULL, 'telegram', ?, ?, 1, ?, 'sha', ?, 'scheduled_recheck', ?, 'Europe/Athens', ?, ?, ?, ?, ?, '2026-12-15T10:00:00+00:00', '2026-12-18T10:00:00+00:00')""",
                (
                    fu_id, f"dk-{fu_id}", self.profile_id, fact_id, fact_id,
                    f"slot.{fact_id}", f"Title {fu_id}", json.dumps(condition or {}),
                    next_eval, status, close_reason, sends_count, max_sends,
                ),
            )
            if event_type:
                conn.execute(
                    """INSERT INTO followup_events (
                           followup_id, ts_utc, event_type, actor, source_channel, old_status, new_status, detail_json
                       ) VALUES (?, '2026-12-19T08:00:00+00:00', ?, 'reconciler', 'telegram', 'active', ?, ?)""",
                    (fu_id, event_type, status, json.dumps(event_detail or {})),
                )
            conn.commit()
        finally:
            conn.close()

    def test_operational_buckets_and_upcoming_actions_filtering(self) -> None:
        for fid in ("f1", "f2", "f3", "f4", "f5", "f6", "f7", "f8"):
            self._seed_fact(fid)

        self._seed_fu("fu_actionable", "f1", status="active", sends_count=0, max_sends=2)
        self._seed_fu("fu_exhausted", "f2", status="active", sends_count=1, max_sends=1)
        self._seed_fu("fu_uncertain", "f3", status="uncertain_sent", sends_count=1, max_sends=2)
        self._seed_fu("fu_blocked", "f4", status="blocked", sends_count=0, max_sends=1)
        self._seed_fu(
            "fu_policy_past", "f5", status="active", sends_count=0, max_sends=1,
            condition={"category": "appointment", "event_policy_expiry": "2026-12-19T07:30:00+00:00"},
        )
        self._seed_fu(
            "fu_expired", "f6", status="expired", sends_count=1, max_sends=1,
            close_reason="event_policy_boundary_passed",
            event_type="EVENT_POLICY_EXPIRED",
            event_detail={"reason": "event_policy_boundary_passed", "event_policy_expiry": "2026-12-19T07:30:00+00:00"},
        )
        self._seed_fu("fu_completed", "f7", status="completed", sends_count=1, max_sends=1, close_reason="confirmed_completion")
        self._seed_fu("fu_cancelled", "f8", status="cancelled", sends_count=0, max_sends=1, close_reason="owner_cancelled")

        snap = bridge_reader.bridge_snapshot(
            self.home, {"status": "ok", "facts": []}, self.policy, self.ctx,
            now="2026-12-22T10:00:00+00:00", verified_channels=("desktop", "telegram"),
        )
        self.assertEqual(snap["status"], "ok")
        self.assertEqual(snap["operational_buckets"], {
            "actionable_scheduled": 1,
            "awaiting_outcome_exhausted": 1,
            "uncertain_review": 1,
            "held_or_blocked": 1,
            "expired_or_archived": 2,
            "completed": 1,
            "cancelled": 1,
        })
        # upcoming_actions MUST include ONLY actionable_scheduled
        upcoming_ids = [item["followup_id"] for item in snap["upcoming_actions"]]
        self.assertEqual(upcoming_ids, ["fu_actionable"])
        self.assertEqual(snap["delivery_counters"]["actionable_scheduled"], 1)

        # EVENT_POLICY_EXPIRED categorized as reconciliation with safe detail scalar
        ev = [e for e in snap["events"] if e["event_type"] == "EVENT_POLICY_EXPIRED"][0]
        self.assertEqual(ev["category"], "reconciliation")
        self.assertEqual(ev["detail"]["event_policy_expiry"], "2026-12-19T09:30:00+02:00")

        # safe_check_summary exposes operational_buckets cleanly without titles/content
        summary = bridge_reader.safe_check_summary(snap)
        self.assertEqual(summary["operational_buckets"]["awaiting_outcome_exhausted"], 1)
        self.assertNotIn("Title fu_actionable", json.dumps(summary))

    def test_stale_inactivity_event_categorized(self) -> None:
        self._seed_fact("f_stale")
        self._seed_fu(
            "fu_stale", "f_stale", status="expired", sends_count=0, max_sends=1,
            close_reason="stale_temporary_inactive",
            event_type="STALE_INACTIVITY_EXPIRED",
            event_detail={"cleanup_tier": "temporary", "inactivity_days": 7},
        )
        snap = bridge_reader.bridge_snapshot(
            self.home, {"status": "ok", "facts": []}, self.policy, self.ctx,
            now="2026-12-22T10:00:00+00:00", verified_channels=("desktop", "telegram"),
        )
        ev = [e for e in snap["events"] if e["event_type"] == "STALE_INACTIVITY_EXPIRED"][0]
        self.assertEqual(ev["category"], "reconciliation")
        self.assertEqual(ev["detail"]["cleanup_tier"], "temporary")
        self.assertEqual(ev["detail"]["inactivity_days"], 7)

    def test_finding6_operational_buckets_match_send_gate_boundaries(self) -> None:
        """Align Explorer buckets with SendGate: deadline, validity, future valid_from, malformed expiry, uncertain attempt."""
        for fid in ("g_dl_past", "g_dl_send", "g_vu_past", "g_vf_fut", "g_pol_bad", "g_unc_att"):
            self._seed_fact(fid)

        conn = sqlite3.connect(str(self.bridge_db))
        try:
            def ins(fu_id, fid, *, trigger="scheduled_recheck", cond=None, deadline=None, vf=None, vu=None):
                conn.execute(
                    """INSERT INTO followups (
                           id, dedup_key, profile_id, owner_user_id, visibility, origin_channel,
                           applicable_channel, delivery_channel, root_fact_id, bound_fact_id, bound_revision,
                           bound_slot_key, bound_content_sha256, bound_valid_from_utc, bound_valid_until_utc,
                           title, trigger_kind, condition_json, timezone, next_eval_at_utc, deadline_utc,
                           status, close_reason, sends_count, max_sends, created_at_utc, updated_at_utc
                       ) VALUES (?, ?, ?, 'owner-1', 'user_private', 'telegram', NULL, 'telegram', ?, ?, 1, ?, 'sha', ?, ?, ?, ?, ?, 'Europe/Athens', '2026-12-22T12:00:00+00:00', ?, 'active', '', 0, 1, '2026-12-15T10:00:00+00:00', '2026-12-18T10:00:00+00:00')""",
                    (
                        fu_id, f"dk-{fu_id}", self.profile_id, fid, fid, f"slot.{fid}",
                        vf, vu, f"Title {fu_id}", trigger, json.dumps(cond or {}), deadline,
                    ),
                )

            ins("fu_dl_past", "g_dl_past", deadline="2026-12-20T10:00:00+00:00")
            ins(
                "fu_dl_send", "g_dl_send", trigger="deadline_no_reply",
                cond={"send_on_deadline_passed": True}, deadline="2026-12-20T10:00:00+00:00",
            )
            ins("fu_vu_past", "g_vu_past", vu="2026-12-21T10:00:00+00:00")
            ins("fu_vf_fut", "g_vf_fut", vf="2026-12-30T10:00:00+00:00")
            ins("fu_pol_bad", "g_pol_bad", cond={"event_policy_expiry": "not-a-timestamp"})
            ins("fu_unc_att", "g_unc_att")
            conn.execute(
                """INSERT INTO delivery_attempts (
                       attempt_id, followup_id, idempotency_key, bound_fact_id, bound_revision,
                       target_channel, status, created_at_utc, finished_at_utc
                   ) VALUES ('att-unc-1', 'fu_unc_att', 'idem-unc-1', 'g_unc_att', 1, 'telegram', 'uncertain', '2026-12-22T09:00:00+00:00', '2026-12-22T09:01:00+00:00')"""
            )
            conn.commit()
        finally:
            conn.close()

        snap = bridge_reader.bridge_snapshot(
            self.home, {"status": "ok", "facts": []}, self.policy, self.ctx,
            now="2026-12-22T10:00:00+00:00", verified_channels=("desktop", "telegram"),
        )
        by_id = {f["id"]: f for f in snap["followups"]}
        self.assertEqual(by_id["fu_dl_past"]["operational_bucket"], "expired_or_archived")
        self.assertEqual(by_id["fu_vu_past"]["operational_bucket"], "expired_or_archived")
        self.assertEqual(by_id["fu_pol_bad"]["operational_bucket"], "expired_or_archived")
        self.assertEqual(by_id["fu_vf_fut"]["operational_bucket"], "held_or_blocked")
        self.assertEqual(by_id["fu_unc_att"]["operational_bucket"], "uncertain_review")
        # Positive control: deadline_no_reply with send_on_deadline_passed stays actionable
        self.assertEqual(by_id["fu_dl_send"]["operational_bucket"], "actionable_scheduled")
        self.assertEqual([u["followup_id"] for u in snap["upcoming_actions"]], ["fu_dl_send"])

    def test_blocker4_offsetless_event_policy_expiry_fails_closed_matching_send_gate(self) -> None:
        """Offsetless future event_policy_expiry must fail closed as expired_or_archived matching SendGate."""
        for fid in ("e_naive", "e_aware_fut", "e_aware_z_past", "e_malformed"):
            self._seed_fact(fid)
        self._seed_fu(
            "fu_naive", "e_naive", status="active",
            condition={"category": "appointment", "event_policy_expiry": "2099-12-31T10:00:00"},
        )
        self._seed_fu(
            "fu_aware_fut", "e_aware_fut", status="active",
            condition={"category": "appointment", "event_policy_expiry": "2099-12-31T10:00:00+02:00"},
        )
        self._seed_fu(
            "fu_aware_z_past", "e_aware_z_past", status="active",
            condition={"category": "appointment", "event_policy_expiry": "2026-12-22T09:00:00Z"},
        )
        self._seed_fu(
            "fu_malformed", "e_malformed", status="active",
            condition={"category": "appointment", "event_policy_expiry": "2099-99-99"},
        )
        snap = bridge_reader.bridge_snapshot(
            self.home, {"status": "ok", "facts": []}, self.policy, self.ctx,
            now="2026-12-22T10:00:00+00:00", verified_channels=("desktop", "telegram"),
        )
        by_id = {f["id"]: f for f in snap["followups"]}
        self.assertEqual(by_id["fu_naive"]["operational_bucket"], "expired_or_archived")
        self.assertTrue(by_id["fu_naive"]["policy_expired"])
        self.assertIsNone(by_id["fu_naive"]["condition"]["event_policy_expiry"])
        self.assertEqual(by_id["fu_aware_z_past"]["operational_bucket"], "expired_or_archived")
        self.assertEqual(by_id["fu_malformed"]["operational_bucket"], "expired_or_archived")
        # Positive control: aware future stays actionable
        self.assertEqual(by_id["fu_aware_fut"]["operational_bucket"], "actionable_scheduled")
        self.assertEqual([u["followup_id"] for u in snap["upcoming_actions"]], ["fu_aware_fut"])
        self.assertEqual(snap["delivery_counters"]["actionable_scheduled"], 1)

    def test_cumulative_lifetime_ceiling_legacy_row_bucketed_as_exhausted(self) -> None:
        """Legacy row with max_sends=15, sends_count=10 (or cumulative 10 across generations) is awaiting_outcome_exhausted."""
        for fid in ("c_leg_10", "c_gen1", "c_gen2"):
            self._seed_fact(fid)
        self._seed_fu("fu_leg_10", "c_leg_10", status="active", sends_count=10, max_sends=15)
        self._seed_fu("fu_gen1", "c_gen1", status="expired", sends_count=9, max_sends=9)
        self._seed_fu(
            "fu_gen2", "c_gen2", status="active", sends_count=1, max_sends=3,
            condition={"predecessor_followup_id": "fu_gen1"},
        )
        snap = bridge_reader.bridge_snapshot(
            self.home, {"status": "ok", "facts": []}, self.policy, self.ctx,
            now="2026-12-22T10:00:00+00:00", verified_channels=("desktop", "telegram"),
        )
        by_id = {f["id"]: f for f in snap["followups"]}
        self.assertEqual(by_id["fu_leg_10"]["operational_bucket"], "awaiting_outcome_exhausted")
        self.assertTrue(by_id["fu_leg_10"]["budget_exhausted"])
        self.assertEqual(by_id["fu_gen2"]["operational_bucket"], "awaiting_outcome_exhausted")
        self.assertTrue(by_id["fu_gen2"]["budget_exhausted"])
        self.assertEqual(snap["upcoming_actions"], [])

    def test_explorer_unified_accounting_matches_bridge_parity(self) -> None:
        """Explorer matches Bridge: reserved uncertain counts, settled sent does not double-count, legacy same-key & incomplete lineage fail closed."""
        for fid in ("u_unc", "u_sent", "u_leg1", "u_leg2", "u_leg3", "u_miss", "u_bad_c"):
            self._seed_fact(fid)
        # 9 committed + 1 uncertain -> 10 exhausted
        self._seed_fu("fu_u_unc", "u_unc", status="active", sends_count=9, max_sends=10)
        # 9 committed + 1 settled 'sent' -> 9 actionable (no double-count)
        self._seed_fu("fu_u_sent", "u_sent", status="active", sends_count=9, max_sends=10)
        # Legacy same-key ancestor history (dk-old: 6 + 4 -> dk-new: 0 = 10 exhausted)
        self._seed_fu("fu_u_leg1", "u_leg1", status="expired", sends_count=6, max_sends=6)
        self._seed_fu("fu_u_leg2", "u_leg2", status="expired", sends_count=4, max_sends=4)
        self._seed_fu(
            "fu_u_leg3", "u_leg3", status="active", sends_count=0, max_sends=1,
            condition={"predecessor_followup_id": "fu_u_leg2"},
        )
        # Missing predecessor -> fails closed
        self._seed_fu(
            "fu_u_miss", "u_miss", status="active", sends_count=0, max_sends=1,
            condition={"predecessor_followup_id": "does_not_exist"},
        )
        # Corrupt condition_json -> fails closed
        self._seed_fu("fu_u_bad_c", "u_bad_c", status="active", sends_count=0, max_sends=1)

        conn = sqlite3.connect(str(self.bridge_db))
        try:
            conn.execute(
                """INSERT INTO delivery_attempts (
                       attempt_id, followup_id, idempotency_key, bound_fact_id, bound_revision,
                       target_channel, status, created_at_utc
                   ) VALUES ('att-u-unc', 'fu_u_unc', 'idem-u-unc', 'u_unc', 1, 'telegram', 'uncertain', '2026-12-22T09:00:00+00:00')"""
            )
            conn.execute(
                """INSERT INTO delivery_attempts (
                       attempt_id, followup_id, idempotency_key, bound_fact_id, bound_revision,
                       target_channel, status, message_id, created_at_utc, finished_at_utc
                   ) VALUES ('att-u-sent', 'fu_u_sent', 'idem-u-sent', 'u_sent', 1, 'telegram', 'sent', 'msg-9', '2026-12-22T09:00:00+00:00', '2026-12-22T09:01:00+00:00')"""
            )
            conn.execute("UPDATE followups SET dedup_key = 'dk-legacy-exp' WHERE id IN ('fu_u_leg1', 'fu_u_leg2')")
            conn.execute("UPDATE followups SET dedup_key = 'dk-new-exp' WHERE id = 'fu_u_leg3'")
            # Isolate the corrupt condition_json row on a separate delivery channel so clean telegram rows prove exact lineage_complete=True
            conn.execute("UPDATE followups SET delivery_channel = 'whatsapp', condition_json = '{corrupt' WHERE id = 'fu_u_bad_c'")
            conn.commit()
        finally:
            conn.close()

        snap = bridge_reader.bridge_snapshot(
            self.home, {"status": "ok", "facts": []}, self.policy, self.ctx,
            now="2026-12-22T10:00:00+00:00", verified_channels=("desktop", "telegram"),
        )
        by_id = {f["id"]: f for f in snap["followups"]}
        self.assertEqual(by_id["fu_u_unc"]["lifetime_sends_used"], 10)
        self.assertEqual(by_id["fu_u_unc"]["operational_bucket"], "uncertain_review")
        self.assertTrue(by_id["fu_u_unc"]["budget_exhausted"])

        self.assertEqual(by_id["fu_u_sent"]["lifetime_sends_used"], 9)
        self.assertEqual(by_id["fu_u_sent"]["operational_bucket"], "actionable_scheduled")
        self.assertFalse(by_id["fu_u_sent"]["budget_exhausted"])

        self.assertEqual(by_id["fu_u_leg3"]["lifetime_sends_used"], 10)
        self.assertTrue(by_id["fu_u_leg3"]["lifetime_lineage_complete"])
        self.assertEqual(by_id["fu_u_leg3"]["operational_bucket"], "awaiting_outcome_exhausted")

        self.assertFalse(by_id["fu_u_miss"]["lifetime_lineage_complete"])
        self.assertTrue(by_id["fu_u_miss"]["budget_exhausted"])
        self.assertEqual(by_id["fu_u_miss"]["operational_bucket"], "awaiting_outcome_exhausted")

        self.assertFalse(by_id["fu_u_bad_c"]["lifetime_lineage_complete"])
        self.assertTrue(by_id["fu_u_bad_c"]["budget_exhausted"])
        self.assertEqual(by_id["fu_u_bad_c"]["operational_bucket"], "awaiting_outcome_exhausted")
        self.assertEqual([u["followup_id"] for u in snap["upcoming_actions"]], ["fu_u_sent"])


if __name__ == "__main__":
    unittest.main()
