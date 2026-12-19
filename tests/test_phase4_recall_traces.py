"""Phase 4 tests for Explorer read-only recall trace reader, redaction, and HTTP API."""

from __future__ import annotations

import http.client
import json
import os
from pathlib import Path
import shutil
import sqlite3
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import recall_trace_reader  # noqa: E402
import server  # noqa: E402

MEMORY_REPO = Path(os.environ.get("ASTAKOS_MEMORY_REPO", str(ROOT.parent / "astakos-memory")))
AUTHZ_PATH = MEMORY_REPO / "astakos_memory" / "authz.py"


def _seed_trace_db(db_path: Path, rows: list[dict], *, schema_version: str = "1") -> None:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(db_path))
    try:
        conn.executescript(
            """
            CREATE TABLE schema_meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
            CREATE TABLE recall_traces (
                seq INTEGER PRIMARY KEY AUTOINCREMENT,
                trace_id TEXT NOT NULL UNIQUE,
                ts_utc TEXT NOT NULL,
                profile_id TEXT NOT NULL,
                owner_user_id TEXT NOT NULL DEFAULT '',
                authorized_channel TEXT NOT NULL DEFAULT '',
                session_scoped INTEGER NOT NULL DEFAULT 0,
                entry_point TEXT NOT NULL,
                scoring_version TEXT NOT NULL DEFAULT 'hybrid_v1',
                strategies_json TEXT NOT NULL,
                candidates_json TEXT NOT NULL,
                rejections_json TEXT NOT NULL,
                traversed_edges_json TEXT NOT NULL,
                selected_fact_ids_json TEXT NOT NULL,
                hop_1_count INTEGER NOT NULL DEFAULT 0,
                hop_2_count INTEGER NOT NULL DEFAULT 0,
                max_hop INTEGER NOT NULL DEFAULT 0,
                context_inclusion TEXT,
                stage_timings_ms_json TEXT NOT NULL,
                total_latency_ms REAL NOT NULL,
                redacted_fact_count INTEGER NOT NULL DEFAULT 0,
                payload_bytes INTEGER NOT NULL DEFAULT 0
            );
            """
        )
        conn.execute("INSERT INTO schema_meta(key, value) VALUES ('schema_version', ?)", (schema_version,))
        for r in rows:
            conn.execute(
                """
                INSERT INTO recall_traces (
                    trace_id, ts_utc, profile_id, owner_user_id, authorized_channel,
                    session_scoped, entry_point, scoring_version, strategies_json,
                    candidates_json, rejections_json, traversed_edges_json,
                    selected_fact_ids_json, hop_1_count, hop_2_count, max_hop,
                    context_inclusion, stage_timings_ms_json, total_latency_ms,
                    redacted_fact_count, payload_bytes
                ) VALUES (?, ?, ?, ?, ?, ?, ?, 'hybrid_v1', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    r["trace_id"], r["ts_utc"], r["profile_id"], r["owner_user_id"],
                    r.get("authorized_channel", ""), int(r.get("session_scoped", 0)),
                    r.get("entry_point", "prefetch"),
                    json.dumps(r.get("strategies", ["dense", "fts5", "hybrid"])),
                    json.dumps(r.get("candidates", [])),
                    json.dumps(r.get("rejections", [])),
                    json.dumps(r.get("traversed_edges", [])),
                    json.dumps(r.get("selected_fact_ids", [])),
                    int(r.get("hop_1_count", 0)), int(r.get("hop_2_count", 0)), int(r.get("max_hop", 0)),
                    r.get("context_inclusion", "prefetch_injected"),
                    json.dumps(r.get("stage_timings_ms", {"query_prep_ms": 5.0, "dense_fts_ms": 2.0})),
                    float(r.get("total_latency_ms", 10.0)),
                    int(r.get("redacted_fact_count", 0)),
                    int(r.get("payload_bytes", 256)),
                ),
            )
        conn.commit()
    finally:
        conn.close()


class Phase4RecallTraceExplorerTests(unittest.TestCase):
    def _setup_home(self) -> tuple[Path, str]:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        home = Path(tmp.name)
        plugin_dir = home / "plugins" / "astakos-memory"
        plugin_dir.mkdir(parents=True, exist_ok=True)
        shutil.copy2(AUTHZ_PATH, plugin_dir / "authz.py")

        cfg_dir = home / "astakos_memory"
        cfg_dir.mkdir(parents=True, exist_ok=True)
        (cfg_dir / "owner-links.json").write_text(
            json.dumps({"desktop": {"local-owner": "owner1"}, "telegram": {"tg-123": "owner1"}}),
            encoding="utf-8",
        )
        (cfg_dir / "config.json").write_text(json.dumps({"recall_tracing_enabled": True}), encoding="utf-8")

        import runpy
        authz = runpy.run_path(str(plugin_dir / "authz.py"))
        prof = authz["canonical_profile_id"](home)
        return home, prof

    def _ctx(self, prof: str, user_id: str = "owner1"):
        class _Ctx:
            profile_id = prof
        c = _Ctx()
        c.user_id = user_id
        return c

    def test_missing_and_corrupt_trace_db_fail_cleanly(self) -> None:
        home, prof = self._setup_home()
        mem_snap = {"facts": [], "relations": [], "historical_relations": []}
        res = recall_trace_reader.recall_traces_snapshot(
            home, mem_snap, self._ctx(prof), verified_channels={"desktop", "telegram"}
        )
        self.assertEqual(res["status"], "unavailable")
        self.assertEqual(res["reason"], "recall_traces_db_missing")
        self.assertIs(res["tracing_enabled_in_config"], True)

        db = home / "astakos_memory" / "recall_traces.db"
        db.write_bytes(b"corrupted garbage")
        res2 = recall_trace_reader.recall_traces_snapshot(
            home, mem_snap, self._ctx(prof), verified_channels={"desktop", "telegram"}
        )
        self.assertEqual(res2["status"], "unavailable")
        self.assertEqual(res2["reason"], "recall_traces_db_unreadable")

        db.unlink()
        _seed_trace_db(db, [], schema_version="99")
        res3 = recall_trace_reader.recall_traces_snapshot(
            home, mem_snap, self._ctx(prof), verified_channels={"desktop", "telegram"}
        )
        self.assertEqual(res3["status"], "unavailable")
        self.assertEqual(res3["reason"], "unsupported_trace_schema")

    def test_owner_profile_channel_isolation_and_live_redaction(self) -> None:
        home, prof = self._setup_home()
        db = home / "astakos_memory" / "recall_traces.db"
        mem_snap = {
            "facts": [
                {
                    "id": "fact-ok",
                    "entity": "Vortex",
                    "memory_type": "fact",
                    "applicable_channel": "",
                    "effective_status": "active",
                    "content": "Vortex hosted on Atlas.",
                }
            ],
            "relations": [
                {
                    "id": "rel-ok",
                    "source_fact_id": "fact-ok",
                    "subject_entity_id": "e-vortex",
                    "object_entity_id": "e-atlas",
                    "subject_name": "Vortex",
                    "object_name": "Atlas",
                    "predicate": "hosted_on",
                    "polarity": "positive",
                    "effective_status": "active",
                }
            ],
            "historical_relations": [],
        }
        _seed_trace_db(
            db,
            [
                {
                    "trace_id": "rt-owner-tg",
                    "ts_utc": "2026-12-18T10:00:00+00:00",
                    "profile_id": prof,
                    "owner_user_id": "owner1",
                    "authorized_channel": "telegram",
                    "candidates": [
                        {"fact_id": "fact-ok", "rank": 1, "score": 0.7, "dense_score": 0.65, "fts_rank": 0, "exact_id_hits": 0, "is_bridge": False, "hop": 0, "stage": "dense_fts"},
                        {"fact_id": "fact-forgotten", "rank": 2, "score": 0.5, "dense_score": 0.48, "fts_rank": 1, "exact_id_hits": 0, "is_bridge": False, "hop": 0, "stage": "dense_fts"},
                    ],
                    "rejections": [
                        {"fact_id": "fact-forgotten", "reason_code": "precision", "stage": "gate_select"},
                        {"fact_id": "", "reason_code": "bounded_no_paths", "stage": "bounded_1hop"},
                    ],
                    "traversed_edges": [
                        {"rel_id": "rel-ok", "source_fact_id": "fact-ok", "subject_entity_id": "e-vortex", "object_entity_id": "e-atlas", "predicate": "hosted_on", "direction": "outgoing", "hop_depth": 1, "stage": "structured_1hop", "selected": True},
                        {"rel_id": "rel-secret", "source_fact_id": "fact-forgotten", "subject_entity_id": "e-secret", "object_entity_id": "e-leak", "predicate": "secret_edge", "direction": "outgoing", "hop_depth": 2, "stage": "bounded_2hop", "selected": True},
                    ],
                    "selected_fact_ids": ["fact-ok", "fact-forgotten"],
                    "hop_1_count": 1,
                    "hop_2_count": 1,
                    "max_hop": 2,
                    "total_latency_ms": 20.0,
                },
                {
                    "trace_id": "rt-foreign-owner",
                    "ts_utc": "2026-12-18T11:00:00+00:00",
                    "profile_id": prof,
                    "owner_user_id": "foreign-user",
                    "authorized_channel": "desktop",
                    "total_latency_ms": 50.0,
                },
                {
                    "trace_id": "rt-other-profile",
                    "ts_utc": "2026-12-18T12:00:00+00:00",
                    "profile_id": "other-profile",
                    "owner_user_id": "owner1",
                    "authorized_channel": "desktop",
                    "total_latency_ms": 50.0,
                },
                {
                    "trace_id": "rt-unverified-wa",
                    "ts_utc": "2026-12-18T13:00:00+00:00",
                    "profile_id": prof,
                    "owner_user_id": "owner1",
                    "authorized_channel": "whatsapp",
                    "total_latency_ms": 40.0,
                },
                {
                    "trace_id": "rt-session-only",
                    "ts_utc": "2026-12-18T14:00:00+00:00",
                    "profile_id": prof,
                    "owner_user_id": "owner1",
                    "authorized_channel": "desktop",
                    "session_scoped": 1,
                    "candidates": [{"fact_id": "fact-session-secret", "rank": 1, "score": 0.9, "dense_score": 0.9, "fts_rank": 0, "exact_id_hits": 0}],
                    "selected_fact_ids": ["fact-session-secret"],
                    "total_latency_ms": 10.0,
                },
            ],
        )

        before_bytes = db.read_bytes()
        snap = recall_trace_reader.recall_traces_snapshot(
            home, mem_snap, self._ctx(prof), verified_channels={"desktop", "telegram"}
        )
        self.assertEqual(snap["status"], "ok")
        trace_ids = [t["trace_id"] for t in snap["traces"]]
        self.assertEqual(trace_ids, ["rt-session-only", "rt-owner-tg"])
        # foreign-owner + unverified whatsapp excluded from this profile; other-profile row is never even counted
        self.assertEqual(snap["excluded_traces_count"], 2)

        # Forgotten and secret edge IDs must NEVER appear anywhere in returned JSON
        dump = json.dumps(snap, ensure_ascii=False)
        for leak in ("fact-forgotten", "rel-secret", "e-secret", "e-leak", "secret_edge", "fact-session-secret", "foreign-user"):
            self.assertNotIn(leak, dump)

        # Hop counts must be recomputed ONLY from authorized surviving edges
        tg_trace = next(t for t in snap["traces"] if t["trace_id"] == "rt-owner-tg")
        self.assertEqual(tg_trace["hop_1_count"], 1)
        self.assertEqual(tg_trace["hop_2_count"], 0)
        self.assertEqual(tg_trace["max_hop"], 1)
        self.assertEqual(tg_trace["redacted_items_count"], 4)

        sess_trace = next(t for t in snap["traces"] if t["trace_id"] == "rt-session-only")
        self.assertTrue(sess_trace["redacted_only"])
        self.assertEqual(sess_trace["selected_count"], 0)

        # Quality dashboard exact math
        qd = snap["quality_dashboard"]
        self.assertEqual(qd["sample_size"], 2)
        self.assertEqual(qd["zero_result_count"], 1)
        self.assertEqual(qd["zero_result_rate"], 0.5)
        self.assertEqual(qd["latency_ms"]["median"], 15.0)
        self.assertEqual(qd["latency_ms"]["p95"], 19.5)
        self.assertIn("δεν αποτελούν απόδειξη", qd["accuracy_disclaimer"])

        # Read-only guarantee: DB bytes untouched
        self.assertEqual(db.read_bytes(), before_bytes)

    def test_end_to_end_real_memory_provider_to_explorer_http_api(self) -> None:
        if not MEMORY_REPO.is_dir():
            self.skipTest("Paired Memory worktree unavailable")
        sys.path.insert(0, str(MEMORY_REPO))
        try:
            from astakos_memory import AstakosMemoryProvider
            from astakos_memory.embedder import HashEmbedder
        except ImportError:
            self.skipTest("Astakos Memory dependencies unavailable in current interpreter")

        home, _ = self._setup_home()
        prov = AstakosMemoryProvider()
        prov.initialize(
            session_id="sess-e2e",
            hermes_home=str(home),
            platform="desktop",
            gateway_session_key="agent:main:desktop:dm:local-owner",
            user_id="local-owner",
            embedder=HashEmbedder(),
            recall_tracing_enabled=True,
        )
        self.addCleanup(prov.shutdown)
        # Use owner_user_id="owner1" matching the canonical owner resolved in owner-links.json
        prov.on_turn_start(
            1,
            "What SSH port is used for project Vortex?",
            session_id="sess-e2e",
            author_id="local-owner",
        )
        tctx = prov._turn_ctx(session_id="sess-e2e", author_id="local-owner")
        prov._store.add_fact(
            "Project Vortex is hosted on Atlas.",
            entity="Vortex",
            ctx=tctx,
            relationships=[{"predicate": "hosted_on", "object": "Atlas"}],
        )
        prov._store.add_fact(
            "Atlas uses gateway Cedar.",
            entity="Atlas",
            ctx=tctx,
            relationships=[{"predicate": "uses", "object": "Cedar"}],
        )
        prov._store.add_fact(
            "Gateway Cedar SSH port is 2222.",
            entity="Cedar",
            attribute="port",
            ctx=tctx,
        )
        out = prov.prefetch("What SSH port is used for project Vortex?", session_id="sess-e2e")
        self.assertIn("2222", out)

        httpd, port, token = server.create_server(home, port=0)
        import threading
        th = threading.Thread(target=httpd.serve_forever, daemon=True)
        th.start()
        self.addCleanup(lambda: (httpd.shutdown(), httpd.server_close(), th.join(timeout=2)))

        conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
        try:
            conn.request("GET", "/api/state", headers={"Authorization": f"Bearer {token}"})
            resp = conn.getresponse()
            self.assertEqual(resp.status, 200)
            csp = resp.getheader("Content-Security-Policy") or ""
            self.assertIn("default-src 'none'", csp)
            payload = json.loads(resp.read().decode("utf-8"))
            rt = payload["recall_traces"]
            self.assertEqual(rt["status"], "ok")
            self.assertEqual(len(rt["traces"]), 1)
            tr = rt["traces"][0]
            self.assertEqual(tr["max_hop"], 2)
            self.assertEqual(tr["context_inclusion"], "prefetch_injected")
            sel_edges = [e for e in tr["traversed_edges"] if e["selected"]]
            self.assertEqual(len(sel_edges), 2)
            self.assertEqual([e["hop_depth"] for e in sel_edges], [1, 2])
            self.assertEqual([e["stage"] for e in sel_edges], ["bounded_2hop", "bounded_2hop"])
        finally:
            conn.close()


if __name__ == "__main__":
    unittest.main()
