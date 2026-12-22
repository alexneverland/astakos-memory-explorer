# Changelog — Astakos Explorer

## [Unreleased]

- **Bridge operational state buckets (`bridge_reader.py`, `static/index.html`, `static/app.js`)**:
  - Add mutually exclusive read-only `operational_buckets` (`actionable_scheduled`, `awaiting_outcome_exhausted`, `uncertain_review`, `held_or_blocked`, `expired_or_archived`, `completed`, `cancelled`) to snapshots, `safe_check_summary`, Overview Bridge summary, Bridge Monitor KPIs, filters, and item/detail badges.
  - Restrict `upcoming_actions` strictly to `actionable_scheduled` items (excluding `uncertain_sent`, exhausted-budget `sends_count >= max_sends`, restore holds, and policy-expired rows).
  - Categorize `EVENT_POLICY_EXPIRED` and `STALE_INACTIVITY_EXPIRED` under `reconciliation`, add safe detail scalars (`event_policy_expiry`, `inactivity_days`, `cleanup_tier`, `predecessor_followup_id`, `prior_lifetime_sends`), and format `event_policy_expiry` in `Europe/Athens`.
  - **Codex review hardening**: Align `_classify_operational_bucket()` (and JS fallback/badges) with `SendGate.evaluate_followup()` boundaries — past `bound_valid_until_utc`, past `deadline_utc` (respecting `deadline_no_reply` + `send_on_deadline_passed`), malformed or past `event_policy_expiry`, future `bound_valid_from_utc`, `restore_divergence`, and `'uncertain'` delivery attempt rows. Expose `pending_expiry_reconcile` for open items awaiting reconciler expiry.
  - **SendGate timestamp & lifetime-ceiling parity**: Add strict `_parse_aware_utc_dt()` matching `SendGate` verbatim so offsetless `event_policy_expiry` timestamps fail closed as `expired_or_archived` (never `actionable_scheduled` or `upcoming_actions`). Add read-only `_cumulative_lifetime_sends_ro()` (`LIFETIME_MAX_SENDS = 10`) counting committed sends plus `'claimed'`/`'uncertain'` attempts across generations so legacy rows over the ceiling classify as `awaiting_outcome_exhausted`.
  - **Unified lifetime accounting parity**: Replace `_cumulative_lifetime_sends_ro()` with `_lifetime_delivery_account_ro(conn, fu)` matching `BridgeStore._lifetime_delivery_account_tx()` directly over read-only SQLite (including legacy ancestor `dedup_key` traversal, `'claimed'`/`'uncertain'` reservations, and fail-closed `lineage_complete=False` on missing predecessors, corrupt `condition_json`, or cap truncation). Expose `lifetime_sends_used`, `lifetime_committed_sends`, `lifetime_reserved_attempts`, and `lifetime_lineage_complete`.
  - **Legacy `origin/main` receipt accounting parity**: Add read-only `_verified_legacy_settled_uncertain_attempts_ro()` matching `BridgeStore._verified_legacy_settled_uncertain_attempts_tx()` so raw `origin/main` Bridge databases opened before Bridge startup do not double-count verified settled legacy `'uncertain'` attempts or misclassify them as `uncertain_review`, while keeping unresolved and ambiguous multi-`'uncertain'` attempts reserved and failing closed.

## 1.0.0-rc.1 - 2026-12-19

First public release candidate covering Phases 1-4.

- Local read-only Memory explorer, knowledge graph, relationship diagnostics and Bridge monitoring.
- Verified owner-wide activity and channel filtering, with session/forgotten/unauthorized content excluded.
- Optional recall trace inspector, per-stage pipeline, observed graph paths and bounded quality metrics; no claim of factual accuracy or internal LLM use.
- SQLite snapshot-consistent authorization and availability: disabled, awaiting first trace, enabled with traces, disabled with historical traces.
- Trace references are re-authorized and readable labels resolved at read time. Zero-result metrics are explicitly untracked.
- Require an authorized, visible non-forgotten source before exposing relationship labels. Reconcile rendered activity and new-event badges against every fresh snapshot, including removals and edits.
- Setup instructions, MIT license, configurable paired Memory test path and machine-independent public history.
- Independently reviewed with Memory v0.2.0-rc.3 and Bridge v0.1.0-rc.1: 631 integrated tests passed across the three projects. Release candidate; production observation pending.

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
