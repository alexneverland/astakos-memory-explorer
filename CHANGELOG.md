# Changelog — Astakos Explorer

## Phase 4 — Recall Trace Inspector & Memory Quality Dashboard (`feat/phase4-recall-trace-inspector`)

### Added
- **Read-only recall trace reader (`recall_trace_reader.py`)**: Reads the optional auxiliary `recall_traces` table directly inside `$HERMES_HOME/astakos_memory/astakos_memory.db` (`recall_trace_schema_version = '2'`, keeping primary `schema_version == '3'`) inside the exact same read-only `BEGIN` snapshot as Memory facts and relationships (also supports standalone `?mode=ro`, `PRAGMA query_only=ON`, `PRAGMA trusted_schema=OFF`). Returns honest `unavailable` state (`recall_traces_table_missing`) when absent, unreadable, or unsupported.
- **Live re-authorization & fail-closed redaction**: Enforces owner/profile/verified-channel isolation and resolves all readable entity names and predicates strictly at read time from live authorized `entity_relationships` rows (never from stored edge JSON). Redacts any edge whose `rel_id`, `source_fact_id`, `anchor_fact_id`, or `target_fact_id` is forgotten, retired, or unauthorized.
- **UI tab «Ανακλήσεις Μνήμης» (`static/index.html`, `static/style.css`, `static/app.js`)**:
  - Header status pill (`#trace-pill`) and honest opt-in unavailable banner when `recall_traces` table is absent.
  - **Πίνακας Ποιότητας Μνήμης (Memory Quality Dashboard)**: sample size, observation period, recall frequency/day, zero-result count/rate, candidate-to-selection ratio, median & p95 latency, 1-hop/2-hop usage, strategy distribution, filtering reasons, relationship outcomes, `trace_storage_bytes`, and explicit disclaimer that retrieval metrics do not prove factual accuracy or internal LLM usage.
  - Multi-facet filters (channel, retrieval method, Athens date, hop count, latency bucket, selected vs zero-result vs redacted selection).
  - Expandable per-stage retrieval pipeline visualization, raw score table with documented meanings (no fabricated percentages), rejection codes, and traversed edges with source, anchor, and target fact navigation links.
  - **Observed-path Knowledge Graph highlighting**: Clicking «Προβολή στον Γράφο (Παρατηρημένη Διαδρομή)» highlights strictly the authorized traversed edges (1-hop vs 2-hop, direction, starting entity) with exact selected vs rejected path attribution, clearly separated from manual graph exploration.
  - Isolated synthetic demo `recall_traces` (schema v2, never mixed with live data).
- **Fixed (Zero-result honesty)**: Because zero-result recalls are no longer persisted (to avoid extra write transactions outside `mark_recalled()`), `recall_trace_reader.py` reports `zero_result_tracking: "untracked_non_empty_only"` and `zero_result_count` / `zero_result_denominator` / `zero_result_rate` as `None` (never `0` / `0%`). Removed the misleading `zero_result` filter option and updated the KPI card and synthetic demo snapshot accordingly.
- **Fixed (SQLite-authoritative snapshot state & CLI instructions)**: Removed `_read_tracing_config_flag()` from `recall_trace_reader.py`; Explorer now reads `schema_meta('recall_trace_authorized')` inside the exact same read-only `BEGIN` snapshot as `recall_traces`. Exposes `tracing_authorized` and `tracing_state` distinguishing `disabled`, `enabled_awaiting_first_trace` (`reason: "awaiting_first_trace"`), `enabled_with_traces`, and `disabled_with_traces`. Replaced `config.json` opt-in text in `static/index.html` and `static/app.js` with supported Memory CLI commands (`--enable-recall-tracing`, `--disable-recall-tracing`, `--rollback-recall-tracing`).
- **Tests (`tests/test_phase4_recall_traces.py`)**: 11 regressions including round-6 end-to-end verification of `disabled` (ignoring stale `config.json`), `enabled_awaiting_first_trace`, `enabled_with_traces`, `disabled_with_traces`, post-rollback `disabled`, and static CLI instruction checks.

### Fixed (Phase 4 Audit & Codex Controls)
- `recall_trace_reader.py`: Migrated from separate `recall_traces.db` (v1) to optional in-DB `recall_traces` table (v2) inside `astakos_memory.db` (single-snapshot consistency); resolves entity/predicate labels strictly from live `auth_rels`; redacts edges if `anchor_fact_id` or `target_fact_id` is missing/unauthorized; deduplicates by `(rel_id, hop_depth, anchor_fact_id, target_fact_id)`; exposes `trace_storage_bytes`; rejects symlinked/reparse-point paths; separates `truncated` from `foreign_owner_rows`; clears `context_inclusion` and sets `selection_redacted=True` when selections are redacted; computes `zero_result_rate` over `sample_size - redacted_selection_count`.
- `static/index.html`, `static/style.css`, `static/app.js`: Updated unavailable/schema messages for in-DB v2 `recall_traces`, added `trace_storage_bytes` metadata and anchor/target links on traversed edge cards, added `redacted_selection` filter & banner, reset graph filters & auto-enabled `showHistorical` on observed traces, visually distinguished explored-but-rejected edges from selected paths, and prevented SVG label overlaps.

### Changed
- `server.py`: Passes the open read-only `astakos_memory.db` `BEGIN` snapshot connection from `snapshot()` into `recall_trace_reader.recall_traces_snapshot()` for single-snapshot consistency; includes `trace_storage_bytes` in `--check`.
- `README.md`: Documented Phase 4 in-DB v2 inspector, privacy/redaction guarantees, limitations, and rollback procedure.

## Phase 3 — Live Memory Activity & Owner-wide Visibility (`feat/phase3-live-memory-activity`)

### Added
- **Owner-wide inspection scope (`server.py`, `bridge_reader.py`)**:
  - `OwnerInspectionScope` & αυστηρή επικύρωση του `owner-links.json` (`load_owner_inspection_scope`).
  - Προσθήκη επαληθευμένων καναλιών του ίδιου ιδιοκτήτη (`desktop`, `telegram`, `whatsapp`) με σύνθεση `authz.sql_read_filter` (`session_id=""`) + parameterised `applicable_channel` allowlist + Python επανέλεγχο.
  - Απομόνωση ξένων ιδιοκτητών, άλλων προφίλ, `session`, μη επαληθευμένων καναλιών, περιεχομένου `forgotten` και fail-closed source redaction.
  - Διατήρηση συμβατότητας της channel-neutral `snapshot()` και `bridge_snapshot(..., verified_channels=None)`.
- **Ζωντανή Δραστηριότητα & Επιθεωρητής Ανάκλησης (`static/index.html`, `static/style.css`, `static/app.js`, `server.py`)**:
  - Ενοποιημένη ροή `live_activity` (έως 300 συμβάντα με ντετερμινιστικά `uid`) από `curator_log`, `entity_relationships`, `curator_metrics`, Bridge `candidate_cases`, `followup_events`, `delivery_attempts` και `delivery_receipt_evidence`.
  - Διάκριση `Ιστορικό` vs `ΝΕΟ`, incremental prepend στο polling χωρίς διπλοεγγραφές, tab counter badge και ζωντανή ένδειξη κατάστασης σύνδεσης (`conn-pill`).
  - `recall_telemetry`: πραγματικά `facts.recall_count`, `facts.last_recalled_at`, `recalled_1_hop`/`2_hop` και ρητή λίστα `unavailable_fields` (χωρίς επινοημένα scores/paths).
- **Αναβαθμισμένος Γράφος Γνώσης**: `historical_relations`, toggle ιστορικών/ληγμένων, φίλτρο καναλιού, εισερχόμενες/εξερχόμενες σχέσεις, χειροκίνητη εξερεύνηση **1-hop / 2-hop** με επισήμανση διαδρομής και ειλικρινή διάκριση από το agent recall.
- **Έλεγχος Ποιότητας Σχέσεων**: πραγματικά `relationship:*` metrics από `store.py`, ποσοστά μόνο με συμβατό παρονομαστή (`proposed > 0`) και ημερήσια ιστορική τάση (`relationship_daily_trends`).
- **Φίλτρα καναλιού scope** σε Μνήμες, Γράφο, Bridge Monitor και Ζωντανή Δραστηριότητα.
- **Tests (`tests/test_explorer.py`)**: owner-wide scope/fail-closed checks, unverified `whatsapp` denial, forgotten Telegram source redaction, historical/negated graph edges, zero-`proposed` rates, daily trends, unique UIDs across polls και performance benchmark (`1,000 facts / 300 rels / 500 mem_logs / 300 metrics / 100 followups / 500 br_events` — `826.2 ms`).

### Changed
- `server.py --check`: προσθήκη `verified_channels`, `fact_channels`, `relationship_quality_summary`, `recall_summary`, `live_activity_count` και Bridge `channels`.
- `README.md`: τεκμηρίωση Φάσης 3 και περιορισμών τηλεμετρίας schema v3.

## Phase 2 — Bridge Monitor (`feat/phase2-bridge-monitor`)

### Added
- `bridge_reader.py`: Αυτόνομος, αυστηρά read-only αναγνώστης για **Astakos Follow-up Bridge schema v6** (`?mode=ro`, `PRAGMA query_only=ON`, `PRAGMA trusted_schema=OFF`, `PRAGMA quick_check`).
  - Ακριβής μετατροπή ώρας σε `Europe/Athens` με ενσωματωμένο fallback EU DST για Windows Python χωρίς `tzdata`.
  - Fail-closed εξουσιοδότηση ανά `profile_id`, `owner_user_id`, `visibility` (`global`/`user_private`) και `applicable_channel` (μόνο channel-neutral).
  - Fail-closed απόκρυψη τίτλου, σύνοψης και μεταδεδομένων όταν η δεσμευμένη πηγή μνήμης λείπει, είναι `forgotten` ή εκτός εξουσιοδότησης.
  - Αυστηρή παράλειψη `target_recipient`, `reservation_token`, `bridge_m5_grant`, `recipient`, raw `kv` tokens, prompts και raw cron tracebacks.
  - Κατηγοριοποίηση αποστολών σε `confirmed` (μόνο με έγκυρο `message_id`), `attempted_unconfirmed`, `uncertain_unconfirmed`, `refused` και `failed`.
  - Ανάγνωση read-only λειτουργίας (`m6_live`/`m5_policy`/`m4_review` hash verification χωρίς έκθεση μυστικών) και μεταδεδομένων cron (`cron/jobs.json` + `cron/executions.db`).
  - Υποστήριξη `shared_owner_channels_requires_include_unscoped` warning και detection εκκρεμούς `restore_divergence`.
- **UI Phase 2 (`static/index.html`, `static/style.css`, `static/app.js`)**:
  - Νέα καρτέλα **Bridge Monitor** με σύνοψη mode/cron, KPI grid, επερχόμενες ενέργειες, φίλτρα, fail-closed redaction notice, lineage (`previous_version`, `split_candidate`, `merged_source`, `dependency`, `revision_changed`, `superseded`) και διαδραστικό κύκλο ζωής **9 σταδίων** με φιλτράρισμα ιστορικού ανά στάδιο.
  - Νέα καρτέλα **Χρονολόγιο Bridge** (`followup_events` + `delivery_attempts` + `delivery_receipt_evidence`) σε `Europe/Athens` με φίλτρα κατηγορίας, τύπου, υπόθεσης, σοβαρότητας και σειράς.
  - Ενοποίηση σύνοψης Bridge στην **Επισκόπηση** και αμφίδρομοι σύνδεσμοι **Μνήμες ↔ Bridge Monitor**.
  - Επέκταση καρτέλας **Διαγνωστικά** με 5 νέες κάρτες Bridge (Υποψήφιοι, Απορρίψεις/Holds, Συμφιλίωση, Αποστολές & Review Telemetry, Υγεία Βάσεων & Φρεσκάδα).
  - Επέκταση **Συνθετικής Επίδειξης** με φανταστικά παραδείγματα Bridge (χωρίς ανάμειξη με παραγωγικά δεδομένα).
- `tests/test_explorer.py`: 6 νέες συνθετικές regression δοκιμές Phase 2 (authorization/redaction/lineage/delivery/secret stripping, `Europe/Athens` DST transitions, unavailable Bridge degradation, empty Bridge telemetry vs zero, pilot/exhausted/shadow modes, static DOM/CSP safety check).

### Changed
- `server.py`: Προσθήκη `display_timezone: "Europe/Athens"` και ανεξάρτητου `bridge` snapshot στο `home_snapshot()` και ασφαλών συγκεντρωτικών μετρήσεων Bridge στο `--check` (διατηρώντας τη συνάρτηση `snapshot()` συμβατή με τη Φάση 1).
- `static/app.js`: Ενημέρωση μορφοποίησης ημερομηνιών σε `Intl.DateTimeFormat("el-GR", { timeZone: "Europe/Athens", ... })`.
- `README.md`: Πλήρης τεκμηρίωση Φάσης 1 & Φάσης 2.

### Fixed
- Διορθώθηκε recursion σφάλμα στο `_EuropeAthensFallback.utcoffset` (υλοποίηση βάσει `fromutc()` και local wall-clock DST ελέγχου).
- Διορθώθηκε οπτική υπερχείλιση (overlap) μεγάλων badges/pills στο desktop `Χρονολόγιο Bridge` (`.bt-row`) και ευθυγράμμιση κειμένου λειτουργίας στην κάρτα σύνοψης Bridge της Επισκόπησης.

## Phase 1 — Astakos Memory Explorer (`88284b6`)
- Αρχική αυτόνομη, τοπική, read-only εφαρμογή για **Astakos Memory schema v3** με Bearer token authentication στο `127.0.0.1:8766`, αυστηρό CSP, Επισκόπηση, Περιηγητή Μνημών, Διαδραστικό Γράφο Γνώσης, Χρονολόγιο `curator_log`, Διαγνωστικά curator/σχέσεων και Συνθετική Επίδειξη.
