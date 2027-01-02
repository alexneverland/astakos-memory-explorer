import hashlib
from contextlib import closing
import http.client
import json
import os
from pathlib import Path
import shutil
import sqlite3
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import bridge_reader  # noqa: E402
import server  # noqa: E402

AUTHZ_CANDIDATES = (
    Path(os.environ.get("ASTAKOS_MEMORY_REPO", str(ROOT.parent / "astakos-memory"))) / "astakos_memory" / "authz.py",
    Path.home() / "AppData" / "Local" / "hermes" / "plugins" / "astakos-memory" / "authz.py",
)
SOURCE_AUTHZ = next((p for p in AUTHZ_CANDIDATES if p.is_file()), None)


def _create_schema_v3_db(db_path: Path, profile_id: str) -> None:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(db_path))
    try:
        conn.executescript(
            """
            CREATE TABLE schema_meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
            INSERT INTO schema_meta(key, value) VALUES ('schema_version', '3');

            CREATE TABLE facts (
                id TEXT PRIMARY KEY,
                profile_id TEXT NOT NULL,
                owner_user_id TEXT NOT NULL DEFAULT '',
                visibility TEXT NOT NULL DEFAULT 'global',
                scope TEXT NOT NULL DEFAULT 'global',
                session_id TEXT NOT NULL DEFAULT '',
                applicable_channel TEXT,
                origin_channel TEXT DEFAULT '',
                memory_type TEXT NOT NULL DEFAULT 'fact',
                slot_key TEXT NOT NULL DEFAULT '',
                entity TEXT NOT NULL DEFAULT '',
                entity_id TEXT NOT NULL DEFAULT '',
                attribute TEXT NOT NULL DEFAULT '',
                domain TEXT NOT NULL DEFAULT '',
                structured_value_json TEXT NOT NULL DEFAULT '{}',
                content TEXT NOT NULL,
                content_folded TEXT NOT NULL DEFAULT '',
                provenance_source TEXT NOT NULL DEFAULT 'curator',
                provenance_ref TEXT NOT NULL DEFAULT '',
                verification_state TEXT NOT NULL DEFAULT 'user_confirmed',
                confidence REAL NOT NULL DEFAULT 0.9,
                importance REAL NOT NULL DEFAULT 0.7,
                status TEXT NOT NULL DEFAULT 'active',
                superseded_by TEXT,
                superseded_by_ids_json TEXT NOT NULL DEFAULT '[]',
                merged_from_json TEXT NOT NULL DEFAULT '[]',
                revision INTEGER NOT NULL DEFAULT 1,
                observed_at TEXT NOT NULL,
                valid_from TEXT NOT NULL,
                valid_until TEXT,
                relation_type TEXT NOT NULL DEFAULT '',
                state_markers_json TEXT NOT NULL DEFAULT '[]',
                embedding BLOB,
                embed_model TEXT NOT NULL DEFAULT '',
                recall_count INTEGER NOT NULL DEFAULT 0,
                last_recalled_at TEXT,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );

            CREATE TABLE entity_relationships (
                id TEXT PRIMARY KEY,
                profile_id TEXT NOT NULL,
                subject_entity_id TEXT NOT NULL,
                subject_name TEXT NOT NULL,
                predicate TEXT NOT NULL,
                object_entity_id TEXT NOT NULL,
                object_name TEXT NOT NULL,
                source_fact_id TEXT NOT NULL,
                confidence REAL NOT NULL DEFAULT 0.9,
                polarity TEXT NOT NULL DEFAULT 'positive',
                status TEXT NOT NULL DEFAULT 'active',
                valid_from TEXT NOT NULL,
                valid_until TEXT,
                visibility TEXT NOT NULL DEFAULT 'user_private',
                session_id TEXT NOT NULL DEFAULT '',
                owner_user_id TEXT NOT NULL DEFAULT '',
                applicable_channel TEXT,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );

            CREATE TABLE curator_log (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                ts TEXT NOT NULL,
                profile_id TEXT NOT NULL,
                session_id TEXT NOT NULL DEFAULT '',
                action TEXT NOT NULL,
                target_id TEXT,
                slot_key TEXT,
                reason TEXT,
                source TEXT NOT NULL DEFAULT 'curator'
            );

            CREATE TABLE curator_metrics (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                ts TEXT NOT NULL,
                profile_id TEXT NOT NULL DEFAULT '',
                outcome TEXT NOT NULL,
                provider TEXT NOT NULL DEFAULT '',
                model TEXT NOT NULL DEFAULT '',
                latency_ms REAL NOT NULL DEFAULT 0,
                ops_applied INTEGER NOT NULL DEFAULT 0
            );
            """
        )
        now = "2026-12-18T12:00:00+00:00"
        past = "2026-12-10T12:00:00+00:00"
        future = "2026-12-25T12:00:00+00:00"
        facts = [
            # Authorized current active facts
            ("f-active-1", profile_id, "owner-1", "user_private", "", None, "desktop", "fact", "vortex.host",
             "Vortex", "ent-vortex", "host", "infra", "Vortex is hosted on Atlas.", 2, now, None, "f-sup-1"),
            ("f-active-2", profile_id, "owner-1", "user_private", "", None, "telegram", "relationship", "",
             "Juniper", "ent-juniper", "", "infra", "Juniper does not run on Elm.", 1, now, None, None),
            ("f-active-iso", profile_id, "owner-1", "user_private", "", None, "desktop", "preference", "kestrel.tz",
             "Kestrel", "ent-kestrel", "tz", "ops", "Kestrel runs backups at 06:00.", 1, now, None, None),
            # Authorized expired, future, superseded, archived, and forgotten
            ("f-expired", profile_id, "owner-1", "user_private", "", None, "desktop", "temporary_state", "",
             "Beacon", "ent-beacon", "", "ops", "Beacon expired maintenance note.", 1, past, "2026-12-11T12:00:00+00:00", None),
            ("f-future", profile_id, "owner-1", "user_private", "", None, "desktop", "event", "",
             "Solstice", "ent-solstice", "", "ops", "Solstice scheduled migration window.", 1, future, None, None),
            ("f-sup-1", profile_id, "owner-1", "user_private", "", None, "desktop", "fact", "",
             "Vortex", "ent-vortex", "host", "infra", "Vortex used to run on Orion.", 1, past, now, "f-active-1"),
            ("f-sup-hidden", profile_id, "owner-1", "user_private", "", None, "desktop", "fact", "",
             "Vortex", "ent-vortex", "", "infra", "Old record pointing to telegram-scoped successor.", 1, past, now, "f-tg-secret"),
            ("f-arch", profile_id, "owner-1", "user_private", "", None, "desktop", "fact", "",
             "Harbor", "ent-harbor", "", "notes", "Archived Harbor note.", 1, past, None, None),
            ("f-forgotten", profile_id, "owner-1", "user_private", "", None, "desktop", "fact", "",
             "SecretForget", "ent-sec", "", "notes", "FORGOTTEN_SENTINEL_NEVER_SHOW", 1, past, now, None),
            # Out-of-scope facts (foreign owner, session-scoped, channel-restricted)
            ("f-foreign", profile_id, "owner-2", "user_private", "", None, "desktop", "fact", "",
             "Foreign", "ent-for", "", "ops", "FOREIGN_OWNER_SENTINEL", 1, now, None, None),
            ("f-session", profile_id, "owner-1", "session", "sess-xyz", None, "desktop", "fact", "",
             "SessOnly", "ent-sess", "", "ops", "SESSION_ONLY_SENTINEL", 1, now, None, None),
            ("f-tg-secret", profile_id, "owner-1", "user_private", "", "telegram", "telegram", "fact", "",
             "TgOnly", "ent-tg", "", "ops", "TELEGRAM_CHANNEL_SENTINEL", 1, now, None, None),
        ]
        for fid, prof, owner, vis, sid, app_ch, orig_ch, mtype, slot, ent, eid, attr, dom, content, rev, vf, vu, sup in facts:
            st = "active"
            if fid in {"f-sup-1", "f-sup-hidden"}:
                st = "superseded"
            elif fid == "f-arch":
                st = "archived"
            elif fid == "f-forgotten":
                st = "forgotten"
            conn.execute(
                "INSERT INTO facts (id,profile_id,owner_user_id,visibility,scope,session_id,"
                "applicable_channel,origin_channel,memory_type,slot_key,entity,entity_id,attribute,domain,"
                "content,status,superseded_by,revision,observed_at,valid_from,valid_until,created_at,updated_at) "
                "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (fid, prof, owner, vis, "global" if vis != "session" else "session", sid,
                 app_ch, orig_ch, mtype, slot, ent, eid, attr, dom,
                 content, st, sup if fid != "f-active-1" else None, rev, now, vf, vu, vf, now),
            )

        rels = [
            # Authorized active positive & negated edges
            ("r-pos", profile_id, "ent-vortex", "Vortex", "hosted_on", "ent-atlas", "Atlas",
             "f-active-1", 0.95, "positive", "active", now, None, "user_private", "", "owner-1", None),
            ("r-neg", profile_id, "ent-juniper", "Juniper", "runs_on", "ent-elm", "Elm",
             "f-active-2", 0.91, "negated", "active", now, None, "user_private", "", "owner-1", None),
            # Edge whose source fact is expired -> excluded from active graph, counted in relationship_statuses
            ("r-exp", profile_id, "ent-beacon", "Beacon", "uses", "ent-atlas", "Atlas",
             "f-expired", 0.85, "positive", "active", past, "2026-12-11T12:00:00+00:00", "user_private", "", "owner-1", None),
            # Forgotten edge -> aggregate count only
            ("r-forg", profile_id, "ent-sec", "SecretForget", "uses", "ent-atlas", "Atlas",
             "f-forgotten", 0.8, "positive", "forgotten", past, now, "user_private", "", "owner-1", None),
            # Out-of-scope channel-restricted edge -> completely excluded
            ("r-tg", profile_id, "ent-tg", "TgOnly", "uses", "ent-atlas", "Atlas",
             "f-tg-secret", 0.9, "positive", "active", now, None, "user_private", "", "owner-1", "telegram"),
            # Foreign owner edge -> completely excluded
            ("r-foreign", profile_id, "ent-for", "Foreign", "uses", "ent-atlas", "Atlas",
             "f-foreign", 0.9, "positive", "active", now, None, "user_private", "", "owner-2", None),
        ]
        for row in rels:
            conn.execute(
                "INSERT INTO entity_relationships (id,profile_id,subject_entity_id,subject_name,predicate,"
                "object_entity_id,object_name,source_fact_id,confidence,polarity,status,valid_from,valid_until,"
                "visibility,session_id,owner_user_id,applicable_channel,created_at,updated_at) "
                "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (*row, now, now),
            )

        logs = [
            (now, profile_id, "RELATIONSHIP_ENRICHMENT", "f-active-1", "curator", "ok"),
            (now, profile_id, "ADD", "f-active-2", "curator", "ok"),
            (now, profile_id, "FORGET", "f-forgotten", "tool", "FORGOTTEN_LOG_SENTINEL"),
            (now, profile_id, "ADD", "f-tg-secret", "curator", "TELEGRAM_LOG_SENTINEL"),
            (now, "other-profile", "ADD", "f-active-1", "curator", "OTHER_PROFILE"),
        ]
        for ts, prof, act, tid, src, rsn in logs:
            conn.execute(
                "INSERT INTO curator_log (ts,profile_id,action,target_id,source,reason) VALUES (?,?,?,?,?,?)",
                (ts, prof, act, tid, src, rsn),
            )

        metrics = [
            (now, profile_id, "ok", 100.0, 2),
            (now, profile_id, "ok", 200.0, 1),
            (now, profile_id, "noop", 50.0, 0),
            (now, profile_id, "relationship:proposed", 0.0, 3),
            (now, profile_id, "relationship:validated", 0.0, 2),
            (now, profile_id, "relationship:persisted", 0.0, 1),
            (now, profile_id, "relationship:persisted", 0.0, 1),
            (now, profile_id, "relationship:rejected_evidence", 0.0, 1),
            (now, "other-profile", "relationship:persisted", 0.0, 99),
        ]
        for ts, prof, out, ms, ops in metrics:
            conn.execute(
                "INSERT INTO curator_metrics (ts,profile_id,outcome,latency_ms,ops_applied) VALUES (?,?,?,?,?)",
                (ts, prof, out, ms, ops),
            )
        conn.commit()
    finally:
        conn.close()


class ExplorerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if SOURCE_AUTHZ is None:
            raise RuntimeError("Could not locate astakos_memory/authz.py for synthetic fixture tests.")

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.home = Path(self.tmp.name)
        (self.home / "plugins" / "astakos-memory").mkdir(parents=True)
        shutil.copy2(SOURCE_AUTHZ, self.home / "plugins" / "astakos-memory" / "authz.py")
        (self.home / "astakos_memory").mkdir(parents=True)
        (self.home / "astakos_memory" / "owner-links.json").write_text(
            json.dumps({"desktop": {"local": "owner-1"}}), encoding="utf-8"
        )
        policy, ctx = server.load_scope(self.home)
        self.policy = policy
        self.ctx = ctx
        self.db_path = self.home / "astakos_memory" / "astakos_memory.db"
        _create_schema_v3_db(self.db_path, ctx.profile_id)

    def test_snapshot_enforces_scope_forgotten_exclusion_and_metrics_separation(self):
        snap = server.snapshot(self.db_path, self.policy, self.ctx, now="2026-12-18T15:00:00+00:00")
        self.assertEqual(snap["schema"], 3)
        self.assertEqual(snap["statuses"], {
            "active": 3, "expired": 1, "future": 1, "superseded": 2, "archived": 1, "forgotten": 1,
        })
        fact_ids = {f["id"] for f in snap["facts"]}
        self.assertEqual(fact_ids, {
            "f-active-1", "f-active-2", "f-active-iso",
            "f-expired", "f-future", "f-sup-1", "f-sup-hidden", "f-arch",
        })
        serialized = json.dumps(snap, ensure_ascii=False)
        for sentinel in ("FORGOTTEN_SENTINEL_NEVER_SHOW", "FOREIGN_OWNER_SENTINEL",
                         "SESSION_ONLY_SENTINEL", "TELEGRAM_CHANNEL_SENTINEL", "TELEGRAM_LOG_SENTINEL"):
            self.assertNotIn(sentinel, serialized)

        by_id = {f["id"]: f for f in snap["facts"]}
        self.assertEqual(by_id["f-sup-1"]["superseded_by"], "f-active-1")
        # Inaccessible successor must be scrubbed cleanly
        self.assertIsNone(by_id["f-sup-hidden"]["superseded_by"])

        # Relations: only current positive + negated authorized edges; expired/foreign/tg excluded
        self.assertEqual({(r["id"], r["polarity"]) for r in snap["relations"]}, {
            ("r-pos", "positive"), ("r-neg", "negated"),
        })
        self.assertEqual(snap["relationship_statuses"], {
            "active": 2, "expired": 1, "forgotten": 1,
        })

        # Events: only visible authorized targets in this profile
        self.assertEqual({e["target_id"] for e in snap["events"]}, {"f-active-1", "f-active-2"})

        # Metrics: ordinary outcomes exclude relationship:*, relationship_outcomes sums ops_applied cleanly
        self.assertEqual({m["outcome"]: (m["count"], m["ops"], m["avg_ms"]) for m in snap["metrics"]}, {
            "ok": (2, 3, 150.0),
            "noop": (1, 0, 50.0),
        })
        self.assertEqual(snap["relationship_outcomes"], {
            "persisted": 2,
            "proposed": 3,
            "rejected_evidence": 1,
            "validated": 2,
        })

    def test_snapshot_truncation_flags_when_limit_exceeded(self):
        with patch.object(server, "LIMIT", 1):
            snap = server.snapshot(self.db_path, self.policy, self.ctx, now="2026-12-18T15:00:00+00:00")
        self.assertTrue(snap["truncated"])
        self.assertTrue(snap["relationships_truncated"])
        self.assertEqual(len(snap["facts"]), 1)
        self.assertLessEqual(len(snap["relations"]), 1)

    def test_http_auth_host_origin_csp_and_static_assets(self):
        httpd, port, token = server.create_server(self.home, 0)
        thread = threading.Thread(target=httpd.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(thread.join, 2)
        self.addCleanup(httpd.server_close)
        self.addCleanup(httpd.shutdown)

        def get(path, headers=None):
            conn = http.client.HTTPConnection("127.0.0.1", port, timeout=3)
            try:
                conn.request("GET", path, headers=headers or {})
                resp = conn.getresponse()
                body = resp.read()
                return resp.status, dict(resp.getheaders()), body
            finally:
                conn.close()

        # Unauthorized without Bearer token
        st, hdrs, _ = get("/api/state")
        self.assertEqual(st, 401)
        self.assertEqual(hdrs.get("Cache-Control"), "no-store")
        self.assertIn("style-src 'self'", hdrs.get("Content-Security-Policy", ""))

        # Wrong token -> 401
        st, _, _ = get("/api/state", {"Authorization": "Bearer wrong-token"})
        self.assertEqual(st, 401)

        # Token in query string -> 404 (must never authenticate via query string)
        st, _, _ = get(f"/api/state?token={token}")
        self.assertEqual(st, 404)

        # Wrong Host -> 403
        st, _, _ = get("/", {"Host": f"evil.example:{port}"})
        self.assertEqual(st, 403)

        # Foreign Origin -> 403
        st, _, _ = get("/api/state", {
            "Host": f"127.0.0.1:{port}",
            "Origin": "http://evil.example",
            "Authorization": f"Bearer {token}",
        })
        self.assertEqual(st, 403)

        # Authorized API state
        st, hdrs, body = get("/api/state", {"Authorization": f"Bearer {token}"})
        self.assertEqual(st, 200)
        self.assertEqual(hdrs.get("Cache-Control"), "no-store")
        self.assertEqual(hdrs.get("X-Frame-Options"), "DENY")
        self.assertEqual(hdrs.get("X-Content-Type-Options"), "nosniff")
        self.assertEqual(hdrs.get("Referrer-Policy"), "no-referrer")
        data = json.loads(body.decode("utf-8"))
        self.assertEqual(data["schema"], 3)
        self.assertIn("relationship_outcomes", data)

        # Static assets
        for path, mime in (("/", "text/html"), ("/app.js", "text/javascript"), ("/style.css", "text/css")):
            st, hdrs, asset_body = get(path)
            self.assertEqual(st, 200, path)
            self.assertIn(mime, hdrs.get("Content-Type", ""))
            self.assertGreater(len(asset_body), 50)

    def test_validate_static_assets_fails_fast_when_missing(self):
        with tempfile.TemporaryDirectory() as empty_root:
            with self.assertRaises(FileNotFoundError):
                server.validate_static_assets(empty_root)


def _sha256(text: str) -> str:
    return hashlib.sha256((text or "").encode("utf-8")).hexdigest()


def _create_bridge_v6_db(db_path: Path, profile_id: str, *, empty: bool = False, schema_version: str = "6") -> None:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(db_path))
    try:
        conn.executescript(
            """
            CREATE TABLE cursor_meta (key TEXT PRIMARY KEY, value TEXT NOT NULL, updated_at TEXT NOT NULL);
            CREATE TABLE kv (k TEXT PRIMARY KEY, v TEXT NOT NULL);
            CREATE TABLE followups (
                id TEXT PRIMARY KEY, dedup_key TEXT NOT NULL, profile_id TEXT NOT NULL, owner_user_id TEXT NOT NULL,
                visibility TEXT NOT NULL, origin_channel TEXT NOT NULL DEFAULT '', applicable_channel TEXT,
                delivery_channel TEXT NOT NULL, root_fact_id TEXT NOT NULL, bound_fact_id TEXT NOT NULL,
                bound_revision INTEGER NOT NULL, bound_slot_key TEXT NOT NULL DEFAULT '',
                bound_content_sha256 TEXT NOT NULL, bound_valid_from_utc TEXT, bound_valid_until_utc TEXT,
                bound_entity TEXT NOT NULL DEFAULT '', bound_attribute TEXT NOT NULL DEFAULT '',
                title TEXT NOT NULL, trigger_kind TEXT NOT NULL, condition_json TEXT NOT NULL DEFAULT '{}',
                dependency_followup_id TEXT, dependency_fact_id TEXT, timezone TEXT NOT NULL,
                next_eval_at_utc TEXT NOT NULL, deadline_utc TEXT, status TEXT NOT NULL,
                close_reason TEXT NOT NULL DEFAULT '', closed_from_channel TEXT NOT NULL DEFAULT '',
                sends_count INTEGER NOT NULL DEFAULT 0, max_sends INTEGER NOT NULL DEFAULT 2,
                last_sent_at_utc TEXT, last_sent_msg_id TEXT, last_sent_fact_id TEXT,
                last_sent_revision INTEGER, last_sent_summary TEXT NOT NULL DEFAULT '',
                backoff_step INTEGER NOT NULL DEFAULT 0, lease_owner TEXT, lease_until_utc TEXT,
                lease_generation INTEGER NOT NULL DEFAULT 0, state_version INTEGER NOT NULL DEFAULT 1,
                created_at_utc TEXT NOT NULL, updated_at_utc TEXT NOT NULL
            );
            CREATE TABLE followup_fact_links (
                followup_id TEXT NOT NULL, fact_id TEXT NOT NULL, role TEXT NOT NULL,
                fact_revision INTEGER NOT NULL DEFAULT 1, linked_at_utc TEXT NOT NULL,
                PRIMARY KEY (followup_id, fact_id, role)
            );
            CREATE TABLE followup_events (
                id INTEGER PRIMARY KEY AUTOINCREMENT, followup_id TEXT NOT NULL, ts_utc TEXT NOT NULL,
                event_type TEXT NOT NULL, actor TEXT NOT NULL, source_channel TEXT NOT NULL DEFAULT '',
                curator_log_id INTEGER, old_status TEXT, new_status TEXT, detail_json TEXT NOT NULL DEFAULT '{}'
            );
            CREATE TABLE delivery_attempts (
                attempt_id TEXT PRIMARY KEY, followup_id TEXT NOT NULL, idempotency_key TEXT NOT NULL UNIQUE,
                bound_fact_id TEXT NOT NULL, bound_revision INTEGER NOT NULL, target_channel TEXT NOT NULL,
                target_recipient TEXT NOT NULL DEFAULT '', status TEXT NOT NULL, message_id TEXT,
                error_code TEXT, created_at_utc TEXT NOT NULL, finished_at_utc TEXT,
                worker_id TEXT NOT NULL DEFAULT '', lease_generation INTEGER NOT NULL DEFAULT 0
            );
            CREATE TABLE delivery_receipt_evidence (
                id INTEGER PRIMARY KEY AUTOINCREMENT, attempt_id TEXT NOT NULL, followup_id TEXT NOT NULL,
                worker_id TEXT NOT NULL, lease_generation INTEGER NOT NULL, target_channel TEXT NOT NULL,
                target_recipient TEXT NOT NULL DEFAULT '', evidence_kind TEXT NOT NULL,
                message_id TEXT, error_code TEXT, raw_outcome TEXT NOT NULL DEFAULT '',
                observed_at_utc TEXT NOT NULL, recorded_at_utc TEXT NOT NULL
            );
            CREATE TABLE owner_delivery_reservations (
                profile_id TEXT NOT NULL, owner_user_id TEXT NOT NULL, worker_id TEXT NOT NULL,
                reservation_token TEXT NOT NULL, reservation_gen INTEGER NOT NULL DEFAULT 1,
                delivery_channel TEXT NOT NULL DEFAULT '', followup_ids_json TEXT NOT NULL DEFAULT '[]',
                status TEXT NOT NULL, reserved_at_utc TEXT NOT NULL, lease_until_utc TEXT NOT NULL,
                updated_at_utc TEXT NOT NULL, PRIMARY KEY (profile_id, owner_user_id)
            );
            CREATE TABLE candidate_cases (
                id TEXT PRIMARY KEY, scope TEXT NOT NULL, case_key TEXT NOT NULL,
                source_fact_id TEXT NOT NULL, source_revision INTEGER NOT NULL,
                semantic TEXT NOT NULL DEFAULT '', category TEXT NOT NULL DEFAULT '',
                trigger_kind TEXT NOT NULL DEFAULT '', decision TEXT NOT NULL,
                reason TEXT NOT NULL, classifier TEXT NOT NULL, schedule_policy TEXT NOT NULL DEFAULT '',
                next_eval_at TEXT, deadline TEXT, policy_epoch INTEGER NOT NULL,
                state_version INTEGER NOT NULL DEFAULT 1, followup_id TEXT,
                created_at TEXT NOT NULL, updated_at TEXT NOT NULL, UNIQUE(scope, case_key)
            );
            """
        )
        now = "2026-12-18T12:00:00+00:00"
        conn.execute("INSERT INTO cursor_meta VALUES ('schema_version', ?, ?)", (schema_version, now))
        if empty:
            conn.commit()
            return

        past = "2026-12-10T12:00:00+00:00"
        future = "2026-12-19T12:00:00+00:00"
        conn.execute("INSERT INTO cursor_meta VALUES ('curator_cursor:deadbeef', '42', ?)", (now,))
        conn.execute("INSERT INTO cursor_meta VALUES ('astakos_mutation_seq:deadbeef', '99', ?)", (now,))

        fu_rows = [
            # 1. Authorized active bound to active f-active-1 (exact match, confirmed delivery)
            ("fu-ok", "k1", profile_id, "owner-1", "user_private", "desktop", None, "telegram",
             "f-sup-1", "f-active-1", 2, "vortex.host", _sha256("Vortex is hosted on Atlas."),
             now, None, "Vortex", "host", "Check Vortex host", "scheduled_recheck",
             json.dumps({"category": "commitment", "bridge_m4_review": True, "bridge_m5_grant": "GRANT_SECRET_SENTINEL", "recipient": "telegram:123456"}),
             None, None, "Europe/Athens", future, None, "active", "", "", 1, 2,
             now, "tg-1001", "f-active-1", 2, "Summary OK", 0, None, None, 2, 3, past, now),
            # 2. Authorized needs_rebind_review with revision drift + split_candidate + unauthorized merged_source
            ("fu-split", "k2", profile_id, "owner-1", "user_private", "desktop", None, "telegram",
             "f-active-2", "f-active-2", 1, "", _sha256("OUTDATED_CONTENT"),
             now, None, "Juniper", "dep", "Split check Juniper", "dependency_gate",
             json.dumps({"category": "dependency", "bridge_m4_review": True}),
             "fu-ok", "f-active-1", "Europe/Athens", future, None, "needs_rebind_review", "", "", 0, 2,
             None, None, None, None, "", 0, None, None, 1, 2, past, now),
            # 3. Authorized uncertain_sent with restore divergence pending + late timeout evidence
            ("fu-unc", "k3", profile_id, "owner-1", "user_private", "telegram", None, "telegram",
             "f-active-iso", "f-active-iso", 1, "kestrel.tz", _sha256("Kestrel runs backups at 06:00."),
             now, None, "Kestrel", "tz", "Backup uncertain check", "waiting_external",
             json.dumps({"category": "reply", "bridge_m4_review": True}),
             None, None, "Europe/Athens", past, None, "uncertain_sent", "", "", 1, 2,
             None, None, None, None, "", 1, None, None, 2, 4, past, now),
            # 4. Authorized followup bound to FORGOTTEN fact -> MUST FAIL CLOSED & REDACT
            ("fu-forg", "k4", profile_id, "owner-1", "user_private", "desktop", None, "telegram",
             "f-forgotten", "f-forgotten", 1, "secret.slot", _sha256("FORGOTTEN_SENTINEL_NEVER_SHOW"),
             past, now, "SecretEntity", "secret_attr", "FORGOTTEN_FU_TITLE_SENTINEL", "scheduled_recheck",
             "{}", None, None, "Europe/Athens", future, None, "active", "", "", 0, 2,
             None, None, None, None, "FORGOTTEN_FU_SUMMARY_SENTINEL", 0, None, None, 0, 1, past, now),
            # 5. Authorized followup bound to SUPERSEDED fact (authorized historical!)
            ("fu-sup", "k5", profile_id, "owner-1", "global", "desktop", None, "telegram",
             "f-sup-1", "f-sup-1", 1, "vortex.host", _sha256("Vortex used to run on Orion."),
             past, now, "Vortex", "host", "Old Orion check", "scheduled_recheck",
             "{}", None, None, "Europe/Athens", past, None, "completed", "confirmed_completion", "telegram", 0, 2,
             None, None, None, None, "", 0, None, None, 0, 2, past, now),
            # 6. Authorized followup bound to MISSING fact -> MUST REDACT
            ("fu-miss", "k6", profile_id, "owner-1", "user_private", "desktop", None, "telegram",
             "f-does-not-exist", "f-does-not-exist", 1, "ghost.slot", _sha256("x"),
             past, None, "GhostEnt", "ghost", "MISSING_FACT_TITLE_SENTINEL", "scheduled_recheck",
             "{}", None, None, "Europe/Athens", future, None, "active", "", "", 0, 2,
             None, None, None, None, "", 0, None, None, 0, 1, past, now),
            # 7. EXCLUDED: channel-restricted telegram followup
            ("fu-tg-only", "k7", profile_id, "owner-1", "user_private", "telegram", "telegram", "telegram",
             "f-tg-secret", "f-tg-secret", 1, "tg.slot", _sha256("x"),
             now, None, "TgOnly", "tg", "TG_RESTRICTED_FU_SENTINEL", "scheduled_recheck",
             "{}", None, None, "Europe/Athens", future, None, "active", "", "", 0, 2,
             None, None, None, None, "", 0, None, None, 0, 1, past, now),
            # 8. EXCLUDED: foreign owner
            ("fu-foreign", "k8", profile_id, "owner-2", "user_private", "desktop", None, "telegram",
             "f-foreign", "f-foreign", 1, "", _sha256("x"),
             now, None, "Foreign", "f", "FOREIGN_FU_SENTINEL", "scheduled_recheck",
             "{}", None, None, "Europe/Athens", future, None, "active", "", "", 0, 2,
             None, None, None, None, "", 0, None, None, 0, 1, past, now),
            # 9. EXCLUDED: wrong profile
            ("fu-other-prof", "k9", "other-profile", "owner-1", "user_private", "desktop", None, "telegram",
             "f-active-1", "f-active-1", 2, "", _sha256("x"),
             now, None, "Vortex", "h", "OTHER_PROF_FU_SENTINEL", "scheduled_recheck",
             "{}", None, None, "Europe/Athens", future, None, "active", "", "", 0, 2,
             None, None, None, None, "", 0, None, None, 0, 1, past, now),
            # 10. EXCLUDED: session visibility
            ("fu-session", "k10", profile_id, "owner-1", "session", "desktop", None, "telegram",
             "f-session", "f-session", 1, "", _sha256("x"),
             now, None, "Sess", "s", "SESSION_FU_SENTINEL", "scheduled_recheck",
             "{}", None, None, "Europe/Athens", future, None, "active", "", "", 0, 2,
             None, None, None, None, "", 0, None, None, 0, 1, past, now),
        ]
        conn.executemany(
            """INSERT INTO followups (
                id, dedup_key, profile_id, owner_user_id, visibility, origin_channel, applicable_channel,
                delivery_channel, root_fact_id, bound_fact_id, bound_revision, bound_slot_key,
                bound_content_sha256, bound_valid_from_utc, bound_valid_until_utc, bound_entity,
                bound_attribute, title, trigger_kind, condition_json, dependency_followup_id,
                dependency_fact_id, timezone, next_eval_at_utc, deadline_utc, status, close_reason,
                closed_from_channel, sends_count, max_sends, last_sent_at_utc, last_sent_msg_id,
                last_sent_fact_id, last_sent_revision, last_sent_summary, backoff_step, lease_owner,
                lease_until_utc, lease_generation, state_version, created_at_utc, updated_at_utc
            ) VALUES (""" + ",".join("?" for _ in range(42)) + ")",
            fu_rows,
        )

        # Fact links including authorized previous_version/split_candidate and unauthorized merged_source
        conn.executemany(
            "INSERT INTO followup_fact_links VALUES (?,?,?,?,?)",
            [
                ("fu-ok", "f-active-1", "primary", 2, now),
                ("fu-ok", "f-sup-1", "previous_version", 1, past),
                ("fu-split", "f-active-2", "primary", 1, past),
                ("fu-split", "f-active-iso", "split_candidate", 1, now),
                ("fu-split", "f-tg-secret", "merged_source", 1, now),
                ("fu-tg-only", "f-tg-secret", "primary", 1, now),
            ],
        )

        # Delivery attempts covering EVERY delivery state
        conn.executemany(
            "INSERT INTO delivery_attempts VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            [
                ("att-conf", "fu-ok", "ik1", "f-active-1", 2, "telegram", "RECIPIENT_PHONE_SENTINEL", "sent", "tg-1001", None, now, now, "w1", 2),
                ("att-nomsg", "fu-ok", "ik2", "f-active-1", 2, "telegram", "RECIPIENT_PHONE_SENTINEL", "sent", None, None, past, past, "w1", 1),
                ("att-claimed", "fu-split", "ik3", "f-active-2", 1, "telegram", "RECIPIENT_PHONE_SENTINEL", "claimed", None, None, now, None, "w2", 1),
                ("att-unc", "fu-unc", "ik4", "f-active-iso", 1, "telegram", "RECIPIENT_PHONE_SENTINEL", "uncertain", None, "timeout", now, now, "w3", 2),
                ("att-ref", "fu-sup", "ik5", "f-sup-1", 1, "telegram", "RECIPIENT_PHONE_SENTINEL", "refused", None, "quiet_hours", past, past, "w1", 1),
                ("att-fail", "fu-sup", "ik6", "f-sup-1", 1, "telegram", "RECIPIENT_PHONE_SENTINEL", "failed", None, "cli_usage_error", past, past, "w1", 1),
                ("att-tg", "fu-tg-only", "ik7", "f-tg-secret", 1, "telegram", "RECIPIENT_PHONE_SENTINEL", "sent", "tg-secret", None, now, now, "w9", 1),
            ],
        )

        # Late delivery receipt evidence
        conn.execute(
            "INSERT INTO delivery_receipt_evidence (attempt_id,followup_id,worker_id,lease_generation,"
            "target_channel,target_recipient,evidence_kind,message_id,error_code,raw_outcome,observed_at_utc,recorded_at_utc) "
            "VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
            ("att-unc", "fu-unc", "w3", 2, "telegram", "RECIPIENT_PHONE_SENTINEL",
             "late_timeout_report", None, "timeout", "transport timeout sk-proj-1234567890abcdefghijklmnop", now, now),
        )

        # Events including restore divergence pending, split review, and secret in event detail
        conn.executemany(
            "INSERT INTO followup_events (followup_id,ts_utc,event_type,actor,source_channel,old_status,new_status,detail_json) "
            "VALUES (?,?,?,?,?,?,?,?)",
            [
                ("fu-ok", past, "CREATED", "candidate_processor", "desktop", None, "active",
                 json.dumps({"trigger_kind": "scheduled_recheck", "bound_fact_id": "f-active-1", "bound_revision": 2})),
                ("fu-ok", now, "SENT", "worker", "telegram", "active", "active",
                 json.dumps({"attempt_id": "att-conf", "message_id": "tg-1001", "ignored_raw_secret": "SECRET_EXTRA_KEY"})),
                ("fu-split", now, "SPLIT_REBIND_REVIEW", "reconciler", "", "active", "needs_rebind_review",
                 json.dumps({"reason": "split_ambiguous", "new_fact_id": "f-tg-secret", "old_slot_key": "secret.slot"})),
                ("fu-unc", past, "ASTAKOS_RESTORE_DETECTED", "reconciler", "", "active", "uncertain_sent",
                 json.dumps({"reason": "mutation_seq_regressed"})),
                ("fu-forg", now, "CREATED", "candidate_processor", "desktop", None, "active",
                 json.dumps({"bound_fact_id": "f-forgotten", "old_slot_key": "FORGOTTEN_SLOT_EVENT_SENTINEL"})),
                ("fu-tg-only", now, "CREATED", "candidate_processor", "telegram", None, "active",
                 json.dumps({"reason": "TG_ONLY_EVENT_SENTINEL"})),
            ],
        )

        # Owner delivery reservation (contains reservation_token that MUST be omitted + hidden followup id)
        conn.execute(
            "INSERT INTO owner_delivery_reservations VALUES (?,?,?,?,?,?,?,?,?,?,?)",
            (profile_id, "owner-1", "w3", "RESERVATION_TOKEN_SENTINEL", 1, "telegram",
             json.dumps(["fu-unc", "fu-tg-only"]), "quarantined", past, future, now),
        )
        conn.commit()
    finally:
        conn.close()


def _write_bridge_config(home: Path, owner: str = "owner-1", recipient: str = "123456789", *,
                         live: bool = True, continuous: bool = True, include_unscoped: bool = False,
                         shared_owner_channels: bool = True) -> None:
    (home / "astakos_memory" / "owner-links.json").write_text(
        json.dumps({"desktop": {"local": owner}, "telegram": {recipient: owner}}), encoding="utf-8"
    )
    (home / "astakos_memory" / "config.json").write_text(
        json.dumps({"shared_owner_channels": shared_owner_channels}), encoding="utf-8"
    )
    cfg = {
        "plugins": {
            "enabled": ["astakos-followup-bridge"],
            "disabled": [],
            "entries": {
                "astakos-followup-bridge": {
                    "settings": {
                        "owner_id": owner,
                        "channel": "telegram",
                        "recipient": recipient,
                        "language": "el",
                        "shadow_mode": True,
                        "live_delivery_enabled": live,
                        "continuous_delivery_enabled": continuous,
                        "cron_enabled": True,
                        "automatic_detection": True,
                        "automatic_creation": True,
                        "automatic_enrollment": True,
                        "automatic_include_unscoped": include_unscoped,
                        "quiet_start_hour": 0,
                        "quiet_end_hour": 8,
                        "cooldown_minutes": 0,
                    }
                }
            },
        }
    }
    import yaml
    (home / "config.yaml").write_text(yaml.safe_dump(cfg), encoding="utf-8")


def _write_cron_metadata(home: Path) -> None:
    cron_dir = home / "cron"
    cron_dir.mkdir(parents=True, exist_ok=True)
    (cron_dir / "jobs.json").write_text(
        json.dumps({
            "jobs": [{
                "id": "job-br-1",
                "name": "Astakos Follow-up Bridge",
                "script": "bridge-tick.py",
                "schedule": {"kind": "cron", "expr": "*/5 * * * *", "display": "*/5 * * * *"},
                "state": "scheduled",
                "enabled": True,
                "timezone": "Europe/Athens",
                "last_run_at": "2026-12-18T12:00:10+00:00",
                "next_run_at": "2026-12-18T12:05:00+00:00",
                "last_status": "ok",
                "last_error": None,
                "prompt": "CRON_PROMPT_SENTINEL",
            }]
        }),
        encoding="utf-8",
    )
    edb = cron_dir / "executions.db"
    conn = sqlite3.connect(str(edb))
    try:
        conn.execute(
            "CREATE TABLE executions (id INTEGER PRIMARY KEY, job_id TEXT, status TEXT, claimed_at TEXT, "
            "started_at TEXT, finished_at TEXT, scheduled_instant TEXT, delivery_outcome TEXT, error TEXT)"
        )
        conn.execute(
            "INSERT INTO executions VALUES (1, 'job-br-1', 'completed', '2026-12-18T12:00:00+00:00', "
            "'2026-12-18T12:00:01+00:00', '2026-12-18T12:00:03+00:00', '2026-12-18T12:00:00+00:00', "
            "'suppressed', 'RAW_EXEC_TRACEBACK_SENTINEL')"
        )
        conn.commit()
    finally:
        conn.close()


class BridgeMonitorTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if SOURCE_AUTHZ is None:
            raise RuntimeError("Could not locate astakos_memory/authz.py for synthetic fixture tests.")

    def _install_bridge(self, version):
        root = Path(os.environ[f"ASTAKOS_BRIDGE_{version.upper()}_SRC"])
        dest = self.home / "plugins" / bridge_reader.BRIDGE_PLUGIN_ID
        shutil.copytree(root / "astakos_followup_bridge", dest / "astakos_followup_bridge", dirs_exist_ok=True,
                        ignore=shutil.ignore_patterns("__pycache__"))
        shutil.copy2(root / "plugin.yaml", dest / "plugin.yaml")
        caps_src = root / "astakos_capabilities.json"
        caps_dst = dest / "astakos_capabilities.json"
        if caps_src.is_file():
            shutil.copy2(caps_src, caps_dst)
        elif caps_dst.is_symlink() or caps_dst.exists():
            caps_dst.unlink()

    def _bridge_settings(self, **updates):
        import yaml
        path = self.home / "config.yaml"
        config = yaml.safe_load(path.read_text(encoding="utf-8"))
        settings = config["plugins"]["entries"][bridge_reader.BRIDGE_PLUGIN_ID]["settings"]
        settings.update(updates)
        path.write_text(yaml.safe_dump(config), encoding="utf-8")
        return settings

    def _companion(self, **updates):
        cls, reason = bridge_reader._bridge_companion(self.home)
        self.assertIsNone(reason)
        return cls.load(self.home, self._bridge_settings(**updates).get)

    def _write_permit(self, mode, **updates):
        companion = self._companion(**updates)
        value = f"{companion._live_policy()}:NONCE_SECRET_SENTINEL:{mode}"
        with closing(sqlite3.connect(self.bridge_db)) as conn, conn:
            conn.execute("INSERT OR REPLACE INTO kv VALUES (?, ?)", (companion._live_key(), value))

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.home = Path(self.tmp.name)
        (self.home / "plugins" / "astakos-memory").mkdir(parents=True)
        shutil.copy2(SOURCE_AUTHZ, self.home / "plugins" / "astakos-memory" / "authz.py")
        (self.home / "astakos_memory").mkdir(parents=True)
        _write_bridge_config(self.home, include_unscoped=False, shared_owner_channels=True)
        self._install_bridge("rc9")
        policy, ctx = server.load_scope(self.home)
        self.policy = policy
        self.ctx = ctx
        _create_schema_v3_db(self.home / "astakos_memory" / "astakos_memory.db", ctx.profile_id)
        self.bridge_db = self.home / "plugin-data" / "astakos-followup-bridge" / "bridge.db"
        _create_bridge_v6_db(self.bridge_db, ctx.profile_id)
        _write_cron_metadata(self.home)

        self._write_permit("continuous")

        # Populate matching m5_policy, m4_review, and candidate_cases
        cfg = bridge_reader.read_bridge_config(self.home, ctx.profile_id, ctx.user_id)
        conn = sqlite3.connect(str(self.bridge_db))
        try:
            conn.execute("INSERT INTO kv VALUES (?, ?)", (
                cfg["_policy_kv_key"],
                json.dumps({"epoch": 2, "level": 3, "signature": cfg["_auto_signature"], "cursor": 42, "sequence": 99, "last_page_size": 5, "processing_failures": 1}),
            ))
            conn.execute("INSERT INTO kv VALUES (?, ?)", (
                cfg["_review_kv_key"],
                json.dumps({"wakeups": 9, "review_claims": 3, "evaluations": 3, "measured_calls": 2, "total_tokens": 640, "generation": 3, "batch": None, "items": {"fu-ok": {"outcome": "send"}}}),
            ))
            conn.execute(
                "INSERT INTO candidate_cases VALUES ('c1', ?, 'ck1', 'f-active-1', 2, 'followup_v1', 'commitment', "
                "'scheduled_recheck', 'enrolled', 'policy_recheck', 'v2', 'p', '2026-12-19T12:00:00+00:00', NULL, 2, 1, 'fu-ok', '2026-12-18T12:00:00+00:00', '2026-12-18T12:00:00+00:00')",
                (cfg["_scope_id"],),
            )
            conn.execute(
                "INSERT INTO candidate_cases VALUES ('c2', ?, 'ck2', 'f-tg-secret', 1, 'other', 'reply', "
                "'', 'rejected', 'unsupported_structure', 'v2', '', NULL, NULL, 2, 1, NULL, '2026-12-18T12:00:00+00:00', '2026-12-18T12:00:00+00:00')",
                (cfg["_scope_id"],),
            )
            conn.commit()
        finally:
            conn.close()

    def test_last_sent_summary_requires_independent_source_authorization(self):
        for source in ("f-forgotten", "f-foreign", "f-session", "missing", None, "f-sup-1"):
            with closing(sqlite3.connect(str(self.bridge_db))) as conn:
                conn.execute("UPDATE followups SET last_sent_fact_id=?,last_sent_summary=? WHERE id='fu-ok'", (source, "HISTORICAL_DELIVERY_SENTINEL"))
                conn.commit()
            snap = server.home_snapshot(self.home, now="2026-12-18T15:00:00+00:00")
            row = next(f for f in snap["bridge"]["followups"] if f["id"] == "fu-ok")
            self.assertTrue(row["source_authorized"])
            if source == "f-sup-1":
                self.assertEqual(row["last_sent_summary"], "HISTORICAL_DELIVERY_SENTINEL")
            else:
                self.assertIsNone(row["last_sent_fact_id"])
                self.assertEqual(row["last_sent_summary"], "")
                self.assertNotIn("HISTORICAL_DELIVERY_SENTINEL", json.dumps(snap))

    def test_bridge_authz_redaction_lineage_delivery_and_secret_stripping(self):
        snap = server.home_snapshot(self.home, now="2026-12-18T15:00:00+00:00")
        br = snap["bridge"]
        self.assertEqual(br["status"], "ok")
        self.assertEqual(br["schema"], 6)
        self.assertTrue(br["independent_snapshot"])
        self.assertEqual(br["db_health"]["quick_check"], "ok")

        # Owner-wide verified channels (desktop + telegram) expose owner's telegram followup,
        # while foreign owner, wrong profile, and session followups remain strictly excluded.
        ids = {f["id"] for f in br["followups"]}
        self.assertEqual(ids, {"fu-ok", "fu-split", "fu-unc", "fu-forg", "fu-sup", "fu-miss", "fu-tg-only"})
        by_id = {f["id"]: f for f in br["followups"]}
        self.assertEqual(by_id["fu-tg-only"]["applicable_channel"], "telegram")
        self.assertTrue(by_id["fu-tg-only"]["source_authorized"])
        self.assertEqual(by_id["fu-tg-only"]["bound_fact_id"], "f-tg-secret")
        self.assertEqual(snap["verified_channels"], ["desktop", "telegram"])
        self.assertEqual(br["verified_channels"], ["desktop", "telegram"])

        # Redacted sources (forgotten and missing)
        for fid in ("fu-forg", "fu-miss"):
            f = by_id[fid]
            self.assertFalse(f["source_authorized"])
            self.assertTrue(f["title_redacted"])
            self.assertIsNone(f["title"])
            self.assertIsNone(f["bound_fact_id"])
            self.assertIsNone(f["root_fact_id"])
            self.assertEqual(f["bound_entity"], "")
            self.assertEqual(f["bound_slot_key"], "")
            self.assertEqual(f["last_sent_summary"], "")
            self.assertEqual(f["source_state"], "missing_or_unauthorized")

        # Authorized superseded fact remains navigable
        self.assertTrue(by_id["fu-sup"]["source_authorized"])
        self.assertEqual(by_id["fu-sup"]["source_state"], "superseded")
        self.assertEqual(by_id["fu-sup"]["source_superseded_by"], "f-active-1")

        # Revision drift + split/merge links (verified telegram merged_source is accessible)
        self.assertEqual(by_id["fu-split"]["source_state"], "revision_changed")
        link_roles = {lk["role"]: lk for lk in by_id["fu-split"]["fact_links"]}
        self.assertTrue(link_roles["split_candidate"]["accessible"])
        self.assertEqual(link_roles["split_candidate"]["fact_id"], "f-active-iso")
        self.assertTrue(link_roles["merged_source"]["accessible"])
        self.assertEqual(link_roles["merged_source"]["fact_id"], "f-tg-secret")

        # Restore divergence hold detected
        self.assertTrue(by_id["fu-unc"]["has_restore_hold"])
        self.assertFalse(by_id["fu-ok"]["has_restore_hold"])

        # Delivery state distinction (sent w/o msg_id MUST NOT be confirmed!)
        att_states = {a["attempt_id"]: a["delivery_state"] for a in br["attempts"]}
        self.assertEqual(att_states, {
            "att-conf": "confirmed",
            "att-nomsg": "attempted_unconfirmed",
            "att-claimed": "attempted_unconfirmed",
            "att-unc": "uncertain_unconfirmed",
            "att-ref": "refused",
            "att-fail": "failed",
            "att-tg": "confirmed",
        })
        self.assertEqual(br["delivery_counters"]["confirmed"], 2)
        self.assertEqual(br["delivery_counters"]["attempted_unconfirmed"], 2)
        self.assertEqual(br["delivery_counters"]["uncertain_unconfirmed"], 1)
        self.assertEqual(br["delivery_counters"]["refused"], 1)
        self.assertEqual(br["delivery_counters"]["failed"], 1)
        self.assertEqual(br["delivery_counters"]["late_timeout_report"], 1)

        # Reservation now sees both authorized followups (hidden count 0) and omits token
        self.assertEqual(br["reservation"]["status"], "quarantined")
        self.assertEqual(set(br["reservation"]["followup_ids"]), {"fu-unc", "fu-tg-only"})
        self.assertEqual(br["reservation"]["hidden_followup_count"], 0)

        # Operational mode, warnings, cron, and review telemetry
        self.assertEqual(br["operational_mode"]["mode"], "live")
        self.assertTrue(br["operational_mode"]["continuous"])
        self.assertIn("shared_owner_channels_requires_include_unscoped", br["operational_mode"]["warnings"])
        self.assertEqual(br["cron"]["last_status"], "ok")
        self.assertTrue(br["cron"]["last_execution"]["has_error"])
        self.assertEqual(br["candidate_diagnostics"]["detected"], 2)
        self.assertEqual(br["candidate_diagnostics"]["rejections"], {"unsupported_structure": 1})
        self.assertEqual(br["review_telemetry"]["total_tokens"], 640)

        # Secret/sentinel non-exposure sweep
        serialized = json.dumps(snap, ensure_ascii=False)
        for sentinel in (
            "FORGOTTEN_SENTINEL_NEVER_SHOW", "FORGOTTEN_FU_TITLE_SENTINEL", "FORGOTTEN_FU_SUMMARY_SENTINEL",
            "FORGOTTEN_SLOT_EVENT_SENTINEL", "MISSING_FACT_TITLE_SENTINEL",
            "FOREIGN_FU_SENTINEL", "OTHER_PROF_FU_SENTINEL", "SESSION_FU_SENTINEL",
            "RECIPIENT_PHONE_SENTINEL", "RESERVATION_TOKEN_SENTINEL", "GRANT_SECRET_SENTINEL",
            "NONCE_SECRET_SENTINEL", "CRON_PROMPT_SENTINEL", "RAW_EXEC_TRACEBACK_SENTINEL",
            "SECRET_EXTRA_KEY", "sk-proj-1234567890abcdefghijklmnop", "telegram:123456",
            "_scope_id", "_live_policy_hash", "_auto_signature", "_authoritative_auto_signature",
        ):
            self.assertNotIn(sentinel, serialized, f"Leaked sentinel: {sentinel}")

    def test_europe_athens_dst_transitions(self):
        # Winter (EET +02:00)
        self.assertEqual(bridge_reader.to_athens_iso("2026-12-18T12:00:00+00:00"), "2026-12-18T14:00:00+02:00")
        # Summer (EEST +03:00)
        self.assertEqual(bridge_reader.to_athens_iso("2026-07-18T12:00:00+00:00"), "2026-07-18T15:00:00+03:00")
        # 2026 spring-forward: last Sunday of March is 2026-03-29 01:00 UTC
        self.assertEqual(bridge_reader.to_athens_iso("2026-03-29T00:59:00+00:00"), "2026-03-29T02:59:00+02:00")
        self.assertEqual(bridge_reader.to_athens_iso("2026-03-29T01:00:00+00:00"), "2026-03-29T04:00:00+03:00")
        # 2026 fall-back: last Sunday of October is 2026-10-25 01:00 UTC
        self.assertEqual(bridge_reader.to_athens_iso("2026-10-25T00:59:00+00:00"), "2026-10-25T03:59:00+03:00")
        self.assertEqual(bridge_reader.to_athens_iso("2026-10-25T01:00:00+00:00"), "2026-10-25T03:00:00+02:00")

    def test_unavailable_bridge_keeps_memory_explorer_operational(self):
        # 1. Missing bridge.db
        self.bridge_db.unlink()
        snap = server.home_snapshot(self.home)
        self.assertEqual(snap["schema"], 3)
        self.assertEqual(snap["bridge"]["status"], "unavailable")
        self.assertEqual(snap["bridge"]["reason"], "bridge_db_missing")

        # 2. Unsupported schema v5
        _create_bridge_v6_db(self.bridge_db, self.ctx.profile_id, empty=True, schema_version="5")
        snap2 = server.home_snapshot(self.home)
        self.assertEqual(snap2["bridge"]["status"], "unavailable")
        self.assertEqual(snap2["bridge"]["reason"], "unsupported_schema")

        # 3. Corrupt file
        self.bridge_db.write_bytes(b"not a sqlite database")
        snap3 = server.home_snapshot(self.home)
        self.assertEqual(snap3["bridge"]["status"], "unavailable")
        self.assertEqual(snap3["bridge"]["reason"], "bridge_read_error")

    def test_empty_bridge_distinguishes_unavailable_telemetry_from_zero(self):
        self.bridge_db.unlink()
        (self.home / "config.yaml").unlink()
        (self.home / "cron" / "jobs.json").unlink()
        _create_bridge_v6_db(self.bridge_db, self.ctx.profile_id, empty=True)
        snap = server.home_snapshot(self.home)
        br = snap["bridge"]
        self.assertEqual(br["status"], "ok")
        self.assertEqual(br["followups"], [])
        self.assertEqual(br["delivery_counters"]["confirmed"], 0)
        self.assertFalse(br["operational_mode"]["available"])
        self.assertFalse(br["candidate_diagnostics"]["available"])
        self.assertFalse(br["review_telemetry"]["available"])
        self.assertFalse(br["cron"]["available"])

    def test_operational_modes_pilot_exhausted_and_shadow(self):
        self._write_permit("1")
        op1 = server.home_snapshot(self.home)["bridge"]["operational_mode"]
        self.assertEqual(op1["mode"], "live")
        self.assertFalse(op1["continuous"])
        self.assertEqual(op1["pilot_remaining_dms"], 1)

        self._write_permit("0")
        op2 = server.home_snapshot(self.home)["bridge"]["operational_mode"]
        self.assertEqual(op2["mode"], "shadow")
        self.assertTrue(op2["pilot_exhausted"])
        self.assertEqual(op2["pilot_remaining_dms"], 0)

    def test_authoritative_rc8_and_rc9_live_policy(self):
        versions = ["rc8", "rc9"]
        if os.getenv("ASTAKOS_BRIDGE_RC10_SRC"):
            versions.append("rc10")
        if os.getenv("ASTAKOS_BRIDGE_RC11_SRC"):
            versions.append("rc11")
        if os.getenv("ASTAKOS_BRIDGE_RC12_SRC"):
            versions.append("rc12")
        if os.getenv("ASTAKOS_BRIDGE_CAP_SRC"):
            versions.append("cap")
        for version in versions:
            self._install_bridge(version)
            post_opts = (False,) if version == "rc8" else (False, True)
            adapt_opts = (False, True) if version in ("rc11", "rc12", "cap") else (False,)
            for checkins in post_opts:
                for adaptive in adapt_opts:
                    with self.subTest(version=version, checkins=checkins, adaptive=adaptive):
                        settings_kw = {"date_format": "iso", "automatic_post_event_outcome_checkin": checkins}
                        if version in ("rc11", "rc12", "cap"):
                            settings_kw["automatic_adaptive_outcome_checkin"] = adaptive
                        self._write_permit("continuous", **settings_kw)
                        # Also write matching authoritative M5 automatic policy grant
                        comp = self._companion(**settings_kw)
                        auth_sig = bridge_reader._bridge_authoritative_auto_signature(type(comp), comp)
                        self.assertTrue(auth_sig)
                        cfg = bridge_reader.read_bridge_config(self.home, self.ctx.profile_id, self.ctx.user_id)
                        self.assertEqual(cfg["_auto_signature"], auth_sig)
                        with closing(sqlite3.connect(self.bridge_db)) as conn, conn:
                            conn.execute(
                                "INSERT OR REPLACE INTO kv VALUES (?, ?)",
                                (cfg["_policy_kv_key"], json.dumps({"epoch": 9, "level": 3, "signature": auth_sig})),
                            )
                        snap = server.home_snapshot(self.home)
                        mode = snap["bridge"]["operational_mode"]
                        cand = snap["bridge"]["candidate_diagnostics"]
                        self.assertEqual((mode["mode"], mode["consent_status"]), ("live", "valid"))
                        self.assertTrue(mode["continuous"])
                        self.assertIs(mode["automatic_post_event_outcome_checkin"], checkins)
                        self.assertIs(mode["automatic_adaptive_outcome_checkin"], adaptive)
                        self.assertEqual((mode["automatic_status"], mode["automatic_level"]), ("enabled", 3))
                        self.assertEqual((cand["automatic_status"], cand["automatic_level"]), ("enabled", 3))
                        self.assertNotIn("_authoritative_auto_signature", mode)

                        # Flipping an opt-in without renewing M5 grant must show automatic_status=disabled
                        if version in ("rc11", "rc12", "cap") and not adaptive:
                            self._bridge_settings(automatic_adaptive_outcome_checkin=True)
                            snap_stale = server.home_snapshot(self.home)
                            self.assertEqual(snap_stale["bridge"]["operational_mode"]["automatic_status"], "disabled")
                            self.assertEqual(snap_stale["bridge"]["operational_mode"]["automatic_level"], 0)
                            self.assertEqual(snap_stale["bridge"]["operational_mode"]["consent_status"], "invalid")
                            self._bridge_settings(automatic_adaptive_outcome_checkin=False)

    def test_live_policy_mismatch_is_invalid_and_off_is_actual_shadow(self):
        self._write_permit("continuous", automatic_post_event_outcome_checkin=False)
        self._bridge_settings(automatic_post_event_outcome_checkin=True)
        mode = server.home_snapshot(self.home)["bridge"]["operational_mode"]
        self.assertEqual((mode["mode"], mode["consent_status"]), ("shadow", "invalid"))
        key = self._companion()._live_key()
        with closing(sqlite3.connect(self.bridge_db)) as conn, conn:
            conn.execute("UPDATE kv SET v='off' WHERE k=?", (key,))
        mode = server.home_snapshot(self.home)["bridge"]["operational_mode"]
        self.assertEqual((mode["mode"], mode["consent_status"]), ("shadow", "off"))

    def test_missing_and_future_policy_contract_return_unknown(self):
        plugin_root = self.home / "plugins" / bridge_reader.BRIDGE_PLUGIN_ID
        manifest = plugin_root / "plugin.yaml"
        caps_file = plugin_root / "astakos_capabilities.json"
        if caps_file.is_symlink() or caps_file.exists():
            caps_file.unlink()
        manifest.write_text('name: astakos-followup-bridge\nversion: "0.1.0-rc.99"\n', encoding="utf-8")
        snap_unsupported = server.home_snapshot(self.home)
        mode = snap_unsupported["bridge"]["operational_mode"]
        self.assertEqual((mode["mode"], mode["available"], mode["reason"]),
                         ("unknown", False, "bridge_policy_unsupported"))
        self.assertEqual((mode["automatic_status"], mode["automatic_level"]), ("unknown", 0))
        self.assertEqual((snap_unsupported["bridge"]["candidate_diagnostics"]["automatic_status"],
                          snap_unsupported["bridge"]["candidate_diagnostics"]["automatic_level"]), ("unknown", 0))
        manifest.unlink()
        mode = server.home_snapshot(self.home)["bridge"]["operational_mode"]
        self.assertEqual((mode["mode"], mode["available"], mode["reason"]),
                         ("unknown", False, "bridge_policy_unavailable"))

    def test_capability_negotiation_accepts_future_bridge_and_rejects_bad_contracts(self):
        self._install_bridge("rc12")
        plugin_root = self.home / "plugins" / bridge_reader.BRIDGE_PLUGIN_ID
        manifest = plugin_root / "plugin.yaml"
        caps_file = plugin_root / "astakos_capabilities.json"
        valid_caps = {
            "contract_version": 1,
            "plugin": "astakos-followup-bridge",
            "schema": {"bridge_db": 6, "memory_db": 3},
            "capabilities": {
                "verified_dedup_safety": {
                    "version": 1,
                    "suppression_enforcement": True,
                    "final_send_fencing": True,
                    "lineage_budget_preservation": True,
                },
                "authoritative_policy_status": {
                    "version": 1,
                    "companion_entry": "astakos_followup_bridge.companion:Companion",
                    "live_status_method": "live_status",
                    "auto_signature_entry": "astakos_followup_bridge.candidates:_signature",
                    "readonly_safe": True,
                },
            },
        }
        settings_kw = {"date_format": "iso", "automatic_post_event_outcome_checkin": True, "automatic_adaptive_outcome_checkin": True}
        self._write_permit("continuous", **settings_kw)
        comp = self._companion(**settings_kw)
        auth_sig = bridge_reader._bridge_authoritative_auto_signature(type(comp), comp)
        cfg = bridge_reader.read_bridge_config(self.home, self.ctx.profile_id, self.ctx.user_id)
        with closing(sqlite3.connect(self.bridge_db)) as conn, conn:
            conn.execute(
                "INSERT OR REPLACE INTO kv VALUES (?, ?)",
                (cfg["_policy_kv_key"], json.dumps({"epoch": 11, "level": 3, "signature": auth_sig})),
            )

        # Future Bridge releases work via capability contract without modifying Explorer.
        for future_ver in ("0.1.0-rc.13", "0.1.0-rc.99", "0.2.0"):
            with self.subTest(future_version=future_ver):
                manifest.write_text(f'name: astakos-followup-bridge\nversion: "{future_ver}"\n', encoding="utf-8")
                caps_file.write_text(json.dumps(valid_caps), encoding="utf-8")
                snap = server.home_snapshot(self.home)
                mode = snap["bridge"]["operational_mode"]
                self.assertEqual((mode["mode"], mode["consent_status"], mode["automatic_status"], mode["automatic_level"]),
                                 ("live", "valid", "enabled", 3))

        # Flipping adaptive opt-in without grant renewal shows invalid/disabled on future capability-enabled Bridge.
        self._bridge_settings(automatic_adaptive_outcome_checkin=False)
        snap_stale = server.home_snapshot(self.home)
        self.assertEqual(snap_stale["bridge"]["operational_mode"]["consent_status"], "invalid")
        self.assertEqual(snap_stale["bridge"]["operational_mode"]["automatic_status"], "disabled")
        self._bridge_settings(automatic_adaptive_outcome_checkin=True)

        # Malformed or incompatible capability manifest MUST return unknown even when plugin.yaml says rc.12!
        manifest.write_text('name: astakos-followup-bridge\nversion: "0.1.0-rc.12"\n', encoding="utf-8")
        bad_payloads = [
            ("contract_v2", {**valid_caps, "contract_version": 2}),
            ("contract_bool", {**valid_caps, "contract_version": True}),
            ("wrong_plugin", {**valid_caps, "plugin": "other"}),
            ("bridge_db_7", {**valid_caps, "schema": {"bridge_db": 7, "memory_db": 3}}),
            ("memory_db_4", {**valid_caps, "schema": {"bridge_db": 6, "memory_db": 4}}),
            ("ap_v2", {**valid_caps, "capabilities": {"authoritative_policy_status": {**valid_caps["capabilities"]["authoritative_policy_status"], "version": 2}}}),
            ("readonly_false", {**valid_caps, "capabilities": {"authoritative_policy_status": {**valid_caps["capabilities"]["authoritative_policy_status"], "readonly_safe": False}}}),
            ("bad_companion_entry", {**valid_caps, "capabilities": {"authoritative_policy_status": {**valid_caps["capabilities"]["authoritative_policy_status"], "companion_entry": "other:Cls"}}}),
            ("bad_sig_entry", {**valid_caps, "capabilities": {"authoritative_policy_status": {**valid_caps["capabilities"]["authoritative_policy_status"], "auto_signature_entry": "other:fn"}}}),
            ("missing_ap", {**valid_caps, "capabilities": {}}),
            ("list_payload", []),
        ]
        for label, payload in bad_payloads:
            with self.subTest(bad_case=label):
                caps_file.write_text(json.dumps(payload), encoding="utf-8")
                mode = server.home_snapshot(self.home)["bridge"]["operational_mode"]
                self.assertEqual((mode["mode"], mode["available"], mode["reason"]),
                                 ("unknown", False, "bridge_policy_unsupported"))
                self.assertEqual((mode["automatic_status"], mode["automatic_level"]), ("unknown", 0))

        for label, raw in [
            ("invalid_json", "{oops"),
            ("dup_keys", '{"contract_version": 1, "contract_version": 1}'),
            ("oversized", " " * 66000),
            ("deeply_nested_dict", ('{"a":' * 10000) + "1" + ("}" * 10000)),
            ("deeply_nested_list", ("[" * 10000) + ("]" * 10000)),
        ]:
            with self.subTest(bad_raw=label):
                caps_file.write_text(raw, encoding="utf-8")
                mode = server.home_snapshot(self.home)["bridge"]["operational_mode"]
                self.assertEqual((mode["mode"], mode["available"], mode["reason"]),
                                 ("unknown", False, "bridge_policy_unsupported"))
                self.assertEqual((mode["automatic_status"], mode["automatic_level"]), ("unknown", 0))

        # Symlinked capability manifest fails closed as unavailable (no legacy fallback).
        outside = self.home / "outside_caps.json"
        outside.write_text(json.dumps(valid_caps), encoding="utf-8")
        caps_file.unlink()
        try:
            os.symlink(outside, caps_file)
        except OSError:
            return
        mode = server.home_snapshot(self.home)["bridge"]["operational_mode"]
        self.assertEqual((mode["mode"], mode["available"], mode["reason"]),
                         ("unknown", False, "bridge_policy_unavailable"))

    def test_authoritative_bridge_import_writes_no_bytecode(self):
        plugin_root = self.home / "plugins" / bridge_reader.BRIDGE_PLUGIN_ID
        for cache_dir in list(plugin_root.rglob("__pycache__")):
            shutil.rmtree(cache_dir, ignore_errors=True)
        for mod_name in [m for m in list(sys.modules) if m.startswith("_explorer_bridge_")]:
            sys.modules.pop(mod_name, None)
        prev_bytecode = sys.dont_write_bytecode
        sys.dont_write_bytecode = False
        try:
            snap = server.home_snapshot(self.home)
            self.assertEqual(snap["bridge"]["operational_mode"]["automatic_status"], "enabled")
            self.assertEqual(list(plugin_root.rglob("*.pyc")), [])
            self.assertEqual(list(plugin_root.rglob("__pycache__")), [])
        finally:
            sys.dont_write_bytecode = prev_bytecode

    def test_static_assets_have_no_unsafe_dom_or_inline_handlers(self):
        static_dir = ROOT / "static"
        app_js = (static_dir / "app.js").read_text(encoding="utf-8")
        index_html = (static_dir / "index.html").read_text(encoding="utf-8")
        for forbidden in ("innerHTML", "outerHTML", "insertAdjacentHTML", "document.write", "eval(", "localStorage"):
            self.assertNotIn(forbidden, app_js)
        for forbidden_html in ("onclick=", "onchange=", "style=", "<script>"):
            self.assertNotIn(forbidden_html, index_html)


    def test_static_assets_have_no_unsafe_dom_or_inline_handlers(self):
        static_dir = ROOT / "static"
        app_js = (static_dir / "app.js").read_text(encoding="utf-8")
        index_html = (static_dir / "index.html").read_text(encoding="utf-8")
        for forbidden in ("innerHTML", "outerHTML", "insertAdjacentHTML", "document.write", "eval(", "localStorage"):
            self.assertNotIn(forbidden, app_js)
        for forbidden_html in ("onclick=", "onchange=", "style=", "<script>"):
            self.assertNotIn(forbidden_html, index_html)


class Phase3OwnerWideAndActivityTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if SOURCE_AUTHZ is None:
            raise RuntimeError("Could not locate astakos_memory/authz.py for synthetic fixture tests.")

    def _make_home(self, owner_links: dict):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        home = Path(tmp.name)
        (home / "plugins" / "astakos-memory").mkdir(parents=True)
        shutil.copy2(SOURCE_AUTHZ, home / "plugins" / "astakos-memory" / "authz.py")
        (home / "astakos_memory").mkdir(parents=True)
        (home / "astakos_memory" / "owner-links.json").write_text(json.dumps(owner_links), encoding="utf-8")
        return home

    def test_owner_wide_missing_ambiguous_and_foreign_owner_links_fail_closed(self):
        # Missing desktop owner
        h1 = self._make_home({"telegram": {"111": "owner-1"}})
        with self.assertRaises(ValueError):
            server.load_owner_inspection_scope(h1)

        # Ambiguous multiple desktop owners
        h2 = self._make_home({"desktop": {"a": "owner-1", "b": "owner-2"}})
        with self.assertRaises(ValueError):
            server.load_owner_inspection_scope(h2)

        # Invalid transport key
        h3 = self._make_home({"desktop": {"local": "owner-1"}, "discord": {"9": "owner-1"}})
        with self.assertRaises(ValueError):
            server.load_owner_inspection_scope(h3)

        # Foreign owner on whatsapp must NOT add whatsapp to verified_channels!
        h4 = self._make_home({"desktop": {"local": "owner-1"}, "telegram": {"123": "owner-1"}, "whatsapp": {"999": "owner-2"}})
        _, _, scope = server.load_owner_inspection_scope(h4)
        self.assertEqual(scope.verified_channels, frozenset({"desktop", "telegram"}))

    def test_neutral_relationship_requires_authorized_nonforgotten_source(self):
        home = self._make_home({"desktop": {"local": "owner-1"}, "telegram": {"123": "owner-1"}})
        _, ctx, _ = server.load_owner_inspection_scope(home)
        db = home / "astakos_memory" / "astakos_memory.db"
        _create_schema_v3_db(db, ctx.profile_id)
        now = "2026-12-18T15:00:00+00:00"
        for status, channel, owner in [
            ("active", "whatsapp", "owner-1"),
            ("forgotten", None, "owner-1"),
            ("active", None, "other-owner"),
        ]:
            with closing(sqlite3.connect(str(db))) as conn:
                conn.execute("UPDATE facts SET status=?,applicable_channel=?,owner_user_id=? WHERE id='f-active-1'", (status, channel, owner))
                conn.execute("UPDATE entity_relationships SET subject_name='PRIVATE_REL_SENTINEL' WHERE id='r-pos'")
                conn.commit()
            snap = server.home_snapshot(home, now=now)
            self.assertNotIn("PRIVATE_REL_SENTINEL", json.dumps(snap))
            self.assertNotIn("r-pos", {r["id"] for r in snap["relations"] + snap["historical_relations"]})
        # A readable historical source still supports a historical relationship.
        with closing(sqlite3.connect(str(db))) as conn:
            conn.execute("UPDATE facts SET status='superseded',applicable_channel=NULL,owner_user_id='owner-1' WHERE id='f-active-1'")
            conn.commit()
        snap = server.home_snapshot(home, now=now)
        self.assertIn("r-pos", {r["id"] for r in snap["historical_relations"]})

    def test_owner_wide_unverified_channel_and_forgotten_telegram_redaction(self):
        home = self._make_home({"desktop": {"local": "owner-1"}, "telegram": {"123": "owner-1"}, "whatsapp": {"999": "owner-2"}})
        policy, ctx, scope = server.load_owner_inspection_scope(home)
        mdb = home / "astakos_memory" / "astakos_memory.db"
        _create_schema_v3_db(mdb, ctx.profile_id)
        now = "2026-12-18T12:00:00+00:00"
        mconn = sqlite3.connect(str(mdb))
        try:
            # Add unverified whatsapp fact & forgotten telegram fact
            mconn.execute(
                "INSERT INTO facts (id,profile_id,owner_user_id,visibility,scope,session_id,applicable_channel,origin_channel,"
                "memory_type,slot_key,entity,entity_id,attribute,domain,content,status,revision,observed_at,valid_from,created_at,updated_at,recall_count,last_recalled_at) "
                "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                ("f-wa-unauth", ctx.profile_id, "owner-1", "user_private", "", "", "whatsapp", "whatsapp",
                 "fact", "", "Wa", "ent-wa", "", "ops", "UNVERIFIED_WA_SENTINEL", "active", 1, now, now, now, now, 3, now),
            )
            mconn.execute(
                "INSERT INTO facts (id,profile_id,owner_user_id,visibility,scope,session_id,applicable_channel,origin_channel,"
                "memory_type,slot_key,entity,entity_id,attribute,domain,content,status,revision,observed_at,valid_from,created_at,updated_at) "
                "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                ("f-tg-forg", ctx.profile_id, "owner-1", "user_private", "", "", "telegram", "telegram",
                 "fact", "", "TgForg", "ent-tf", "", "ops", "TG_FORGOTTEN_SENTINEL", "forgotten", 1, now, now, now, now),
            )
            # Add historical superseded relationship + channel-restricted telegram relationship + forgotten relationship
            mconn.execute(
                "INSERT INTO entity_relationships (id,profile_id,subject_entity_id,subject_name,predicate,object_entity_id,object_name,"
                "source_fact_id,confidence,polarity,status,valid_from,valid_until,visibility,session_id,owner_user_id,applicable_channel,created_at,updated_at) "
                "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                ("r-hist", ctx.profile_id, "ent-vortex", "Vortex", "hosted_on", "ent-orion", "Orion",
                 "f-sup-1", 0.9, "positive", "superseded", "2026-12-01T10:00:00+00:00", now, "user_private", "", "owner-1", None, now, now),
            )
            mconn.execute(
                "INSERT INTO entity_relationships (id,profile_id,subject_entity_id,subject_name,predicate,object_entity_id,object_name,"
                "source_fact_id,confidence,polarity,status,valid_from,valid_until,visibility,session_id,owner_user_id,applicable_channel,created_at,updated_at) "
                "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                ("r-wa-unauth", ctx.profile_id, "ent-wa", "Wa", "uses", "ent-atlas", "Atlas",
                 "f-wa-unauth", 0.9, "positive", "active", now, None, "user_private", "", "owner-1", "whatsapp", now, now),
            )
            mconn.execute(
                "INSERT INTO curator_metrics (ts,profile_id,outcome,latency_ms,ops_applied) VALUES (?,?,?,?,?)",
                ("2026-12-17T12:00:00+00:00", ctx.profile_id, "relationship:recalled_1_hop", 0.0, 4),
            )
            mconn.execute(
                "INSERT INTO curator_metrics (ts,profile_id,outcome,latency_ms,ops_applied) VALUES (?,?,?,?,?)",
                ("2026-12-17T12:00:00+00:00", ctx.profile_id, "relationship:recalled_2_hop", 0.0, 2),
            )
            mconn.commit()
        finally:
            mconn.close()

        bdb = home / "plugin-data" / "astakos-followup-bridge" / "bridge.db"
        _create_bridge_v6_db(bdb, ctx.profile_id)
        bconn = sqlite3.connect(str(bdb))
        try:
            # Add unverified whatsapp followup and telegram followup bound to forgotten telegram fact
            bconn.execute(
                "INSERT INTO followups VALUES (" + ",".join("?" for _ in range(42)) + ")",
                ("fu-wa-unauth", "kwa", ctx.profile_id, "owner-1", "user_private", "whatsapp", "whatsapp", "whatsapp",
                 "f-wa-unauth", "f-wa-unauth", 1, "", _sha256("x"), now, None, "Wa", "", "UNVERIFIED_WA_FU_SENTINEL",
                 "scheduled_recheck", "{}", None, None, "Europe/Athens", now, None, "active", "", "", 0, 2,
                 None, None, None, None, "", 0, None, None, 0, 1, now, now),
            )
            bconn.execute(
                "INSERT INTO followups VALUES (" + ",".join("?" for _ in range(42)) + ")",
                ("fu-tg-forg", "ktgf", ctx.profile_id, "owner-1", "user_private", "telegram", "telegram", "telegram",
                 "f-tg-forg", "f-tg-forg", 1, "secret.tg", _sha256("x"), now, None, "TgForg", "", "TG_FORG_FU_SENTINEL",
                 "scheduled_recheck", "{}", None, None, "Europe/Athens", now, None, "active", "", "", 0, 2,
                 None, None, None, None, "", 0, None, None, 0, 1, now, now),
            )
            bconn.commit()
        finally:
            bconn.close()

        snap = server.home_snapshot(home, now="2026-12-18T15:00:00+00:00")
        raw = json.dumps(snap, ensure_ascii=False)
        for bad in ("UNVERIFIED_WA_SENTINEL", "UNVERIFIED_WA_FU_SENTINEL", "TG_FORGOTTEN_SENTINEL", "TG_FORG_FU_SENTINEL"):
            self.assertNotIn(bad, raw)

        # Telegram followup bound to forgotten fact is visible as redacted entry (title=None)
        fu_map = {f["id"]: f for f in snap["bridge"]["followups"]}
        self.assertIn("fu-tg-forg", fu_map)
        self.assertFalse(fu_map["fu-tg-forg"]["source_authorized"])
        self.assertIsNone(fu_map["fu-tg-forg"]["title"])
        self.assertNotIn("fu-wa-unauth", fu_map)

        # Historical relations include superseded & expired, exclude forgotten & whatsapp
        hist_ids = {r["id"] for r in snap["historical_relations"]}
        self.assertIn("r-hist", hist_ids)
        self.assertIn("r-exp", hist_ids)
        self.assertNotIn("r-forg", hist_ids)
        self.assertNotIn("r-wa-unauth", hist_ids)

        # Active relations include verified telegram r-tg
        self.assertIn("r-tg", {r["id"] for r in snap["relations"]})

        # Relationship quality rates & daily trends
        rq = snap["relationship_quality"]
        self.assertEqual(rq["sample_size"], 3)
        self.assertAlmostEqual(rq["evidence_rejection_rate"], round(1 / 3, 4))
        self.assertEqual(len(snap["relationship_daily_trends"]), 2)
        self.assertEqual(
            [d["day"] for d in snap["relationship_daily_trends"]],
            ["2026-12-17", "2026-12-18"],
        )

        # Recall telemetry honesty
        rt = snap["recall_telemetry"]
        self.assertEqual(rt["recalled_1_hop"], 4)
        self.assertEqual(rt["recalled_2_hop"], 2)
        self.assertIn("semantic_and_lexical_scores", rt["unavailable_fields"])
        self.assertIn("traversed_relationship_paths", rt["unavailable_fields"])

        # Live activity UIDs are unique across repeated polls
        snap2 = server.home_snapshot(home, now="2026-12-18T15:00:05+00:00")
        uids1 = [x["uid"] for x in snap["live_activity"]]
        uids2 = [x["uid"] for x in snap2["live_activity"]]
        self.assertEqual(len(uids1), len(set(uids1)))
        self.assertEqual(uids1, uids2)

        # Verify channel-neutral bridge_snapshot backward compatibility
        mem_neutral = server.snapshot(mdb, policy, ctx, now="2026-12-18T15:00:00+00:00")
        br_neutral = bridge_reader.bridge_snapshot(home, mem_neutral, policy, ctx, now="2026-12-18T15:00:00+00:00")
        self.assertNotIn("fu-tg-only", {f["id"] for f in br_neutral["followups"]})

    def test_relationship_quality_zero_proposed_returns_none_rates(self):
        rq = server._build_relationship_quality({"rejected_shape": 2})
        self.assertEqual(rq["sample_size"], 0)
        self.assertIsNone(rq["evidence_rejection_rate"])
        self.assertIsNone(rq["evidence_validation_rate"])
        self.assertIsNone(rq["rate_denominator"])

    def test_large_synthetic_dataset_performance_bounded(self):
        home = self._make_home({"desktop": {"local": "owner-1"}, "telegram": {"123": "owner-1"}})
        policy, ctx, _ = server.load_owner_inspection_scope(home)
        mdb = home / "astakos_memory" / "astakos_memory.db"
        _create_schema_v3_db(mdb, ctx.profile_id)
        now = "2026-12-18T12:00:00+00:00"
        mconn = sqlite3.connect(str(mdb))
        try:
            mconn.executemany(
                "INSERT INTO facts (id,profile_id,owner_user_id,visibility,scope,session_id,applicable_channel,origin_channel,"
                "memory_type,slot_key,entity,entity_id,attribute,domain,content,status,revision,observed_at,valid_from,created_at,updated_at,recall_count,last_recalled_at) "
                "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                [
                    (f"bf-{i}", ctx.profile_id, "owner-1", "user_private", "", "", "telegram" if i % 5 == 0 else None,
                     "desktop", "fact", f"slot.{i}", f"Entity{i % 50}", f"ent-{i % 50}", "attr", "perf",
                     f"Synthetic performance fact {i}", "active", 1, now, now, now, now, i % 10, now if i % 3 == 0 else None)
                    for i in range(1000)
                ],
            )
            mconn.executemany(
                "INSERT INTO entity_relationships (id,profile_id,subject_entity_id,subject_name,predicate,object_entity_id,object_name,"
                "source_fact_id,confidence,polarity,status,valid_from,valid_until,visibility,session_id,owner_user_id,applicable_channel,created_at,updated_at) "
                "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                [
                    (f"br-{i}", ctx.profile_id, f"ent-{i % 50}", f"Entity{i % 50}", "links_to", f"ent-{(i + 1) % 50}", f"Entity{(i + 1) % 50}",
                     f"bf-{i}", 0.9, "negated" if i % 7 == 0 else "positive", "active", now, None, "user_private", "", "owner-1", None, now, now)
                    for i in range(300)
                ],
            )
            mconn.executemany(
                "INSERT INTO curator_log (ts,profile_id,action,target_id,source,reason) VALUES (?,?,?,?,?,?)",
                [(now, ctx.profile_id, "ADD", f"bf-{i}", "curator", "ok") for i in range(500)],
            )
            mconn.executemany(
                "INSERT INTO curator_metrics (ts,profile_id,outcome,latency_ms,ops_applied) VALUES (?,?,?,?,?)",
                [(now, ctx.profile_id, "relationship:proposed" if i % 2 == 0 else "relationship:evidence_validated", 0.0, 1) for i in range(300)],
            )
            mconn.commit()
        finally:
            mconn.close()

        bdb = home / "plugin-data" / "astakos-followup-bridge" / "bridge.db"
        _create_bridge_v6_db(bdb, ctx.profile_id, empty=True)
        bconn = sqlite3.connect(str(bdb))
        try:
            bconn.executemany(
                "INSERT INTO followups VALUES (" + ",".join("?" for _ in range(42)) + ")",
                [
                    (f"pfu-{i}", f"pk-{i}", ctx.profile_id, "owner-1", "user_private", "desktop", "telegram" if i % 4 == 0 else None, "telegram",
                     f"bf-{i}", f"bf-{i}", 1, "", _sha256(f"Synthetic performance fact {i}"), now, None,
                     f"Entity{i % 50}", "attr", f"Perf followup {i}", "scheduled_recheck", "{}", None, None, "Europe/Athens",
                     now, None, "active", "", "", 0, 2, None, None, None, None, "", 0, None, None, 0, 1, now, now)
                    for i in range(100)
                ],
            )
            bconn.executemany(
                "INSERT INTO followup_events (followup_id,ts_utc,event_type,actor,source_channel,old_status,new_status,detail_json) VALUES (?,?,?,?,?,?,?,?)",
                [(f"pfu-{i % 100}", now, "CREATED", "candidate_processor", "desktop", None, "active", "{}") for i in range(500)],
            )
            bconn.commit()
        finally:
            bconn.close()

        snap = server.home_snapshot(home, now=now)
        total_ms = snap["duration_ms"] + snap["bridge"]["duration_ms"]
        print(f"\n[PERF 1000 facts / 300 rels / 500 mem_logs / 300 metrics / 100 followups / 500 br_events] memory={snap['duration_ms']}ms bridge={snap['bridge']['duration_ms']}ms total={total_ms:.1f}ms")
        self.assertLess(total_ms, 1500.0)
        self.assertEqual(len(snap["live_activity"]), server.ACTIVITY_LIMIT)


if __name__ == "__main__":
    unittest.main()
