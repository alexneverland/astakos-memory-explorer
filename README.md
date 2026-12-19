# Astakos Explorer (Memory & Bridge)

Το **Astakos Explorer** είναι ένα αυτόνομο, τοπικό, **μόνο-ανάγνωσης (read-only)** εργαλείο παρατηρησιμότητας και επιθεώρησης για το **Astakos Memory (schema v3)** και το **Astakos Follow-up Bridge (schema v6)**. Δεν τροποποιεί το Astakos Memory, το Astakos Follow-up Bridge, το Hermes Agent ή καμία παραγωγική βάση δεδομένων.

---

## Αρχιτεκτονική & Ασφάλεια

- **Ανεξάρτητα Read-Only SQLite WAL Snapshots**:
  - Ανοίγει την `$HERMES_HOME/astakos_memory/astakos_memory.db` (schema v3) και την `$HERMES_HOME/plugin-data/astakos-followup-bridge/bridge.db` (schema v6) με URI `?mode=ro`, `PRAGMA query_only=ON`, `PRAGMA trusted_schema=OFF` και ξεχωριστό `BEGIN` snapshot — χωρίς store constructors, migrations ή εγγραφές.
  - Οι δύο βάσεις διαβάζονται ανεξάρτητα· **δεν** υπάρχει ισχυρισμός cross-database atomic consistency.
  - Εάν η `bridge.db` λείπει, είναι μη αναγνώσιμη ή έχει μη υποστηριζόμενο schema, ο Memory Explorer παραμένει πλήρως λειτουργικός.
- **Fail-Closed Εξουσιοδότηση**:
  - Ενσωματώνει το εγκατεστημένο `plugins/astakos-memory/authz.py` (`sql_retrieval_filter`) για τον ένα ρυθμισμένο `desktop` ιδιοκτήτη με `verified_channel=None` (μόνο channel-neutral εγγραφές) και `session_id=""`.
  - Στο Bridge φιλτράρει αυστηρά `profile_id`, `owner_user_id`, `visibility IN ('global','user_private')` και `COALESCE(TRIM(applicable_channel), '') = ''`. Υποθέσεις με περιορισμό καναλιού (`telegram`/`whatsapp`), ξένου ιδιοκτήτη, άλλου προφίλ ή `session` αποκλείονται πλήρως.
  - Εάν η δεσμευμένη πηγή μνήμης (`bound_fact_id`) λείπει, είναι `forgotten` ή εκτός εξουσιοδότησης, ο Explorer αποκρύπτει fail-closed τα πεδία `title`, `last_sent_summary`, `bound_entity`, `bound_attribute`, `bound_slot_key`, `bound_fact_id` και `root_fact_id`.
- **Αποκλεισμός `forgotten` & Μυστικών**:
  - Οι ξεχασμένες μνήμες εμφανίζονται **μόνο** ως συγκεντρωτικός αριθμός (`statuses.forgotten`, `relationship_statuses.forgotten`).
  - Τα `target_recipient`, `reservation_token`, `bridge_m5_grant`, `recipient`, raw `kv` tokens/nonces, prompts και raw cron tracebacks δεν εκτίθενται ποτέ.
  - Οι έξοδοι κειμένου περνούν από `secrets.py` (ή fallback regexPatterns) του Bridge.
- **Ώρα `Europe/Athens`**:
  - Όλες οι χρονικές σημάνσεις Bridge εμφανίζονται σε `Europe/Athens` (με ακριβή υποστήριξη EU DST ακόμα και σε Windows Python χωρίς `tzdata`).
- **Τοπικό Bind, Bearer Auth & Strict CSP**:
  - Ακούει αποκλειστικά στο `127.0.0.1:<port>` (προεπιλογή `8766`).
  - Τυχαίο ανά διεργασία bearer token μέσω URL fragment (`/#<token>`), διαγράφεται αμέσως με `history.replaceState` και διατηρείται **μόνο στη μνήμη**.
  - Αυστηρό `Content-Security-Policy` (`default-src 'none'; script-src 'self'; style-src 'self'; connect-src 'self'; img-src 'self'`), `Cache-Control: no-store`, `X-Frame-Options: DENY`, `X-Content-Type-Options: nosniff`, `Referrer-Policy: no-referrer`, μηδέν `innerHTML`, `localStorage` ή inline handlers.

## Δυνατότητες

### Φάση 1 — Astakos Memory
1. **Επισκόπηση**: Καταστάσεις (`active`, `expired`, `superseded`, `archived`, `future`, `forgotten` ως πλήθος μόνο), μεταδεδομένα στιγμιότυπου και native SVG γραφήματα.
2. **Περιηγητής Μνημών**: Αναζήτηση (accent/sigma-folded Ελληνικά, Greeklish, Αγγλικά), φίλτρα, ταξινόμηση, σελιδοποίηση (50/σελίδα), γενεαλογία `superseded_by` και αμφίδρομοι σύνδεσμοι προς σχετικά εξουσιοδοτημένα **Bridge Follow-ups**.
3. **Διαδραστικός Γράφος Γνώσης**: Zoom/pan, φίλτρα, θετικές vs `negated` κατευθυνόμενες ακμές, απομονωμένες τρέχουσες οντότητες και επιθεωρητής πηγής.
4. **Χρονολόγιο Μνήμης**: Εξουσιοδοτημένα συμβάντα `curator_log` για ορατές εγγραφές.
5. **Διαγνωστικά Curator & Σχέσεων**: Διαχωρισμένα `curator_metrics`, `relationship_outcomes` και `relationship_statuses`.

### Φάση 2 — Astakos Follow-up Bridge Monitor
1. **Σύνοψη Bridge στην Επισκόπηση**: Κατάσταση λειτουργίας (`live` continuous / pilot / `shadow`), τελευταίο cron, ενεργά/σε αναμονή/αβέβαια/ολοκληρωμένα KPIs, επιβεβαιωμένες vs αβέβαιες/αποτυχημένες αποστολές και άμεση μετάβαση στο Bridge Monitor.
2. **Bridge Monitor**:
   - Προειδοποιήσεις συμβατότητας (π.χ. `shared_owner_channels` χωρίς `automatic_include_unscoped`) και καραντίνας κρατήσεων (`quarantined`).
   - Τρέχουσα λειτουργία, κατάσταση αυτόματης πολιτικής (`level/ceiling`), και μεταδεδομένα τελευταίου cron (`jobs.json` + `executions.db`).
   - Επερχόμενες προγραμματισμένες ενέργειες (διακρίνοντας `DUE` vs `UPCOMING`).
   - Διαδραστικός κύκλος ζωής **9 σταδίων** (`Πηγή Μνήμης → Ανίχνευση Υποψηφίου → Εγγραφή → Προγραμματισμένος Έλεγχος → Απόφαση Αποστολής → Απόπειρα Αποστολής → Απόδειξη (Receipt) → Συμφιλίωση → Ολοκλήρωση / Επαναπρογραμματισμός`) βασισμένος αποκλειστικά σε πραγματικά καταγεγραμμένα συμβάντα — με κλικ σε στάδιο για φιλτράρισμα ιστορικού.
   - Αυστηρή διάκριση `scheduled`, `attempted_unconfirmed`, `uncertain_unconfirmed`, `confirmed` (με έγκυρο `message_id`), `refused` και `failed` — ποτέ δεν παρουσιάζεται απόπειρα ή αβέβαιη αποστολή ως επιτυχής.
   - Γενεαλογία πηγής (`primary`, `previous_version`, `split_candidate`, `merged_source`, `dependency`, `revision_changed`, `superseded`) και αμφίδρομη πλοήγηση με τον Περιηγητή Μνημών.
3. **Χρονολόγιο Bridge**: Ενοποιημένη χρονολογική ροή (`followup_events`, `delivery_attempts`, `delivery_receipt_evidence`) σε `Europe/Athens`, με φίλτρα κατηγορίας, τύπου, υπόθεσης, σοβαρότητας (`info`/`warning`/`error`) και σειράς.
4. **Διαγνωστικά Bridge & Υγεία**: Ανίχνευση & εγγραφή υποψηφίων, λόγοι απόρριψης & holds, αποτελέσματα συμφιλίωσης, μετρητές αποστολών & `m4_review` telemetry (διακρίνοντας μη διαθέσιμη τηλεμετρία από το μηδέν), `PRAGMA quick_check`, μέγεθος DB, WAL, cursors και ανεξάρτητη φρεσκάδα στιγμιότυπων.
5. **Συνθετική Επίδειξη**: Ξεχωριστά επισημασμένα φανταστικά παραδείγματα Memory & Bridge που δεν αναμειγνύονται ποτέ με παραγωγικά δεδομένα.
6. **Ανανέωση**: Χειροκίνητη + προαιρετικό polling ανά 15s (παύει αυτόματα όταν η καρτέλα δεν είναι ορατή).

## Χρήση

```powershell
# 1. Έλεγχος συμβατότητας & συγκεντρωτικών μετρήσεων Memory + Bridge (read-only)
python server.py --check

# 2. Εκκίνηση και αυτόματο άνοιγμα στον browser (Windows launcher)
.\launch.bat

# ή απευθείας μέσω Python
python server.py --open
```

- **Διακοπή**: Πατήστε `Ctrl+C` στο τερματικό που τρέχει ο `server.py`.
- **Αυτόματες δοκιμές** (συνθετικά fixtures Memory v3 + Bridge v6 + HTTP/CSP έλεγχοι):
  ```powershell
  python -m unittest discover -s tests -p "test_*.py" -v
  ```

## Περιορισμοί

- Προβάλλονται μόνο channel-neutral εγγραφές· εγγραφές δεσμευμένες σε συγκεκριμένο κανάλι (`telegram` / `whatsapp`) αποκρύπτονται fail-closed επειδή η τοπική εφαρμογή δεν αποτελεί attested κανάλι Hermes.
- Χωρίς εγγραφή, επεξεργασία, επαναπρογραμματισμό, ακύρωση ή αποστολή ειδοποιήσεων (αυστηρά read-only).
- Χωρίς απομακρυσμένη πρόσβαση, packaging/distribution ή εγκατάσταση εξωτερικών εξαρτήσεων.
- Η αυτόματη κλήση `/favicon.ico` από τον browser επιστρέφει 404 (χωρίς λειτουργική επίπτωση).
