"""Astakos Memory Explorer — local, read-only companion (schema 3)."""
from __future__ import annotations
import argparse
from datetime import datetime, timezone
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

ROOT = Path(__file__).resolve().parent
DEFAULT_HOME = Path(os.environ.get("LOCALAPPDATA", str(Path.home()))) / "hermes"
LIMIT = 3000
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

def load_scope(home):
    # A standalone application is NOT an attested Hermes channel or session.
    # Resolve only the configured single local owner. No owner guesses.
    path = home / "astakos_memory" / "owner-links.json"
    links = json.loads(path.read_text(encoding="utf-8-sig"))
    desktop = links.get("desktop")
    if not isinstance(desktop, dict) or len(desktop) != 1:
        raise ValueError("A single configured desktop owner is required.")
    owner = next(iter(desktop.values()))
    if not isinstance(owner, str) or not owner.strip():
        raise ValueError("Missing linked owner.")
    policy = runpy.run_path(str(home / "plugins" / "astakos-memory" / "authz.py"))
    ctx = policy["AccessContext"](
        profile_id=policy["canonical_profile_id"](home),
        user_id=owner, verified_channel=None, session_id="")
    return policy, ctx

def snapshot(db, policy, ctx, now=None):
    if not ctx.profile_id or not ctx.user_id:
        raise ValueError("Missing local owner scope.")
    start = time.perf_counter()
    now = now or datetime.now(timezone.utc).isoformat()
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
        where, args = policy["sql_retrieval_filter"](ctx, alias="f")
        statuses = {}
        for row in conn.execute(
            f"SELECT status,valid_from,valid_until FROM facts f WHERE {where}", args):
            status = effective(row, now)
            statuses[status] = statuses.get(status, 0) + 1
        fields = ("id,entity_id,entity,attribute,domain,memory_type,slot_key,"
                  "content,verification_state,confidence,importance,status,revision,"
                  "valid_from,valid_until,created_at,updated_at,origin_channel,"
                  "provenance_source,recall_count,last_recalled_at,superseded_by")
        facts = []
        for row in conn.execute(
            f"SELECT {fields} FROM facts f WHERE ({where}) "
            "AND status IN ('active','superseded','archived') "
            "ORDER BY updated_at DESC,id LIMIT ?", (*args, LIMIT + 1)):
            item = dict(row)
            item["effective_status"] = effective(item, now)
            facts.append(item)
        truncated = len(facts) > LIMIT
        facts = facts[:LIMIT]
        visible = {f["id"] for f in facts}
        for f in facts:
            if f["superseded_by"] not in visible:
                f["superseded_by"] = None
        rel_where, rel_args = policy["sql_retrieval_filter"](ctx, alias="r")
        relationship_statuses: dict[str, int] = {}
        for row in conn.execute(
            f"SELECT status,valid_from,valid_until FROM entity_relationships r WHERE {rel_where}",
            rel_args,
        ):
            rstatus = effective(row, now)
            relationship_statuses[rstatus] = relationship_statuses.get(rstatus, 0) + 1
        edges = []
        active_ids = {f["id"] for f in facts if f["effective_status"] == "active"}
        rows = conn.execute(
            f"SELECT r.* FROM entity_relationships r JOIN facts f ON f.id=r.source_fact_id "
            f"WHERE ({rel_where}) AND ({where}) AND r.status='active' AND f.status='active' "
            "ORDER BY r.updated_at DESC LIMIT ?", (*rel_args, *args, LIMIT + 1))
        relationships_truncated = False
        for index, row in enumerate(rows):
            if index >= LIMIT:
                relationships_truncated = True
                break
            rel = dict(row)
            if rel["source_fact_id"] not in active_ids or not current(rel["valid_from"], rel["valid_until"], now):
                continue
            # Preserve polarity in the visualization; never infer or persist edges.
            edges.append({k: rel[k] for k in (
                "id", "subject_entity_id", "subject_name", "predicate", "object_entity_id",
                "object_name", "polarity", "confidence", "source_fact_id",
                "valid_from", "valid_until")})
        # Audit records without a readable target may include private content.
        # Only expose timestamp/action/source for authorized, displayed targets.
        events = []
        for row in conn.execute(
            f"SELECT l.id,l.ts,l.action,l.target_id,l.source FROM curator_log l "
            f"JOIN facts f ON f.id=l.target_id WHERE l.profile_id=? AND ({where}) "
            "ORDER BY l.id DESC LIMIT 200", (ctx.profile_id, *args)):
            item = dict(row)
            if item["target_id"] in visible:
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
        return {
            "schema": 3,
            "scope": "Local linked owner • channel-neutral only",
            "as_of": now,
            "statuses": statuses,
            "facts": facts,
            "relations": edges,
            "events": events,
            "metrics": metrics,
            "relationship_outcomes": relationship_outcomes,
            "relationship_statuses": relationship_statuses,
            "truncated": truncated,
            "relationships_truncated": relationships_truncated,
            "duration_ms": round((time.perf_counter() - start) * 1000, 1),
        }
    finally:
        conn.close()

def home_snapshot(home, now=None):
    policy, ctx = load_scope(home)
    mem_snap = snapshot(home / "astakos_memory" / "astakos_memory.db", policy, ctx, now=now)
    mem_snap["display_timezone"] = "Europe/Athens"
    mem_snap["bridge"] = bridge_reader.bridge_snapshot(home, mem_snap, policy, ctx, now=mem_snap["as_of"])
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
        print(json.dumps({
            **{
                k: result[k]
                for k in ("schema", "scope", "display_timezone", "statuses", "relationship_statuses", "relationship_outcomes", "duration_ms")
            },
            "bridge": bridge_reader.safe_check_summary(result.get("bridge") or {}),
        }, ensure_ascii=False))
        print("Visible records:", len(result["facts"]), "Explicit relations:", len(result["relations"]),
              "Authorized history events:", len(result["events"]))
        br = result.get("bridge") or {}
        if br.get("status") == "ok":
            print("Bridge followups:", len(br["followups"]), "Attempts:", len(br["attempts"]),
                  "Receipt evidence:", len(br["receipt_evidence"]), "Bridge events:", len(br["events"]))
        else:
            print("Bridge unavailable:", br.get("reason"))
        return
    serve(args.home, args.port, args.open)

if __name__ == "__main__":
    main()
