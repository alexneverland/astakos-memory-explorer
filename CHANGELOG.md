# Changelog — Astakos Explorer

## [Unreleased]

## 1.0.0-rc.7 - 2027-01-02

- Replace hardcoded Bridge release-version allowlist checks in `bridge_reader.py` with explicit, versioned capability-based compatibility negotiation validating the installed Bridge plugin's sibling `astakos_capabilities.json` (`contract_version: 1`, `capabilities.authoritative_policy_status.version: 1`, `schema: {bridge_db: 6, memory_db: 3}`, `readonly_safe: true`) ([PR #10](https://github.com/alexneverland/astakos-memory-explorer/pull/10)).
- Retain the bounded legacy release-version allowlist (`rc.8`–`rc.12`) strictly when `astakos_capabilities.json` is genuinely absent. When the manifest is present, malformed, oversized, deeply nested, symlinked, or incompatible, fail closed as `unknown` (`bridge_policy_unsupported` / `bridge_policy_unavailable`) with zero fallback to the legacy allowlist.
- Bound capability manifest reads (`fh.read(_MAX_CAPABILITIES_BYTES + 1)`), catch `RecursionError` alongside `(UnicodeDecodeError, ValueError)`, validate contracts before importing the Bridge package, and cache imported Bridge modules under a capability-hashed `sys.modules` key.
- Pair with Astakos Memory `v0.2.0-rc.25` (CI pinned to `c9502657f1ca367c8bbf398279baf997a8e54363`) and Astakos Follow-up Bridge `v0.1.0-rc.13` (CI pinned to `096a679e73255749d69bb9ded766d7ab7d1bfb79`; `rc.8`–`rc.12` and legacy fixtures retained).

## 1.0.0-rc.6 - 2027-01-01

- Add Bridge `0.1.0-rc.12` to `_SUPPORTED_BRIDGE_POLICY` in `bridge_reader.py` so Bridge Monitor and Diagnostics evaluate live continuous consent and `automatic_adaptive_outcome_checkin` using the installed Bridge `v0.1.0-rc.12` policy while preserving the `unknown` (`bridge_policy_unsupported`) fallback for unsupported versions.
- Pair with Astakos Memory `v0.2.0-rc.24` (schema 3) and Astakos Follow-up Bridge `v0.1.0-rc.12` (schema 6; read-only, no token or hash exposure).
- Future improvement documented (not implemented yet): explicit capability-based compatibility negotiation between Memory, Bridge, and Explorer so compatible Bridge releases do not repeatedly require version allowlist updates.

## 1.0.0-rc.5 - 2026-12-31

- Add Bridge `0.1.0-rc.11` to `_SUPPORTED_BRIDGE_POLICY` in `bridge_reader.py` so Bridge Monitor and Diagnostics evaluate live continuous consent and `automatic_adaptive_outcome_checkin` using the installed Bridge policy while preserving the `unknown` (`bridge_policy_unsupported`) fallback for unsupported versions.
- Fix `automatic_status` / `automatic_level` reporting by evaluating the authoritative M5 automatic policy signature from the loaded Bridge package (`candidates._signature()`), with matching `post-event-outcome-checkin-v1` and `adaptive-outcome-checkin-v1` fallback fields and fail-closed `unknown` status when the Bridge policy is unsupported.
- Pair with Astakos Memory `v0.2.0-rc.23` and Astakos Follow-up Bridge `v0.1.0-rc.11` (read-only; no token or hash exposure).

## 1.0.0-rc.4 - 2026-12-31

- Bridge Monitor and Diagnostics evaluate live consent using the installed self-contained Bridge rc.8, rc.9 or rc.10 policy. Post-event check-ins, date format, invalid or exhausted consent and shadow mode follow that policy.
- Report unknown status if the installed policy is unsupported, disabled or unavailable. The Explorer remains read-only and does not expose tokens or grants.
- Pair with Memory v0.2.0-rc.21 and Bridge v0.1.0-rc.10.
- [Explorer PR #6](https://github.com/alexneverland/astakos-memory-explorer/pull/6) passed GitHub CI and Codex review. Local verification passed 41 Python tests and one Node test. Chrome verified both panels using synthetic profiles.

## 1.0.0-rc.3 - 2026-12-29

Paired with Astakos Memory `v0.2.0-rc.13` (`43a35b2a3437a46aed4e4dea29d1602645fa2d3d`, schema 3) and Astakos Follow-up Bridge `v0.1.0-rc.7` (`f7e152c34c7d16db09989526e193fdc9c57e9bc6`, schema 6). Merged via PR #4 (`2f4cc5cf1332b58b1c41abe33ad2f6a16798421b`).

### Added (Phase 3.5 — Explorer Improvements)
- **Memory Feedback (`server.py`, `static/index.html`, `static/app.js`)**:
  - Optional read-only `fact_feedback` reader joined against authorized visible `facts` and `profile_id`; strictly omits `last_feedback_by` and excludes forgotten, revoked, foreign-owner, session, and unverified-channel rows.
  - Distinguishes `unavailable` (missing table), `no_observations` (empty table), and `observed` (including zero-count `outdated` rows), with Browser filters/sorts, per-fact detail section, and Diagnostics summary card.
- **Temporal Validity & Lineage (`server.py`, `static/index.html`, `static/app.js`)**:
  - Added `_temporal_meta()`, `temporal_summary` (≤7d expiring, future-valid, invalid-timestamp, unset-`valid_until`, active-with-expiry counts), `Europe/Athens` DST formatting, and `observed_at` / `superseded_by_ids` / `merged_from` filtered to visible authorized facts.
  - Never infers permanent validity from missing, empty, or invalid timestamps; exposes count-only `revoked` KPI/chart bar without content or channel distribution.
- **Knowledge Graph Quality (`server.py`, `static/index.html`, `static/app.js`)**:
  - Added `#graph-status` filter (`current`, `all`, `historical`, `expired`, `future`, `superseded`, `archived`, `invalid_timestamp`) synced with `#graph-show-historical` and `openObservedTraceInGraph()`.
  - Enriched edge payloads and inspector with temporal state, directionality, polarity, source provenance/verification/status, and relevance-only source feedback note.
- **Bridge `outcome_checkin` & Recorded Reasons (`bridge_reader.py`, `static/index.html`, `static/app.js`)**:
  - Added `FACT_REVOKED`, `STRUCTURED_STATUS_COMPLETED`, `STRUCTURED_STATUS_CANCELLED` to `RECONCILIATION_EVENTS` (mapping `STRUCTURED_STATUS_*` to `"completion"`), and `category`, `schedule_policy`, `outcome_checkin` to `SAFE_EVENT_DETAIL_SCALARS`.
  - Added sanitized numeric `automatic_recheck_hours`, `reasons_by_decision` / `categories` in `candidate_diagnostics`, per-followup `category` / `is_outcome_checkin` / `scheduling_reason` / `hold_reason` / `expiry_reason` (never fabricated; `expiry_reason` event fallback scoped to expired/cancelled/pending-expiry rows), `outcome_checkin_summary` (returning `None` for candidate decisions when config is unavailable), and Bridge Monitor category filter/badges + Diagnostics card.
- **Tests & CI**:
  - Added `tests/test_phase35_explorer.py` covering feedback privacy/states, temporal/EU DST/lineage filtering, graph provenance, Bridge `outcome_checkin` diagnostics, stale `expiry_reason` guarding, CLI `--check` output, and DB SHA-256 read-only parity.
  - Bumped CI `paired-memory` ref to `43a35b2a3437a46aed4e4dea29d1602645fa2d3d` (`v0.2.0-rc.13`).

### Fixed
- **Browser selection sync (`static/app.js`)**: When filtering excludes the currently selected fact (e.g., via `#browser-feedback` or `#browser-status`), `renderBrowser()` now selects the first matching row instead of keeping the excluded fact in `#browser-detail` (caught during real Chrome visual QA on PR #4, fixed in `4bfceac`).

### Verification
- `38/38` Python tests (Hermes Python `3.14.9` against Memory `v0.2.0-rc.13` and legacy Bridge `7874b55`) + `1/1` Node JS + `node --check`.
- Real read-only compatibility check against live `AstakosStore` `v0.2.0-rc.13` and `BridgeStore` `v0.1.0-rc.7` passed with unchanged DB SHA-256 hashes and zero secret/owner-ID leaks.
- Real headless Chrome visual QA (CDP screenshots across Overview, Browser, Graph, Bridge Monitor, Diagnostics, and Synthetic Demo) passed with `0` console/page errors and `0` horizontal overflow (only expected `/favicon.ico` 404).
- GitHub CI (`explorer (3.11)`, `explorer (3.12)`) green and Codex Code Review clean on PR #4 (`4bfceac`).

## 1.0.0-rc.2 - 2026-12-23

Paired with Astakos Memory `v0.2.0-rc.4` (`9cdec5571318fb4c29b56128d414129d36699977`) and Astakos Follow-up Bridge `v0.1.0-rc.2`.

- **Bridge operational state buckets & accounting parity (`bridge_reader.py`, `static/index.html`, `static/app.js`)**:
  - Add mutually exclusive read-only `operational_buckets` (`actionable_scheduled`, `awaiting_outcome_exhausted`, `uncertain_review`, `held_or_blocked`, `expired_or_archived`, `completed`, `cancelled`), filtered `upcoming_actions`, and `EVENT_POLICY_EXPIRED` / `STALE_INACTIVITY_EXPIRED` telemetry.
  - Match `SendGate` aware-timestamp validation (`_parse_aware_utc_dt()`), unified lifetime delivery accounting (`_lifetime_delivery_account_ro()`), and read-only legacy `origin/main` settled uncertain receipt accounting (`_verified_legacy_settled_uncertain_attempts_ro()`).
  - Query unresolved non-legacy-settled `'uncertain'` attempts across all authorized `delivery_attempts` rows rather than the 1,000-row truncated display slice.
  - Pin paired Memory CI to immutable `v0.2.0-rc.4` (`9cdec5571318fb4c29b56128d414129d36699977`) and legacy Bridge parity fixture to immutable `7874b5546acc9f2281f66cdd94f27c6ad4798eec`.
- **Verification**: 35/35 Python + 1/1 Node JS + `node --check` + `server.py --check`, GitHub CI green, and Codex Review clean on PR #2 (`23661ff`).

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
