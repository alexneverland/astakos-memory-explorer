# Changelog — Astakos Explorer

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
