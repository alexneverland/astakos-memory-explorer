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

import server  # noqa: E402

AUTHZ_CANDIDATES = (
    Path.home() / "AppData" / "Local" / "hermes" / "plugins" / "astakos-memory" / "authz.py",
    Path(os.environ.get("ASTAKOS_MEMORY_REPO", str(ROOT.parent / "astakos-memory"))) / "astakos_memory" / "authz.py",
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


if __name__ == "__main__":
    unittest.main()
