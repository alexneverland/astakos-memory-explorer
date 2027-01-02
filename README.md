# Astakos Explorer (Memory & Bridge)

Το **Astakos Explorer** είναι ένα αυτόνομο, τοπικό, **μόνο-ανάγνωσης (read-only)** εργαλείο παρατηρησιμότητας και επιθεώρησης για το **Astakos Memory (schema v3)** και το **Astakos Follow-up Bridge (schema v6)**. Δεν τροποποιεί το Astakos Memory, το Astakos Follow-up Bridge, το Hermes Agent ή καμία παραγωγική βάση δεδομένων.


## Quick start (English)

Astakos Memory Explorer is a local, read-only browser dashboard for [Astakos Memory](https://github.com/alexneverland/astakos-memory) and the optional [Follow-up Bridge](https://github.com/alexneverland/astakos-followup-bridge). The interface is currently Greek. This release (`v1.0.0-rc.7`) targets Memory `v0.2.0-rc.25` (schema 3) and Bridge `v0.1.0-rc.13` (schema 6).

Requires Python 3.11+ and an existing local Hermes installation with Astakos Memory and a verified desktop owner link. No npm, CDN, or additional Explorer packages are needed.

    python server.py --check
    python server.py --open

On Windows, launch.bat is an equivalent launcher. For a non-default Hermes home, pass --home PATH. The server binds to loopback only; do not expose it on the network. It never writes Memory/Bridge data. Stop it with Ctrl+C.

For tests, set ASTAKOS_MEMORY_REPO to the matching Memory checkout, ASTAKOS_BRIDGE_CAP_SRC to the capability-enabled Bridge checkout, and ASTAKOS_BRIDGE_RC8_SRC, ASTAKOS_BRIDGE_RC9_SRC, ASTAKOS_BRIDGE_RC10_SRC, ASTAKOS_BRIDGE_RC11_SRC and ASTAKOS_BRIDGE_RC12_SRC to the corresponding legacy Bridge checkouts. Run using the compatible Memory/Hermes Python environment:

    python -m unittest discover -s tests -p "test_*.py" -v

The recall trace inspector is optional; use the Memory CLI for authorization (disabled by default). Read the Memory rollback guide before downgrading. Zero-result and code-graph recalls are not traced; telemetry is not a measure of factual accuracy.

Bridge Monitor and Diagnostics negotiate compatibility through the installed Bridge plugin's sibling `astakos_capabilities.json` contract (`contract_version: 1`, `capabilities.authoritative_policy_status.version: 1`, `schema.bridge_db: 6`, `schema.memory_db: 3`, `readonly_safe: true`). Older Bridge `rc.8`–`rc.12` deployments lacking `astakos_capabilities.json` remain supported via a bounded legacy version allowlist. A malformed, symlinked, or incompatible capability manifest fails closed as `unknown` without falling back to the legacy allowlist. Explorer continues loading the actual installed Bridge policy without registering the plugin or recreating its fingerprint algorithm, and reads only the scoped consent row from its read-only SQLite snapshot. A breaking capability version bump legitimately requires upgrading Explorer. Bridge schema v6 data remains available independently. For non-default time zones, run Explorer with a Python environment that can load the same zone data as Hermes.

License: MIT.

---

## Αρχιτεκτονική & Ασφάλεια

- **Ανεξάρτητα Read-Only SQLite WAL Snapshots**:
  - Ανοίγει την `$HERMES_HOME/astakos_memory/astakos_memory.db` (schema v3) και την `$HERMES_HOME/plugin-data/astakos-followup-bridge/bridge.db` (schema v6) με URI `?mode=ro`, `PRAGMA query_only=ON`, `PRAGMA trusted_schema=OFF` και ξεχωριστό `BEGIN` snapshot — χωρίς store constructors, migrations ή εγγραφές.
  - Οι δύο βάσεις διαβάζονται ανεξάρτητα· **δεν** υπάρχει ισχυρισμός cross-database atomic consistency.
  - Εάν η `bridge.db` λείπει, είναι μη αναγνώσιμη ή έχει μη υποστηριζόμενο schema, ο Memory Explorer παραμένει πλήρως λειτουργικός.
- **Αποκλειστικό Owner-Wide Scope (Φάση 3)**:
  - Ο Explorer λειτουργεί ως ιδιωτική, τοπική κονσόλα διαχείρισης για τον επαληθευμένο ιδιοκτήτη — **όχι** ως συνομιλητικό κανάλι Hermes.
  - Επικυρώνει αυστηρά το `owner-links.json` (`desktop` μοναδικός ιδιοκτήτης, κανάλια `telegram`/`whatsapp` προστίθενται **μόνο** αν αντιστοιχούν στον ίδιο ιδιοκτήτη).
  - Συνδυάζει `authz.sql_read_filter` (με `session_id=""`, οπότε οι `session` εγγραφές αποκλείονται πάντα) με ρητή λίστα επαληθευμένων καναλιών `applicable_channel` και επανέλεγχο σε Python.
  - Επιτρέπει προβολή των επαληθευμένων εγγραφών του ιδιοκτήτη σε `desktop`, `telegram` και λοιπά συνδεδεμένα κανάλια με φίλτρα καναλιού σε όλο το UI, διατηρώντας πλήρη απομόνωση ξένων ιδιοκτητών/προφίλ, αποκλεισμό περιεχομένου `forgotten` και fail-closed απόκρυψη πηγής.
  - Δεν τροποποιεί την εξουσιοδότηση συνομιλητικής ανάκλησης στο Astakos Memory ή το Bridge.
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
   - Επερχόμενες προγραμματισμένες ενέργειες (αποκλειστικά `actionable_scheduled`, διακρίνοντας `DUE` vs `UPCOMING`· εξαιρούνται `uncertain_sent`, εξαντλημένο budget, restore holds και ληγμένα `event_policy_expiry`).
   - Λειτουργικές κατηγορίες follow-ups (`actionable_scheduled`, `awaiting_outcome_exhausted`, `uncertain_review`, `held_or_blocked`, `expired_or_archived`, `completed`, `cancelled`) με αντίστοιχα KPIs, φίλτρα και badges, καθώς και συμβάντα `EVENT_POLICY_EXPIRED` / `STALE_INACTIVITY_EXPIRED` σε ώρα `Europe/Athens`.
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

### Φάση 3 — Live Activity, Owner-wide Visibility & Relationship Quality
1. **Owner-wide προβολή & φίλτρα καναλιού**: Προβολή όλων των επαληθευμένων καναλιών του ιδιοκτήτη (`channel-neutral`, `desktop`, `telegram`, κ.λπ.) σε Μνήμες, Γράφο, Bridge Monitor και Ζωντανή Δραστηριότητα, με ένδειξη `applicable_channel` διακριτή από το `origin_channel`.
2. **Ζωντανή Δραστηριότητα (`Ροή Δραστηριότητας`)**: Χρονολογική ροή έως 300 συμβάντων με ντετερμινιστικά `uid` (χωρίς διπλοεγγραφές στο polling) από `curator_log`, `entity_relationships`, `curator_metrics`, Bridge `candidate_cases`, `followup_events`, `delivery_attempts` και `delivery_receipt_evidence`. Διακρίνει ρητά **«Ιστορικό»** από **«ΝΕΟ»** μετά την έναρξη του polling και προσθέτει snapshot-based γραμμές χωρίς ανακατασκευή των υπολοίπων καρτελών.
3. **Επιθεωρητής Ανάκλησης (Memory Recall Inspector)**: Εμφανίζει μόνο πραγματικά αποθηκευμένα δεδομένα schema v3 (`facts.recall_count`, `facts.last_recalled_at`, `recalled_1_hop`, `recalled_2_hop`) και δηλώνει ειλικρινά ποια per-turn πεδία δεν αποθηκεύονται ακόμα.
4. **Αναβαθμισμένος Γράφος Γνώσης**: Εξερχόμενες vs εισερχόμενες σχέσεις, toggle ιστορικών/ληγμένων σχέσεων, φίλτρο καναλιού, χειροκίνητη εξερεύνηση **1-hop / 2-hop** με επισήμανση διαδρομής (ξεκάθαρα διαχωρισμένη από την πραγματική ανάκληση του agent).
5. **Έλεγχος Ποιότητας Σχέσεων**: Όλοι οι πραγματικοί μετρητές από `store.py`, ποσοστά μόνο με συμβατό παρονομαστή (`proposed > 0`) με προειδοποίηση μικρού δείγματος, και ημερήσια ιστορική τάση από χρονοσημασμένες εγγραφές `curator_metrics`.
6. **Ένδειξη κατάστασης σύνδεσης & polling**: `Συνδεδεμένο` / `Ανανέωση…` / `Παύση (κρυφή καρτέλα)` / `Ανεπίκαιρο` / `Αποσυνδεδεμένο (401)`.

### Φάση 4 — Recall Trace Inspector & Memory Quality Dashboard
1. **Ανακλήσεις Μνήμης (`recall_trace_reader.py`)**: Αυστηρά read-only ανάγνωση του προαιρετικού βοηθητικού πίνακα `recall_traces` **και** της αυθεντικής εξουσιοδότησης `schema_meta('recall_trace_authorized')` μέσα στο ίδιο `BEGIN` snapshot της `$HERMES_HOME/astakos_memory/astakos_memory.db` (διατηρώντας το `schema_version = '3'`, χωρίς ανάγνωση `config.json`). Διακρίνει καθαρά `disabled`, `enabled_awaiting_first_trace` (`reason: "awaiting_first_trace"`), `enabled_with_traces` και `disabled_with_traces`.
2. **Ζωντανή Επανα-εξουσιοδότηση & Redaction**: Αποθηκεύονται μόνο αδιαφανή IDs (`rel_id`, `source_fact_id`, `anchor_fact_id`, `target_fact_id`). Κάθε ονομασία οντότητας και predicate επιλύεται αποκλειστικά κατά την ανάγνωση από τις τρέχουσες εξουσιοδοτημένες σχέσεις (`entity_relationships`). Διαγραμμένες, ανενεργές ή μη εξουσιοδοτημένες εγγραφές αφαιρούνται fail-closed (συμπερ. ελέγχου `anchor_fact_id`/`target_fact_id` και αναϋπολογισμένων hop counts).
3. **Πίνακας Ποιότητας Μνήμης**: Μέγεθος δείγματος, περίοδος παρατήρησης, συχνότητα/ημέρα, αποκρυμμένες επιλογές (`redacted_selection_count`) — με ρητή ένδειξη ότι τα μηδενικά αποτελέσματα **δεν καταγράφονται** (`untracked_non_empty_only`, `null` αντί `0%`) επειδή οι ανακλήσεις χωρίς αποτελέσματα δεν εκτελούν εγγραφές DB — λόγος υποψηφίων/επιλεγμένων, διάμεση & p95 καθυστέρηση, χρήση 1-hop/2-hop, κατανομή στρατηγικών, λόγοι τελικού φιλτραρίσματος (χωρίς `rescued` ενδιάμεσες απορρίψεις), `traces_with_aborted_overflow`, `trace_storage_bytes` και ρητή αποποίηση ότι οι μετρικές ανάκτησης δεν αποδεικνύουν πραγματική ορθότητα ή εσωτερική χρήση από το LLM.
4. **Παρατηρημένες Διαδρομές στον Γράφο Γνώσης**: Ξεχωριστή επισήμανση μόνο των εξουσιοδοτημένων ακμών που διασχίστηκαν σε συγκεκριμένο trace (αφετηρία, στόχος, κατεύθυνση, 1-hop/2-hop, επιλεγμένες vs `εξερευνήθηκε · απορρίφθηκε`, banner, αυτόματος καθαρισμός φίλτρων & αυτόματη ενεργοποίηση ιστορικών ακμών) σαφώς διαχωρισμένη από τη χειροκίνητη εξερεύνηση. Απορρίπτει fail-closed symlink/reparse-point διαδρομές.
5. **Ενεργοποίηση / Απενεργοποίηση / Rollback**: Ο Explorer είναι αυστηρά read-only. Διαχειριστείτε την εξουσιοδότηση με τις υποστηριζόμενες εντολές CLI του Astakos Memory: `python scripts/install_plugin.py --enable-recall-tracing --hermes-home "$HERMES_HOME"`, `--disable-recall-tracing`, και (με σταματημένο Hermes/providers πριν από downgrade) `--rollback-recall-tracing`. Μετά το rollback, ο Explorer επιστρέφει καθαρά `unavailable` (`recall_traces_table_missing`, `tracing_authorized: false`, `tracing_state: "disabled"`).

### Φάση 3.5 — Memory Feedback, Χρονική Εγκυρότητα, Ποιότητα Γράφου & Bridge `outcome_checkin`
1. **Memory Feedback (`fact_feedback`)**: Προαιρετική, read-only ανάγνωση μέσω εξουσιοδοτημένου `JOIN facts` (`profile_id` + visibility/channel allowlist). Προβάλλει `helpful_count`, `irrelevant_count`, `last_feedback_kind`, `last_feedback_at` (σε `Europe/Athens`), συγκεντρωτικά μετρικά στα Διαγνωστικά και φίλτρα/ταξινόμηση στις Μνήμες. Το πεδίο `last_feedback_by` δεν επιλέγεται και δεν εκτίθεται ποτέ. Διακρίνονται ρητά μη διαθέσιμος πίνακας (`unavailable`), απουσία παρατηρήσεων (`no_observations`) και καταγεγραμμένη παρατήρηση με μηδενικά counts (π.χ. `outdated`).
2. **Χρονική Εγκυρότητα & Γενεαλογία**: Νέα κάρτα στην Επισκόπηση για επερχόμενες λήξεις (`≤7` ημέρες), μελλοντικές εγγραφές (`future`), μη έγκυρες χρονοσημάνσεις (`invalid_timestamp`) και εγγραφές χωρίς `valid_until` — χωρίς ποτέ να θεωρείται η απουσία ή η μη έγκυρη τιμή ως μόνιμη εγκυρότητα. Προβάλλεται `observed_at` και εξουσιοδοτημένη γενεαλογία `superseded_by_ids` / `merged_from` με κανόνες `Europe/Athens` EU DST.
3. **Ποιότητα Γράφου Γνώσης**: Νέο φίλτρο χρονικής κατάστασης (`current`, `all`, `historical`, `expired`, `future`, `superseded`, `archived`, `invalid_timestamp`) συγχρονισμένο με το ιστορικό toggle, και εμπλουτισμένος επιθεωρητής ακμών με κατεύθυνση, πολικότητα, χρονική κατάσταση, προέλευση/επιβεβαίωση πηγής και σήματα σχετικότητας (χωρίς να χαρακτηρίζεται ποτέ μια μνήμη ως εσφαλμένη βάσει αρνητικού feedback).
4. **Διαγνωστικά Bridge `outcome_checkin`**: Υποστήριξη κατηγορίας `outcome_checkin` (φίλτρο, badge, `outcome_checkin_summary`, `policy_recheck_hours`), καταγεγραμμένων λόγων προγραμματισμού / αναμονής (`hold`) / λήξης (ποτέ επινοημένων), `reasons_by_decision` από `candidate_cases`, και συμβάντων `FACT_REVOKED`, `STRUCTURED_STATUS_COMPLETED`, `STRUCTURED_STATUS_CANCELLED`. Όταν λείπει το Bridge config, οι αποφάσεις υποψηφίων επιστρέφονται ως `null` (μη διαθέσιμη τηλεμετρία, όχι μηδέν).

## Περιορισμοί

- Per-turn recall tracing is disabled by default. Enable it explicitly using the Astakos Memory installer CLI; changing config.json does not authorize tracing.
- Το `prefetch_injected` / `tool_returned` δείχνει μόνο ότι οι μνήμες επιστράφηκαν στο context/εργαλείο — δεν παρατηρείται εσωτερική χρήση από το LLM.
- Ανεξάρτητα read-only snapshots (όχι cross-DB transaction).
- Χωρίς εγγραφή, επεξεργασία, επαναπρογραμματισμό, ακύρωση ή αποστολή ειδοποιήσεων.
- Χωρίς απομακρυσμένη πρόσβαση, packaging/distribution ή εγκατάσταση εξωτερικών εξαρτήσεων.
- Η αυτόματη κλήση `/favicon.ico` από τον browser επιστρέφει 404 (χωρίς λειτουργική επίπτωση).
