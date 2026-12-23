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

    def test_legacy_origin_main_receipt_accounting_parity_readonly(self) -> None:
        """Explorer matches Bridge accounting on raw legacy v0.1.0-rc.1 DBs before Bridge startup, without writing."""
        import hashlib
        import os
        import subprocess
        import sys
        import tarfile

        legacy_commit = "7874b5546acc9f2281f66cdd94f27c6ad4798eec"
        legacy_src_env = os.environ.get("ASTAKOS_LEGACY_BRIDGE_SRC")
        if legacy_src_env:
            legacy_src = Path(legacy_src_env)
            if not (legacy_src / "astakos_followup_bridge" / "bridge_store.py").is_file():
                raise FileNotFoundError(
                    f"ASTAKOS_LEGACY_BRIDGE_SRC missing astakos_followup_bridge/bridge_store.py: {legacy_src}"
                )
        else:
            bridge_repo_env = os.environ.get("ASTAKOS_BRIDGE_REPO")
            if bridge_repo_env:
                bridge_repo = Path(bridge_repo_env)
            else:
                candidates = (
                    ROOT.parent / "astakos-followup-bridge",
                    ROOT.parent / "astakos-bridge-lifecycle",
                )
                bridge_repo = next((p for p in candidates if (p / ".git").exists()), None)
                if bridge_repo is None:
                    raise FileNotFoundError(
                        "Set ASTAKOS_LEGACY_BRIDGE_SRC or ASTAKOS_BRIDGE_REPO to run legacy Bridge parity test"
                    )
            archive_dir = Path(self._tmp.name) / "origin_main_bridge"
            archive_dir.mkdir(parents=True, exist_ok=True)
            tar_path = Path(self._tmp.name) / "origin_main_bridge.tar"
            subprocess.run(
                ["git", "-C", str(bridge_repo), "archive", "--format=tar", "-o", str(tar_path), legacy_commit, "astakos_followup_bridge"],
                check=True,
            )
            with tarfile.open(tar_path, "r:") as tf:
                tf.extractall(archive_dir)
            legacy_src = archive_dir

        # Seed real schema-v3 facts into self.mem_db so origin/main BridgeStore verifies them cleanly.
        mconn = sqlite3.connect(str(self.mem_db))
        try:
            for tag in ("ev", "ev_s", "msg", "msg_s", "open", "multi", "multi_s"):
                mconn.execute(
                    """INSERT OR REPLACE INTO facts (
                           id, profile_id, owner_user_id, visibility, scope, session_id,
                           applicable_channel, origin_channel, memory_type, slot_key, entity, attribute,
                           content, status, revision, observed_at, valid_from, created_at, updated_at
                       ) VALUES (?, ?, 'owner-1', 'user_private', 'global', '', 'telegram', 'telegram', 'fact', ?, 'Ent', 'attr', ?, 'active', 1, '2026-12-10T09:00:00+00:00', '2026-12-10T09:00:00+00:00', '2026-12-10T09:00:00+00:00', '2026-12-10T09:00:00+00:00')""",
                    (f"f_{tag}", self.profile_id, f"ep.{tag}", f"Legacy {tag}"),
                )
            mconn.commit()
        finally:
            mconn.close()

        # Build the exact origin/main Bridge DB inside the Explorer home bridge path.
        legacy_db = self.home / "plugin-data" / "astakos-followup-bridge" / "bridge.db"
        meta_path = Path(self._tmp.name) / "origin_main_meta.json"
        script = r"""
import json, sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
sys.path.insert(0, sys.argv[1])
from astakos_followup_bridge.authz_bridge import AstakosReadOnlyClient, BridgeAccessContext
from astakos_followup_bridge.bridge_store import BridgeStore, utc_now

db_path = Path(sys.argv[2])
meta_path = Path(sys.argv[3])
prof_id = sys.argv[4]
mem_db_path = Path(sys.argv[5])
if db_path.exists():
    db_path.unlink()
astakos = AstakosReadOnlyClient(mem_db_path)
store = BridgeStore(db_path, astakos_client=astakos)
ctx = BridgeAccessContext(profile_id=prof_id, owner_user_id="owner-1", verified_channel="telegram", origin_channel="telegram")
t0 = datetime(2026, 12, 10, 9, 0, tzinfo=timezone.utc)

def _seed(tag, dk, sends_before, extra_unc=False, status="uncertain_sent"):
    fu = store.create_followup(
        ctx=ctx, fact_id=f"f_{tag}", title=f"Legacy {tag}",
        trigger_kind="scheduled_recheck", delivery_channel="telegram",
        timezone_name="Europe/Athens",
        next_eval_at=utc_now(t0 + timedelta(days=15)), max_sends=1,
        dedup_key=dk, initial_status="active", astakos_client=astakos, now=t0,
        condition={"recipient": "telegram:555000111"},
    )
    assert fu["status"] == "created", fu
    fid = fu["id"]
    if status == "uncertain_sent":
        with store._lock:
            store._conn.execute("UPDATE followups SET status='uncertain_sent', sends_count=? WHERE id=?", (sends_before, fid))
            store._conn.execute(
                "INSERT INTO delivery_attempts (attempt_id, followup_id, idempotency_key, bound_fact_id, bound_revision, target_channel, target_recipient, status, created_at_utc, worker_id, lease_generation) "
                "VALUES (?, ?, ?, ?, 1, 'telegram', 'telegram:555000111', 'uncertain', ?, 'w1', 1)",
                (f"att_{tag}_1", fid, f"idem_{tag}_1", f"f_{tag}", utc_now(t0 + timedelta(minutes=1))),
            )
            if extra_unc:
                store._conn.execute(
                    "INSERT INTO delivery_attempts (attempt_id, followup_id, idempotency_key, bound_fact_id, bound_revision, target_channel, target_recipient, status, created_at_utc, worker_id, lease_generation) "
                    "VALUES (?, ?, ?, ?, 1, 'telegram', 'telegram:555000111', 'uncertain', ?, 'w1', 2)",
                    (f"att_{tag}_2", fid, f"idem_{tag}_2", f"f_{tag}", utc_now(t0 + timedelta(minutes=2))),
                )
            store._conn.commit()
    return fid

fid_ev = _seed("ev", "dk-exp-ev", 8)
ev = store.record_late_delivery_evidence(
    attempt_id="att_ev_1", ctx=ctx, worker_id="w1", lease_generation=1,
    evidence_kind="late_confirmed_receipt",
    message_id="msg-exp-ev-9", target_recipient="telegram:555000111", observed_at=t0 + timedelta(minutes=5), now=t0 + timedelta(minutes=5),
)
assert ev["status"] == "recorded", ev
store.resolve_uncertain_delivery(fid_ev, ctx=ctx, resolution="confirm_sent", evidence_id=ev["evidence_id"], now=t0 + timedelta(minutes=6))
succ_ev = _seed("ev_s", "dk-exp-ev", 0, status="active")

fid_msg = _seed("msg", "dk-exp-msg", 8)
store.resolve_uncertain_delivery(fid_msg, ctx=ctx, resolution="confirm_sent", message_id="msg-exp-msg-9", now=t0 + timedelta(minutes=6))
succ_msg = _seed("msg_s", "dk-exp-msg", 0, status="active")

fid_open = _seed("open", "dk-exp-open", 8)
fid_multi = _seed("multi", "dk-exp-multi", 8, extra_unc=True)
store.resolve_uncertain_delivery(fid_multi, ctx=ctx, resolution="confirm_sent", message_id="msg-exp-multi-9", now=t0 + timedelta(minutes=6))
succ_multi = _seed("multi_s", "dk-exp-multi", 0, status="active")

store.close()
astakos.close()
meta_path.write_text(json.dumps({
    "fid_ev": fid_ev, "succ_ev": succ_ev,
    "fid_msg": fid_msg, "succ_msg": succ_msg,
    "fid_open": fid_open, "fid_multi": fid_multi, "succ_multi": succ_multi,
}), encoding="utf-8")
"""
        subprocess.run([sys.executable, "-c", script, str(legacy_src), str(legacy_db), str(meta_path), self.profile_id, str(self.mem_db)], check=True)
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
        sha_before = hashlib.sha256(legacy_db.read_bytes()).hexdigest()

        snap = bridge_reader.bridge_snapshot(
            self.home, {"status": "ok", "facts": []}, self.policy, self.ctx,
            now="2026-12-22T10:00:00+00:00", verified_channels=("desktop", "telegram"),
        )
        sha_after = hashlib.sha256(legacy_db.read_bytes()).hexdigest()
        self.assertEqual(sha_before, sha_after, "Explorer must remain strictly read-only on raw origin/main DB")

        by_id = {f["id"]: f for f in snap["followups"]}
        # (a) evidence_id settled legacy row -> committed=9, reserved=0, total=9, successor actionable!
        self.assertEqual((by_id[meta["succ_ev"]]["lifetime_committed_sends"], by_id[meta["succ_ev"]]["lifetime_reserved_attempts"], by_id[meta["succ_ev"]]["lifetime_sends_used"]), (9, 0, 9))
        self.assertFalse(by_id[meta["succ_ev"]]["budget_exhausted"])
        self.assertEqual(by_id[meta["succ_ev"]]["operational_bucket"], "actionable_scheduled")
        # (b) direct message_id settled legacy row -> committed=9, reserved=0, total=9, successor actionable!
        self.assertEqual((by_id[meta["succ_msg"]]["lifetime_committed_sends"], by_id[meta["succ_msg"]]["lifetime_reserved_attempts"], by_id[meta["succ_msg"]]["lifetime_sends_used"]), (9, 0, 9))
        self.assertFalse(by_id[meta["succ_msg"]]["budget_exhausted"])
        self.assertEqual(by_id[meta["succ_msg"]]["operational_bucket"], "actionable_scheduled")
        # (c) unresolved uncertain_sent remains reserved & in uncertain_review!
        self.assertEqual(by_id[meta["fid_open"]]["lifetime_reserved_attempts"], 1)
        self.assertEqual(by_id[meta["fid_open"]]["operational_bucket"], "uncertain_review")
        self.assertTrue(by_id[meta["fid_open"]]["has_uncertain_attempt"])
        # (d) ambiguous multi-uncertain without evidence_id stays reserved & exhausted!
        self.assertEqual(by_id[meta["succ_multi"]]["lifetime_reserved_attempts"], 2)
        self.assertTrue(by_id[meta["succ_multi"]]["budget_exhausted"])
        self.assertEqual(by_id[meta["succ_multi"]]["operational_bucket"], "awaiting_outcome_exhausted")

    def test_unresolved_uncertain_attempt_beyond_display_limit_is_detected(self) -> None:
        """Unresolved uncertain attempts older than ATTEMPT_LIMIT (1000) still classify as uncertain_review."""
        self._seed_fact("f_unc_old", content="Active follow-up with old uncertain attempt")
        self._seed_fact("f_unc_leg", content="Completed follow-up with old legacy settled attempt")
        self._seed_fact("f_unc_foreign", owner="foreign-owner", content="Foreign uncertain follow-up")
        conn = sqlite3.connect(str(self.bridge_db))
        try:
            def _ins_fu(fid: str, fact_id: str, owner: str, status: str, sends: int, msg_id: str | None) -> None:
                conn.execute(
                    """INSERT INTO followups (
                           id, profile_id, owner_user_id, root_fact_id, bound_fact_id, bound_revision,
                           visibility, applicable_channel, origin_channel, delivery_channel, trigger_kind,
                           title, timezone, next_eval_at_utc, status, max_sends, sends_count,
                           last_sent_msg_id, last_sent_at_utc, bound_content_sha256,
                           condition_json, dedup_key, created_at_utc, updated_at_utc
                       ) VALUES (?, ?, ?, ?, ?, 1, 'user_private', 'telegram', 'telegram', 'telegram', 'scheduled_recheck',
                                 ?, 'Europe/Athens', '2026-12-25T10:00:00+00:00', ?, 1, ?, ?, ?, 'abc', '{}', ?,
                                 '2026-12-01T09:00:00+00:00', '2026-12-01T09:00:00+00:00')""",
                    (fid, self.profile_id, owner, fact_id, fact_id, fid, status, sends, msg_id,
                     "2026-12-01T09:10:00+00:00" if msg_id else None, f"dk-{fid}"),
                )

            _ins_fu("fu_old_unc", "f_unc_old", "owner-1", "active", 0, None)
            _ins_fu("fu_old_leg", "f_unc_leg", "owner-1", "completed", 1, "msg-old-leg-1")
            _ins_fu("fu_foreign_unc", "f_unc_foreign", "foreign-owner", "active", 0, None)

            # Old unresolved uncertain attempt for active owner follow-up.
            conn.execute(
                "INSERT INTO delivery_attempts (attempt_id, followup_id, idempotency_key, bound_fact_id, bound_revision, target_channel, target_recipient, status, created_at_utc, worker_id, lease_generation) "
                "VALUES ('att_old_unc', 'fu_old_unc', 'idem_old_unc', 'f_unc_old', 1, 'telegram', 'telegram:1', 'uncertain', '2026-12-01T09:05:00+00:00', 'w1', 1)"
            )
            # Old legacy-settled uncertain attempt for completed owner follow-up.
            conn.execute(
                "INSERT INTO delivery_attempts (attempt_id, followup_id, idempotency_key, bound_fact_id, bound_revision, target_channel, target_recipient, status, created_at_utc, worker_id, lease_generation) "
                "VALUES ('att_old_leg', 'fu_old_leg', 'idem_old_leg', 'f_unc_leg', 1, 'telegram', 'telegram:1', 'uncertain', '2026-12-01T09:05:00+00:00', 'w1', 1)"
            )
            conn.execute(
                "INSERT INTO followup_events (followup_id, ts_utc, event_type, actor, source_channel, old_status, new_status, detail_json) "
                "VALUES ('fu_old_leg', '2026-12-01T09:10:00+00:00', 'UNCERTAIN_RESOLVED_SENT', 'owner', 'telegram', 'uncertain_sent', 'completed', ?)",
                (json.dumps({"message_id": "msg-old-leg-1"}),),
            )
            # Foreign uncertain attempt must stay excluded.
            conn.execute(
                "INSERT INTO delivery_attempts (attempt_id, followup_id, idempotency_key, bound_fact_id, bound_revision, target_channel, target_recipient, status, created_at_utc, worker_id, lease_generation) "
                "VALUES ('att_foreign_unc', 'fu_foreign_unc', 'idem_for_unc', 'f_unc_foreign', 1, 'telegram', 'telegram:2', 'uncertain', '2026-12-01T09:05:00+00:00', 'w1', 1)"
            )
            # Push both old uncertain attempts outside the 1,000-row display limit with 1,005 newer failed attempts.
            conn.executemany(
                "INSERT INTO delivery_attempts (attempt_id, followup_id, idempotency_key, bound_fact_id, bound_revision, target_channel, target_recipient, status, created_at_utc, worker_id, lease_generation) "
                "VALUES (?, 'fu_old_unc', ?, 'f_unc_old', 1, 'telegram', 'telegram:1', 'failed', ?, 'w1', ?)",
                [
                    (f"att_fail_{i:04d}", f"idem_fail_{i:04d}", f"2026-12-10T{(i // 60) % 24:02d}:{i % 60:02d}:00+00:00", i + 2)
                    for i in range(1005)
                ],
            )
            conn.commit()
        finally:
            conn.close()

        snap = bridge_reader.bridge_snapshot(
            self.home, {"status": "ok", "facts": []}, self.policy, self.ctx,
            now="2026-12-22T10:00:00+00:00", verified_channels=("desktop", "telegram"),
        )
        self.assertTrue(snap["attempts_truncated"])
        by_id = {f["id"]: f for f in snap["followups"]}
        self.assertNotIn("fu_foreign_unc", by_id)
        self.assertTrue(by_id["fu_old_unc"]["has_uncertain_attempt"])
        self.assertEqual(by_id["fu_old_unc"]["operational_bucket"], "uncertain_review")
        self.assertNotIn("fu_old_unc", [u["followup_id"] for u in snap["upcoming_actions"]])
        self.assertFalse(by_id["fu_old_leg"]["has_uncertain_attempt"])
        self.assertEqual(by_id["fu_old_leg"]["operational_bucket"], "completed")


if __name__ == "__main__":
    unittest.main()
