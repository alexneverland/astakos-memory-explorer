# Astakos Memory Explorer

Το **Astakos Memory Explorer** είναι ένα αυτόνομο, τοπικό, **μόνο-ανάγνωσης (read-only)** εργαλείο οπτικοποίησης και επιθεώρησης για το **Astakos Memory (schema v3)**. Δεν τροποποιεί το Astakos Memory, το Astakos Follow-up Bridge, το Hermes Agent ή καμία παραγωγική βάση δεδομένων.

---

## Αρχιτεκτονική & Ασφάλεια

- **Αυστηρά Read-Only SQLite WAL**: Ανοίγει την `$HERMES_HOME/astakos_memory/astakos_memory.db` με URI `?mode=ro`, `PRAGMA query_only=ON`, `PRAGMA trusted_schema=OFF` και `BEGIN` snapshot — χωρίς migrations, store constructors ή εγγραφές.
- **Εντοπισμένο Owner Scope**: Ενσωματώνει το εγκατεστημένο `plugins/astakos-memory/authz.py` (`sql_retrieval_filter`) για τον ένα ρυθμισμένο `desktop` ιδιοκτήτη, με `verified_channel=None` (μόνο channel-neutral εγγραφές) και `session_id=""`.
- **Αποκλεισμός `forgotten`**: Οι ξεχασμένες μνήμες εμφανίζονται **μόνο** ως συγκεντρωτικός αριθμός στο `statuses.forgotten` και `relationship_statuses.forgotten` — το περιεχόμενό τους δεν ανακτάται και δεν εκτίθεται ποτέ.
- **Τοπικό Bind & Session Token**: Ακούει αποκλειστικά στο `127.0.0.1:<port>` (προεπιλογή `8766`). Ένα τυχαίο ανά διεργασία bearer token περνάει μέσω URL fragment (`/#<token>`), διαγράφεται αμέσως από το URL bar με `history.replaceState` και διατηρείται **μόνο στη μνήμη** (ποτέ σε `localStorage` ή query string).
- **Strict CSP & DOM Hygiene**: Αυστηρό `Content-Security-Policy` (`default-src 'none'; script-src 'self'; style-src 'self'; connect-src 'self'; img-src 'self'`), `Cache-Control: no-store`, `X-Frame-Options: DENY`, `X-Content-Type-Options: nosniff`, `Referrer-Policy: no-referrer`, μηδέν `innerHTML` ή inline `style`/`onclick`.

## Δυνατότητες Φάσης 1

1. **Επισκόπηση**: Καταστάσεις (`active`, `expired`, `superseded`, `archived`, `future`, `forgotten` ως πλήθος μόνο), μεταδεδομένα στιγμιότυπου (`schema`, `scope`, `as_of`, διάρκεια, ειδοποιήσεις περικοπής) και native SVG γραφήματα με ειλικρινείς παρονομαστές.
2. **Περιηγητής Μνημών**: Αναζήτηση (accent/sigma-folded Ελληνικά, Greeklish, Αγγλικά), φίλτρα (κατάσταση, τύπος, οντότητα, domain, προέλευση, επιβεβαίωση), ταξινόμηση, σελιδοποίηση (50/σελίδα), διάκριση τρεχουσών/ιστορικών, και λεπτομέρειες με εξουσιοδοτημένους συνδέσμους `superseded_by` — χωρίς καμία δυνατότητα επεξεργασίας/διαγραφής/εξαγωγής.
3. **Διαδραστικός Γράφος Γνώσης**: Zoom/pan (τροχός, drag, `+`/`-`/`0`, βελάκια), φίλτρα οντότητας/predicate/πολικότητας, διακριτή απεικόνιση θετικών έναντι αρνητικών (`negated`) κατευθυνόμενων ακμών, απομονωμένες τρέχουσες οντότητες, επιθεώρηση πηγής με κλικ, ειλικρινής προβολή όταν δεν υπάρχουν ρητές ακμές, και ξεχωριστή **Συνθετική Επίδειξη**.
4. **Χρονολόγιο**: Εξουσιοδοτημένα συμβάντα `curator_log` για ορατές εγγραφές με φίλτρα ενέργειας/πηγής — χωρίς prompts ή ωμές συνομιλίες.
5. **Διαγνωστικά Curator & Σχέσεων**: Ξεχωριστοί πίνακες για κανονικά `curator_metrics` (`outcome NOT LIKE 'relationship:%'`) και `relationship_outcomes` (`SUM(ops_applied)`), διάκριση απόντων μετρήσεων από το μηδέν, και `relationship_statuses`.
6. **Ανανέωση**: Χειροκίνητη + προαιρετικό polling ανά 15s (παύει αυτόματα όταν η καρτέλα δεν είναι ορατή, διατηρεί επιλογές/θέση γράφου, χειρίζεται καθαρά 401 και stale 503).

## Χρήση

```powershell
# 1. Έλεγχος συμβατότητας & συγκεντρωτικών μετρήσεων (read-only)
python server.py --check

# 2. Εκκίνηση και αυτόματο άνοιγμα στον browser (Windows launcher)
.\launch.bat

# ή απευθείας μέσω Python
python server.py --open
```

- **Διακοπή**: Πατήστε `Ctrl+C` στο τερματικό που τρέχει ο `server.py`.
- **Αυτόματες δοκιμές** (συνθετικά SQLite fixtures + HTTP έλεγχοι):
  ```powershell
  python -m unittest discover -s tests -p "test_*.py" -v
  ```

## Περιορισμοί Φάσης 1

- Δεν περιλαμβάνει το Bridge DB/monitor, live trace instrumentation, εγγραφή/επεξεργασία μνημών, νέο σύστημα αυθεντικοποίησης ή packaging/distribution.
