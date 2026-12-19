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
sys.path.insert(0, str(MEMORY_REPO))


def _seed_trace_db(db_path: Path, rows: list[dict], *, schema_version: str = "2", authorized: bool = True) -> None:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(db_path))
    try:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS schema_meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS recall_traces (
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
        conn.execute("INSERT OR REPLACE INTO schema_meta(key, value) VALUES ('schema_version', '3')")
        conn.execute("INSERT OR REPLACE INTO schema_meta(key, value) VALUES ('recall_trace_schema_version', ?)", (schema_version,))
        conn.execute("INSERT OR REPLACE INTO schema_meta(key, value) VALUES ('recall_trace_authorized', ?)", ("1" if authorized else "0",))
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
        self.assertEqual(res["reason"], "recall_traces_table_missing")
        self.assertIs(res["tracing_authorized"], False)
        self.assertEqual(res["tracing_state"], "disabled")

        db = home / "astakos_memory" / "astakos_memory.db"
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
        db = home / "astakos_memory" / "astakos_memory.db"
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
                        {"rel_id": "rel-ok", "source_fact_id": "fact-ok", "anchor_fact_id": "fact-ok", "target_fact_id": "fact-ok", "direction": "outgoing", "hop_depth": 1, "stage": "structured_1hop", "selected": True},
                        {"rel_id": "rel-secret", "source_fact_id": "fact-forgotten", "anchor_fact_id": "fact-forgotten", "target_fact_id": "fact-forgotten", "direction": "outgoing", "hop_depth": 2, "stage": "bounded_2hop", "selected": True},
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

        # Quality dashboard exact math (zero-result recalls are untracked rather than reported as 0%)
        qd = snap["quality_dashboard"]
        self.assertEqual(qd["sample_size"], 2)
        self.assertEqual(qd["redacted_selection_count"], 1)
        self.assertEqual(qd["zero_result_tracking"], "untracked_non_empty_only")
        self.assertIsNone(qd["zero_result_count"])
        self.assertIsNone(qd["zero_result_denominator"])
        self.assertIsNone(qd["zero_result_rate"])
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

    # --- Phase 4 independent audit regression tests ---

    def test_redacted_selection_distinguished_from_genuine_zero_result_with_exact_denominator(self) -> None:
        home, prof = self._setup_home()
        db = home / "astakos_memory" / "astakos_memory.db"
        mem_snap = {
            "facts": [
                {"id": "f-live", "entity": "Alpha", "memory_type": "fact", "applicable_channel": "", "effective_status": "active", "content": "Live fact."}
            ],
            "relations": [],
            "historical_relations": [],
        }
        _seed_trace_db(
            db,
            [
                {
                    "trace_id": "rt-active", "ts_utc": "2026-12-18T10:00:00+00:00",
                    "profile_id": prof, "owner_user_id": "owner1", "authorized_channel": "desktop",
                    "candidates": [{"fact_id": "f-live", "rank": 1, "score": 0.8, "dense_score": 0.8, "fts_rank": 0, "exact_id_hits": 0}],
                    "selected_fact_ids": ["f-live"], "context_inclusion": "prefetch_injected", "total_latency_ms": 10.0,
                },
                {
                    "trace_id": "rt-genuine-empty", "ts_utc": "2026-12-18T10:01:00+00:00",
                    "profile_id": prof, "owner_user_id": "owner1", "authorized_channel": "desktop",
                    "candidates": [], "selected_fact_ids": [], "context_inclusion": "empty", "total_latency_ms": 8.0,
                },
                {
                    # Simulates a trace where the recalled fact was forgotten & DB still had prefetch_injected
                    "trace_id": "rt-forgotten-sel", "ts_utc": "2026-12-18T10:02:00+00:00",
                    "profile_id": prof, "owner_user_id": "owner1", "authorized_channel": "desktop",
                    "candidates": [{"fact_id": "f-gone", "rank": 1, "score": 0.8, "dense_score": 0.8, "fts_rank": 0, "exact_id_hits": 0}],
                    "selected_fact_ids": ["f-gone"], "context_inclusion": "prefetch_injected", "total_latency_ms": 12.0,
                },
            ],
        )
        snap = recall_trace_reader.recall_traces_snapshot(
            home, mem_snap, self._ctx(prof), verified_channels={"desktop", "telegram"}
        )
        by_id = {t["trace_id"]: t for t in snap["traces"]}
        self.assertIsNone(by_id["rt-forgotten-sel"]["context_inclusion"])
        self.assertTrue(by_id["rt-forgotten-sel"]["selection_redacted"])
        self.assertFalse(by_id["rt-genuine-empty"]["selection_redacted"])

        qd = snap["quality_dashboard"]
        self.assertEqual(qd["sample_size"], 3)
        self.assertEqual(qd["redacted_selection_count"], 1)
        self.assertEqual(qd["zero_result_tracking"], "untracked_non_empty_only")
        self.assertIsNone(qd["zero_result_count"])
        self.assertIsNone(qd["zero_result_denominator"])
        self.assertIsNone(qd["zero_result_rate"])

    def test_deduplicated_edges_aborted_overflow_and_rescued_rejections_in_quality_dashboard(self) -> None:
        home, prof = self._setup_home()
        db = home / "astakos_memory" / "astakos_memory.db"
        mem_snap = {
            "facts": [
                {"id": "f1", "entity": "Vortex", "memory_type": "fact", "applicable_channel": "", "effective_status": "active", "content": "Vortex hosted on Atlas."},
                {"id": "f2", "entity": "Atlas", "memory_type": "fact", "applicable_channel": "", "effective_status": "active", "content": "Atlas uses Cedar."},
            ],
            "relations": [
                {"id": "r1", "source_fact_id": "f1", "subject_entity_id": "e-v", "object_entity_id": "e-a", "subject_name": "Vortex", "object_name": "Atlas", "predicate": "hosted_on", "polarity": "positive", "effective_status": "active"},
                {"id": "r2", "source_fact_id": "f2", "subject_entity_id": "e-a", "object_entity_id": "e-c", "subject_name": "Atlas", "object_name": "Cedar", "predicate": "uses", "polarity": "positive", "effective_status": "active"},
            ],
            "historical_relations": [],
        }
        _seed_trace_db(
            db,
            [
                {
                    "trace_id": "rt-dup-legacy", "ts_utc": "2026-12-18T11:00:00+00:00",
                    "profile_id": prof, "owner_user_id": "owner1", "authorized_channel": "desktop",
                    "traversed_edges": [
                        {"rel_id": "r1", "source_fact_id": "f1", "anchor_fact_id": "f1", "target_fact_id": "f2", "direction": "outgoing", "hop_depth": 1, "stage": "structured_1hop", "selected": False},
                        {"rel_id": "r1", "source_fact_id": "f1", "anchor_fact_id": "f1", "target_fact_id": "f2", "direction": "outgoing", "hop_depth": 1, "stage": "bounded_2hop", "selected": True},
                        {"rel_id": "r2", "source_fact_id": "f2", "anchor_fact_id": "f1", "target_fact_id": "f2", "direction": "outgoing", "hop_depth": 2, "stage": "bounded_2hop", "selected": False},
                    ],
                    "rejections": [
                        {"fact_id": "f1", "reason_code": "precision", "stage": "direct_rescued_by_bridge", "rescued": True},
                        {"fact_id": "f2", "reason_code": "below_confidence_floor", "stage": "gate_select", "rescued": False},
                    ],
                    "selected_fact_ids": ["f1"], "context_inclusion": "prefetch_injected", "total_latency_ms": 15.0,
                },
                {
                    "trace_id": "rt-ov", "ts_utc": "2026-12-18T11:01:00+00:00",
                    "profile_id": prof, "owner_user_id": "owner1", "authorized_channel": "desktop",
                    "rejections": [{"fact_id": "", "reason_code": "bounded_overflow", "stage": "bounded_2hop"}],
                    "selected_fact_ids": [], "context_inclusion": "empty", "total_latency_ms": 11.0,
                },
            ],
        )
        snap = recall_trace_reader.recall_traces_snapshot(
            home, mem_snap, self._ctx(prof), verified_channels={"desktop", "telegram"}
        )
        tr = next(t for t in snap["traces"] if t["trace_id"] == "rt-dup-legacy")
        self.assertEqual(len(tr["traversed_edges"]), 2)
        self.assertEqual(tr["hop_1_count"], 1)
        self.assertEqual(tr["hop_2_count"], 1)
        e1 = next(e for e in tr["traversed_edges"] if e["rel_id"] == "r1")
        self.assertTrue(e1["selected"])
        self.assertEqual(e1["stages"], ["structured_1hop", "bounded_2hop"])

        qd = snap["quality_dashboard"]
        self.assertEqual(qd["relationship_outcomes"]["total_traversed_edges"], 2)
        self.assertEqual(qd["relationship_outcomes"]["total_selected_edges"], 1)
        self.assertEqual(qd["relationship_outcomes"]["total_unselected_edges"], 1)
        self.assertEqual(qd["relationship_outcomes"]["traces_with_aborted_overflow"], 1)
        self.assertEqual(qd["rescued_count"], 1)
        self.assertNotIn("precision", qd["filtering_reasons"])
        self.assertIn("below_confidence_floor", qd["filtering_reasons"])

    def test_over_500_owner_rows_reports_truncated_not_foreign_owner(self) -> None:
        home, prof = self._setup_home()
        db = home / "astakos_memory" / "astakos_memory.db"
        rows = [
            {
                "trace_id": f"rt-o-{i}", "ts_utc": "2026-12-18T12:00:00+00:00",
                "profile_id": prof, "owner_user_id": "owner1", "authorized_channel": "desktop",
                "selected_fact_ids": [], "context_inclusion": "empty", "total_latency_ms": 5.0,
            }
            for i in range(505)
        ]
        for j in range(2):
            rows.append({
                "trace_id": f"rt-f-{j}", "ts_utc": "2026-12-18T12:00:00+00:00",
                "profile_id": prof, "owner_user_id": "foreign-owner", "authorized_channel": "desktop",
                "selected_fact_ids": [], "context_inclusion": "empty", "total_latency_ms": 5.0,
            })
        _seed_trace_db(db, rows)

        snap = recall_trace_reader.recall_traces_snapshot(
            home, {"facts": [], "relations": [], "historical_relations": []},
            self._ctx(prof), verified_channels={"desktop", "telegram"},
        )
        self.assertEqual(len(snap["traces"]), 500)
        self.assertTrue(snap["truncated"])
        self.assertEqual(snap["excluded_traces_count"], 2)

    def test_symlink_or_reparse_point_trace_db_rejected_fail_closed(self) -> None:
        import os, subprocess
        home, prof = self._setup_home()
        junc_target = self._setup_home()[0] / "astakos_memory"
        _seed_trace_db(junc_target / "astakos_memory.db", [])

        alt_home = Path(tempfile.mkdtemp())
        self.addCleanup(lambda: shutil.rmtree(alt_home, ignore_errors=True))
        junc_dir = alt_home / "astakos_memory"
        if os.name == "nt":
            subprocess.run(["cmd", "/c", "mklink", "/J", str(junc_dir), str(junc_target)], check=True, capture_output=True)
        else:
            junc_dir.symlink_to(junc_target, target_is_directory=True)
        res = recall_trace_reader.recall_traces_snapshot(
            alt_home, {"facts": [], "relations": [], "historical_relations": []},
            self._ctx(prof), verified_channels={"desktop"},
        )
        self.assertEqual(res["status"], "unavailable")
        self.assertEqual(res["reason"], "unsafe_trace_db_path")

    def test_codex_in_db_v2_opaque_edges_and_anchor_target_redaction(self) -> None:
        home, prof = self._setup_home()
        mem_db = home / "astakos_memory" / "astakos_memory.db"
        conn = sqlite3.connect(str(mem_db))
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
            conn.execute("INSERT INTO schema_meta(key, value) VALUES ('schema_version', '3')")
            conn.execute("INSERT INTO schema_meta(key, value) VALUES ('recall_trace_schema_version', '2')")
            # Opaque-only edge entries: NO subject_entity_id, object_entity_id, or predicate in DB!
            opaque_edges = [
                {
                    "rel_id": "r-vortex",
                    "source_fact_id": "f-vortex",
                    "anchor_fact_id": "f-vortex",
                    "target_fact_id": "f-cedar",
                    "direction": "outgoing",
                    "hop_depth": 1,
                    "stage": "structured_1hop",
                    "stages": ["structured_1hop"],
                    "selected": True,
                    "selected_stage": "structured_1hop",
                },
                {
                    "rel_id": "r-nimbus",
                    "source_fact_id": "f-nimbus",
                    "anchor_fact_id": "f-nimbus",
                    "target_fact_id": "f-cedar",
                    "direction": "outgoing",
                    "hop_depth": 1,
                    "stage": "structured_1hop",
                    "stages": ["structured_1hop"],
                    "selected": False,
                    "selected_stage": None,
                },
                {
                    "rel_id": "r-vortex",
                    "source_fact_id": "f-vortex",
                    "anchor_fact_id": "f-vortex",
                    "target_fact_id": "f-hidden",
                    "direction": "outgoing",
                    "hop_depth": 1,
                    "stage": "structured_1hop",
                    "stages": ["structured_1hop"],
                    "selected": False,
                    "selected_stage": None,
                },
            ]
            conn.execute(
                """
                INSERT INTO recall_traces (
                    trace_id, ts_utc, profile_id, owner_user_id, authorized_channel,
                    session_scoped, entry_point, scoring_version, strategies_json,
                    candidates_json, rejections_json, traversed_edges_json,
                    selected_fact_ids_json, hop_1_count, hop_2_count, max_hop,
                    context_inclusion, stage_timings_ms_json, total_latency_ms,
                    redacted_fact_count, payload_bytes
                ) VALUES (?, ?, ?, ?, ?, 0, 'prefetch', 'hybrid_v1', ?, ?, ?, ?, ?, 2, 0, 1, 'prefetch_injected', ?, 12.0, 0, 300)
                """,
                (
                    "rt-v2-vnc",
                    "2026-12-18T12:00:00+00:00",
                    prof,
                    "owner1",
                    "desktop",
                    json.dumps(["dense", "fts5", "hybrid", "structured_1hop"]),
                    json.dumps([]),
                    json.dumps([]),
                    json.dumps(opaque_edges),
                    json.dumps(["f-vortex", "f-cedar"]),
                    json.dumps({"query_prep_ms": 2.0, "dense_fts_ms": 1.0}),
                ),
            )
            conn.commit()
        finally:
            conn.close()

        mem_snap = {
            "facts": [
                {"id": "f-vortex", "entity": "Vortex", "memory_type": "fact", "applicable_channel": "", "effective_status": "active", "content": "Vortex hosted on Cedar."},
                {"id": "f-nimbus", "entity": "Nimbus", "memory_type": "fact", "applicable_channel": "", "effective_status": "active", "content": "Nimbus hosted on Cedar."},
                {"id": "f-cedar", "entity": "Cedar", "memory_type": "fact", "applicable_channel": "", "effective_status": "active", "content": "Cedar SSH 2222."},
            ],
            "relations": [
                {"id": "r-vortex", "source_fact_id": "f-vortex", "subject_entity_id": "vortex", "object_entity_id": "cedar", "subject_name": "Vortex", "object_name": "Cedar", "predicate": "hosted_on", "polarity": "positive", "effective_status": "active"},
                {"id": "r-nimbus", "source_fact_id": "f-nimbus", "subject_entity_id": "nimbus", "object_entity_id": "cedar", "subject_name": "Nimbus", "object_name": "Cedar", "predicate": "hosted_on", "polarity": "positive", "effective_status": "active"},
            ],
            "historical_relations": [],
        }
        snap = recall_trace_reader.recall_traces_snapshot(
            home, mem_snap, self._ctx(prof), verified_channels={"desktop", "telegram"}
        )
        self.assertEqual(snap["status"], "ok")
        self.assertEqual(snap["schema_version"], "2")
        self.assertEqual(snap["trace_storage_bytes"], 300)
        tr = snap["traces"][0]
        # f-hidden target edge MUST be redacted; Vortex->Cedar & Nimbus->Cedar survive
        self.assertEqual(len(tr["traversed_edges"]), 2)
        self.assertEqual(tr["redacted_items_count"], 1)
        by_rel = {e["rel_id"]: e for e in tr["traversed_edges"]}
        self.assertTrue(by_rel["r-vortex"]["selected"])
        self.assertEqual(by_rel["r-vortex"]["subject_name"], "Vortex")
        self.assertEqual(by_rel["r-vortex"]["predicate"], "hosted_on")
        self.assertEqual(by_rel["r-vortex"]["anchor_fact_id"], "f-vortex")
        self.assertEqual(by_rel["r-vortex"]["target_fact_id"], "f-cedar")
        self.assertFalse(by_rel["r-nimbus"]["selected"])
        self.assertEqual(by_rel["r-nimbus"]["subject_name"], "Nimbus")

    def test_codex2_zero_result_metrics_honestly_untracked_not_zero_percent(self) -> None:
        home, prof = self._setup_home()
        db = home / "astakos_memory" / "astakos_memory.db"
        mem_snap = {
            "facts": [
                {"id": "f-live", "entity": "Alpha", "memory_type": "fact", "applicable_channel": "", "effective_status": "active", "content": "Live fact."}
            ],
            "relations": [],
            "historical_relations": [],
        }
        _seed_trace_db(
            db,
            [
                {
                    "trace_id": "rt-live", "ts_utc": "2026-12-18T10:00:00+00:00",
                    "profile_id": prof, "owner_user_id": "owner1", "authorized_channel": "desktop",
                    "candidates": [{"fact_id": "f-live", "rank": 1, "score": 0.8, "dense_score": 0.8, "fts_rank": 0, "exact_id_hits": 0}],
                    "selected_fact_ids": ["f-live"], "context_inclusion": "prefetch_injected", "total_latency_ms": 10.0,
                },
                {
                    "trace_id": "rt-redacted", "ts_utc": "2026-12-18T10:02:00+00:00",
                    "profile_id": prof, "owner_user_id": "owner1", "authorized_channel": "desktop",
                    "candidates": [{"fact_id": "f-gone", "rank": 1, "score": 0.8, "dense_score": 0.8, "fts_rank": 0, "exact_id_hits": 0}],
                    "selected_fact_ids": ["f-gone"], "context_inclusion": "prefetch_injected", "total_latency_ms": 12.0,
                },
            ],
        )
        snap = recall_trace_reader.recall_traces_snapshot(
            home, mem_snap, self._ctx(prof), verified_channels={"desktop", "telegram"}
        )
        qd = snap["quality_dashboard"]
        self.assertEqual(qd["zero_result_tracking"], "untracked_non_empty_only")
        self.assertIsNone(qd["zero_result_count"])
        self.assertIsNone(qd["zero_result_denominator"])
        self.assertIsNone(qd["zero_result_rate"])
        self.assertEqual(qd["redacted_selection_count"], 1)
        summary = recall_trace_reader.safe_check_summary(snap)
        self.assertEqual(summary["zero_result_tracking"], "untracked_non_empty_only")
        self.assertIsNone(summary["zero_result_count"])

    def test_codex3_seven_branch_selected_path_and_post_rollback_unavailable(self) -> None:
        from astakos_memory import AstakosMemoryProvider
        from astakos_memory.embedder import HashEmbedder
        from astakos_memory.gates import select_bounded_facts
        from astakos_memory.recall_trace import MAX_EDGES, RecallTraceCollector, rollback_recall_tracing

        home, prof = self._setup_home()
        data_dir = home / "astakos_memory"
        data_dir.mkdir(parents=True, exist_ok=True)
        (data_dir / "config.json").write_text(json.dumps({"recall_tracing_enabled": True}), encoding="utf-8")

        prov = AstakosMemoryProvider()
        prov.initialize(
            session_id="sess1",
            hermes_home=str(home),
            platform="desktop",
            gateway_session_key="agent:main:desktop:dm:owner1",
            user_id="owner1",
            embedder=HashEmbedder(),
            recall_tracing_enabled=True,
        )
        try:
            store = prov._store
            ctx = prov._ctx
            rels = [
                {"predicate": "hosted_on", "object": f"Mid{i}", "confidence": 0.95 if i < 6 else 0.70}
                for i in range(7)
            ]
            f_vortex = store.add_fact(
                "Project Vortex routes across Mid0, Mid1, Mid2, Mid3, Mid4, Mid5, and Mid6.",
                entity="Vortex",
                ctx=ctx,
                relationships=rels,
            )
            for i in range(6):
                store.add_fact(
                    f"Mid{i} routes to Leaf{i}.",
                    entity=f"Mid{i}",
                    ctx=ctx,
                    relationships=[{"predicate": "uses", "object": f"Leaf{i}", "confidence": 0.95}],
                )
                store.add_fact(f"Leaf{i} status note A.", entity=f"Leaf{i}", attribute="status_a", ctx=ctx)
                store.add_fact(f"Leaf{i} status note B.", entity=f"Leaf{i}", attribute="status_b", ctx=ctx)
            store.add_fact(
                "Mid6 routes to Cedar.",
                entity="Mid6",
                ctx=ctx,
                relationships=[{"predicate": "uses", "object": "Cedar", "confidence": 0.70}],
            )
            f_cedar = store.add_fact("Cedar SSH port is 2222.", entity="Cedar", attribute="port", ctx=ctx)

            query = "What SSH port is used for project Vortex?"
            direct_cands = [
                {**store._active_fact_by_id(f_vortex["id"], ctx), "dense_score": 0.65, "fts_rank": 0, "exact_id_hits": 0, "score": 0.72}
            ]
            coll = RecallTraceCollector(
                profile_id=ctx.profile_id, owner_user_id=ctx.user_id, authorized_channel="desktop", entry_point="prefetch"
            )
            paths = store.expand_bounded_relationships(
                query, direct_cands, ctx=ctx, anchor_ids=[f_vortex["id"]], hops=2, trace_collector=coll
            )
            ents, alias_map = store.active_entities_and_aliases(ctx=ctx)
            chosen = select_bounded_facts(
                query, paths, ctx=ctx, extra_entities=ents, alias_map=alias_map,
                limit=5, abstain_on_ambiguity=True, trace_collector=coll, trace_stage="bounded_2hop",
            )
            self.assertTrue(chosen)
            coll.set_selected([f["id"] for f in chosen])
            coll.set_context_inclusion("prefetch_injected")
            store.mark_recalled([f["id"] for f in chosen], ctx=ctx, trace_collector=coll, trace_total_latency_ms=5.0)

            mem_facts = [
                {"id": f["id"], "entity": f["entity"], "memory_type": f["memory_type"], "applicable_channel": "", "effective_status": "active", "content": f["content"]}
                for f in store.list_active(ctx=ctx)
            ]
            c = sqlite3.connect(str(data_dir / "astakos_memory.db"))
            c.row_factory = sqlite3.Row
            try:
                rels_rows = c.execute(
                    "SELECT id, source_fact_id, subject_entity_id, object_entity_id, predicate, polarity FROM entity_relationships WHERE status='active'"
                ).fetchall()
            finally:
                c.close()
            mem_snap = {
                "facts": mem_facts,
                "relations": [
                    {
                        "id": r["id"],
                        "source_fact_id": r["source_fact_id"],
                        "subject_entity_id": r["subject_entity_id"],
                        "object_entity_id": r["object_entity_id"],
                        "subject_name": r["subject_entity_id"],
                        "object_name": r["object_entity_id"],
                        "predicate": r["predicate"],
                        "polarity": r["polarity"],
                        "effective_status": "active",
                    }
                    for r in rels_rows
                ],
                "historical_relations": [],
            }
        finally:
            prov.shutdown()

        # Verify Explorer displays winning Vortex->Mid6->Cedar selected edges
        snap_ok = recall_trace_reader.recall_traces_snapshot(
            home, mem_snap, self._ctx(prof), verified_channels={"desktop", "telegram"}
        )
        self.assertEqual(snap_ok["status"], "ok")
        tr = snap_ok["traces"][0]
        self.assertLessEqual(len(tr["traversed_edges"]), MAX_EDGES)
        sel_edges = [e for e in tr["traversed_edges"] if e["selected"]]
        self.assertEqual(len(sel_edges), 2)
        self.assertTrue(any(e["target_fact_id"] == f_cedar["id"] for e in sel_edges))

        # After quiesced rollback -> Explorer cleanly reports unavailable
        rollback_recall_tracing(home)
        snap_after = recall_trace_reader.recall_traces_snapshot(
            home, mem_snap, self._ctx(prof), verified_channels={"desktop", "telegram"}
        )
        self.assertEqual(snap_after["status"], "unavailable")
        self.assertEqual(snap_after["reason"], "recall_traces_table_missing")

    def test_codex6_sqlite_snapshot_authz_states_and_cli_instructions(self) -> None:
        from astakos_memory import AstakosMemoryProvider
        from astakos_memory.embedder import HashEmbedder
        from astakos_memory.recall_trace import (
            disable_recall_tracing,
            enable_recall_tracing,
            rollback_recall_tracing,
        )

        home, prof = self._setup_home()
        data_dir = home / "astakos_memory"
        data_dir.mkdir(parents=True, exist_ok=True)
        # Misleading stale config.json with recall_tracing_enabled=True MUST be ignored by Explorer
        (data_dir / "config.json").write_text(json.dumps({"recall_tracing_enabled": True}), encoding="utf-8")

        # 1. Seed DB without SQLite authorization (authz unset)
        prov = AstakosMemoryProvider()
        prov.initialize(
            session_id="sess-c6",
            hermes_home=str(home),
            platform="desktop",
            gateway_session_key="agent:main:desktop:dm:local-owner",
            user_id="local-owner",
            embedder=HashEmbedder(),
        )
        prov.on_turn_start(1, "seed", session_id="sess-c6", author_id="local-owner")
        tctx = prov._turn_ctx(session_id="sess-c6", author_id="local-owner")
        f = prov._store.add_fact("SnapshotAuthz target node alpha.", entity="SnapshotAuthz", ctx=tctx)
        prov.shutdown()

        mem_snap = {
            "facts": [
                {
                    "id": f["id"],
                    "entity": "SnapshotAuthz",
                    "memory_type": "fact",
                    "applicable_channel": "",
                    "effective_status": "active",
                    "content": "SnapshotAuthz target node alpha.",
                }
            ],
            "relations": [],
            "historical_relations": [],
        }

        s_disabled = recall_trace_reader.recall_traces_snapshot(
            home, mem_snap, self._ctx(prof), verified_channels={"desktop", "telegram"}
        )
        self.assertEqual(s_disabled["status"], "unavailable")
        self.assertEqual(s_disabled["reason"], "recall_traces_table_missing")
        self.assertIs(s_disabled["tracing_authorized"], False)
        self.assertEqual(s_disabled["tracing_state"], "disabled")

        # 2. Explicitly authorize in SQLite before first non-empty recall (no recall_traces table yet)
        enable_recall_tracing(home)
        s_awaiting = recall_trace_reader.recall_traces_snapshot(
            home, mem_snap, self._ctx(prof), verified_channels={"desktop", "telegram"}
        )
        self.assertEqual(s_awaiting["status"], "unavailable")
        self.assertEqual(s_awaiting["reason"], "awaiting_first_trace")
        self.assertIs(s_awaiting["tracing_authorized"], True)
        self.assertEqual(s_awaiting["tracing_state"], "enabled_awaiting_first_trace")

        # 3. Run one non-empty recall creating recall_traces with 1 row while authorized
        prov2 = AstakosMemoryProvider()
        prov2.initialize(
            session_id="sess-c6-2",
            hermes_home=str(home),
            platform="desktop",
            gateway_session_key="agent:main:desktop:dm:local-owner",
            user_id="local-owner",
            embedder=HashEmbedder(),
        )
        try:
            prov2.on_turn_start(2, "What is the SnapshotAuthz target?", session_id="sess-c6-2", author_id="local-owner")
            self.assertIn("snapshotauthz", prov2.prefetch("What is the SnapshotAuthz target?", session_id="sess-c6-2").lower())
        finally:
            prov2.shutdown()

        s_active = recall_trace_reader.recall_traces_snapshot(
            home, mem_snap, self._ctx(prof), verified_channels={"desktop", "telegram"}
        )
        self.assertEqual(s_active["status"], "ok")
        self.assertIs(s_active["tracing_authorized"], True)
        self.assertEqual(s_active["tracing_state"], "enabled_with_traces")
        self.assertEqual(len(s_active["traces"]), 1)

        # 4. Disable authorization without dropping historical table
        disable_recall_tracing(home)
        s_dis_hist = recall_trace_reader.recall_traces_snapshot(
            home, mem_snap, self._ctx(prof), verified_channels={"desktop", "telegram"}
        )
        self.assertEqual(s_dis_hist["status"], "ok")
        self.assertIs(s_dis_hist["tracing_authorized"], False)
        self.assertEqual(s_dis_hist["tracing_state"], "disabled_with_traces")
        self.assertEqual(len(s_dis_hist["traces"]), 1)

        # 5. Rollback removes table & stays disabled
        rollback_recall_tracing(home)
        s_after_rb = recall_trace_reader.recall_traces_snapshot(
            home, mem_snap, self._ctx(prof), verified_channels={"desktop", "telegram"}
        )
        self.assertEqual(s_after_rb["status"], "unavailable")
        self.assertEqual(s_after_rb["reason"], "recall_traces_table_missing")
        self.assertIs(s_after_rb["tracing_authorized"], False)
        self.assertEqual(s_after_rb["tracing_state"], "disabled")

        # 6. Static UI verification: supported CLI commands present, no config.json opt-in instructions
        index_html = (ROOT / "static" / "index.html").read_text(encoding="utf-8")
        app_js = (ROOT / "static" / "app.js").read_text(encoding="utf-8")
        for text in (index_html, app_js):
            self.assertNotIn('"recall_tracing_enabled"', text)
            self.assertNotIn("recall_tracing_enabled: false", text)
            self.assertNotIn("στο config.json", text)
        self.assertIn("--enable-recall-tracing", index_html + app_js)
        self.assertIn("--disable-recall-tracing", index_html + app_js)
        self.assertIn("--rollback-recall-tracing", index_html + app_js)


if __name__ == "__main__":
    unittest.main()
