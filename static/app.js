(function () {
  "use strict";

  const PAGE_SIZE = 50;
  const POLL_MS = 15000;
  const SVG_NS = "http://www.w3.org/2000/svg";
  const DISPLAY_TZ = "Europe/Athens";

  const ATHENS_FMT = new Intl.DateTimeFormat("el-GR", {
    timeZone: DISPLAY_TZ,
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
    timeZoneName: "short",
  });

  const ATHENS_FMT_SEC = new Intl.DateTimeFormat("el-GR", {
    timeZone: DISPLAY_TZ,
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
    second: "2-digit",
    timeZoneName: "short",
  });

  const DELIVERY_LABELS = {
    confirmed: ["Επιβεβαιωμένη (receipt)", "badge-active"],
    scheduled: ["Προγραμματισμένη", "badge-info"],
    attempted_unconfirmed: ["Απόπειρα (χωρίς επιβεβαίωση)", "badge-warn"],
    uncertain_unconfirmed: ["Αβέβαιη (μη επιβεβαιωμένη)", "badge-uncertain_sent"],
    refused: ["Απορρίφθηκε (refused)", "badge-error"],
    failed: ["Απέτυχε (failed)", "badge-error"],
    none: ["Χωρίς αποστολή", "badge-neutral"],
  };

  const SOURCE_STATE_LABELS = {
    bound_current: ["Ενεργή & συγχρονισμένη", "badge-active"],
    revision_changed: ["Αλλαγή αναθεώρησης", "badge-warn"],
    superseded: ["Αντικατεστημένη (superseded)", "badge-superseded"],
    expired: ["Ληγμένη", "badge-expired"],
    archived: ["Αρχειοθετημένη", "badge-archived"],
    future: ["Μελλοντική", "badge-future"],
    missing_or_unauthorized: ["Μη διαθέσιμη / Μη εξουσιοδοτημένη", "badge-error"],
  };

  const LIFECYCLE_STAGES = [
    { key: "memory", label: "Πηγή Μνήμης" },
    { key: "candidate", label: "Ανίχνευση Υποψηφίου" },
    { key: "enrollment", label: "Εγγραφή (Enrollment)" },
    { key: "review", label: "Προγραμματισμένος Έλεγχος" },
    { key: "decision", label: "Απόφαση Αποστολής" },
    { key: "attempt", label: "Απόπειρα Αποστολής" },
    { key: "receipt", label: "Απόδειξη (Receipt)" },
    { key: "reconciliation", label: "Συμφιλίωση" },
    { key: "outcome", label: "Ολοκλήρωση / Επαναπρογρ." },
  ];

  const STAGE_EVENT_MAP = {
    memory: ["CREATED", "FACT_BECAME_VALID", "FACT_FUTURE_VALID", "FACT_CONTENT_DRIFT", "FACT_VALIDITY_EXPIRED", "FACT_ARCHIVED", "FACT_FORGOTTEN", "FACT_REVOKED", "FACT_MISSING_OR_REVOKED"],
    candidate: ["CANDIDATE_RECONCILED", "CANDIDATE_HELD_RECHECK", "CANDIDATE_STALE_EXPIRED", "CANDIDATE_ORPHAN_QUARANTINE"],
    enrollment: ["CREATED", "REVIEW_ENROLLED", "REVIEW_UNENROLLED"],
    review: ["REVIEW_ENROLLED", "OWNER_SCHEDULE_CHANGED", "LEASE_EXPIRED_RECLAIMED"],
    decision: ["CLAIMED", "SEND_ABORTED_PRE_DISPATCH"],
    attempt: ["CLAIMED", "SEND_UNCERTAIN", "SEND_ABORTED_PRE_DISPATCH"],
    receipt: ["SENT", "LATE_DELIVERY_EVIDENCE_RECORDED", "UNCERTAIN_RESOLVED_SENT", "UNCERTAIN_RESOLVED_CANCELLED", "UNCERTAIN_CLOSED_IN_SHADOW"],
    reconciliation: [
      "REBOUND_UPDATE", "REBOUND_MERGE", "REBOUND_RESCHEDULED", "SPLIT_REBIND_REVIEW",
      "REBIND_RESOLVED", "REBIND_RESOLVED_FUTURE_VALID", "REBIND_RESOLVED_NEEDS_RECHECK", "REBIND_RESOLVED_RESCHEDULED",
      "CANDIDATE_RECONCILED", "CANDIDATE_CONFIRMED_END", "CANDIDATE_HELD_RECHECK", "CANDIDATE_STALE_EXPIRED",
      "CANDIDATE_ORPHAN_QUARANTINE", "FACT_VALIDITY_EXPIRED", "FACT_ARCHIVED", "FACT_FORGOTTEN", "FACT_REVOKED", "FACT_CONTENT_DRIFT",
      "FACT_FUTURE_VALID", "FACT_BECAME_VALID", "FACT_MISSING_OR_REVOKED", "BINDING_FIELD_INVALID",
      "DEPENDENCY_FACT_CHANGED", "DEPENDENCY_FACT_INVALIDATED", "DEPENDENCY_TERMINATED", "DEPENDENCY_CYCLE_DETECTED",
      "ASTAKOS_RESTORE_DETECTED", "RESTORE_DIVERGENCE_RESOLVED", "RESTORE_DIVERGENCE_RESOLVED_FUTURE_VALID",
      "RESTORE_DIVERGENCE_RESOLVED_NEEDS_RECHECK", "RESTORE_DIVERGENCE_CANCELLED",
      "STRUCTURED_STATUS_COMPLETED", "STRUCTURED_STATUS_CANCELLED",
    ],
    outcome: ["COMPLETED", "CANCELLED", "TEST_CLEANUP_CANCELLED", "DEADLINE_EXPIRED", "CANDIDATE_CONFIRMED_END", "STRUCTURED_STATUS_COMPLETED", "STRUCTURED_STATUS_CANCELLED", "OWNER_SCHEDULE_CHANGED", "REBOUND_RESCHEDULED"],
  };

  const state = {
    token: "",
    activeTab: "overview",
    demoMode: false,
    liveSnapshot: null,
    snapshot: null,
    lastRefreshedAt: null,
    autoRefresh: true,
    refreshInFlight: false,
    authFailed: false,
    staleError: "",
    selectedFactId: null,
    browserPage: 1,
    browserFilters: {
      search: "",
      status: "all",
      feedback: "all",
      type: "all",
      entity: "all",
      domain: "all",
      origin: "all",
      channel: "all",
      verification: "all",
      sort: "updated_desc",
    },
    graphFilters: {
      search: "",
      polarity: "all",
      predicate: "all",
      channel: "all",
      hopMode: "all",
      status: "current",
      showHistorical: false,
      showIsolated: true,
    },
    graphSelectedNode: null,
    graphSelectedEdgeId: null,
    graphHighlightedPathEdgeIds: new Set(),
    graphHighlightedPathNodeIds: new Set(),
    observedTraceId: null,
    selectedTraceId: null,
    recFilters: {
      channel: "all",
      method: "all",
      date: "",
      hops: "all",
      latency: "all",
      result: "all",
    },
    graphTransform: { x: 0, y: 0, k: 1 },
    graphPanActive: false,
    graphPanMoved: false,
    graphPanOrigin: { x: 0, y: 0, tx: 0, ty: 0 },
    graphCacheKey: "",
    graphLayout: null,
    timelineFilters: {
      search: "",
      action: "all",
      source: "all",
    },
    selectedBridgeId: null,
    selectedBridgeStage: null,
    bridgeFilters: {
      search: "",
      status: "all",
      trigger: "all",
      category: "all",
      channel: "all",
      delivery: "all",
      source: "all",
    },
    btFilters: {
      search: "",
      category: "all",
      type: "all",
      caseId: "all",
      severity: "all",
      sort: "desc",
    },
    activitySubTab: "feed",
    baselineLoaded: false,
    seenActivityUids: new Set(),
    newActivityUids: new Set(),
    actFilters: {
      search: "",
      source: "all",
      category: "all",
      channel: "all",
      recency: "all",
      severity: "all",
    },
  };

  const dom = {};
  let pollTimer = null;

  function foldGreek(text) {
    return String(text || "")
      .toLowerCase()
      .normalize("NFKD")
      .replace(/[\u0300-\u036f]/g, "")
      .replace(/ς/g, "σ");
  }

  function clearNode(node) {
    while (node.firstChild) {
      node.removeChild(node.firstChild);
    }
  }

  function el(tag, className, text) {
    const node = document.createElement(tag);
    if (className) {
      node.className = className;
    }
    if (text !== undefined && text !== null) {
      node.textContent = String(text);
    }
    return node;
  }

  function svgEl(tag, attrs, text) {
    const node = document.createElementNS(SVG_NS, tag);
    if (attrs) {
      for (const [k, v] of Object.entries(attrs)) {
        if (v !== undefined && v !== null) {
          node.setAttribute(k, String(v));
        }
      }
    }
    if (text !== undefined && text !== null) {
      node.textContent = String(text);
    }
    return node;
  }

  function formatDate(iso) {
    if (!iso) {
      return "—";
    }
    const d = new Date(iso);
    if (Number.isNaN(d.getTime())) {
      return String(iso);
    }
    return ATHENS_FMT.format(d);
  }

  function formatDateSec(iso) {
    if (!iso) {
      return "—";
    }
    const d = new Date(iso);
    if (Number.isNaN(d.getTime())) {
      return String(iso);
    }
    return ATHENS_FMT_SEC.format(d);
  }

  function formatBytes(bytes) {
    const n = Number(bytes);
    if (!Number.isFinite(n) || n < 0) {
      return "—";
    }
    if (n < 1024) {
      return `${n} B`;
    }
    if (n < 1024 * 1024) {
      return `${(n / 1024).toFixed(1)} KB`;
    }
    return `${(n / (1024 * 1024)).toFixed(2)} MB`;
  }

  function statusBadgeClass(status) {
    const allowed = new Set(["active", "expired", "superseded", "archived", "future", "forgotten"]);
    return "badge " + (allowed.has(status) ? "badge-" + status : "badge-archived");
  }

  function bridgeStatusBadgeClass(status) {
    const allowed = new Set([
      "active", "proposed", "blocked", "needs_recheck", "needs_rebind_review",
      "uncertain_sent", "completed", "cancelled", "expired",
    ]);
    return "badge " + (allowed.has(status) ? "badge-" + status : "badge-neutral");
  }

  const OPERATIONAL_BUCKET_LABELS = {
    actionable_scheduled: ["Ενεργό προγρ.", "badge-active"],
    awaiting_outcome_exhausted: ["Αναμονή έκβασης", "badge-warn"],
    uncertain_review: ["Αβέβαιη αποστολή", "badge-error"],
    held_or_blocked: ["Hold / Rebind", "badge-warn"],
    expired_or_archived: ["Ληγμένο / Αρχειοθ.", "badge-neutral"],
    completed: ["Ολοκληρωμένο", "badge-active"],
    cancelled: ["Ακυρωμένο", "badge-neutral"],
  };

  function operationalBucketOf(fu) {
    if (fu && fu.operational_bucket) {
      return fu.operational_bucket;
    }
    const st = (fu && fu.status) || "";
    if (st === "expired") return "expired_or_archived";
    if (st === "completed") return "completed";
    if (st === "cancelled") return "cancelled";
    if (fu && fu.has_restore_hold) return "held_or_blocked";
    if (st === "uncertain_sent" || (fu && fu.has_uncertain_attempt)) return "uncertain_review";
    if (fu && (fu.validity_expired || fu.deadline_expired || fu.policy_expired)) return "expired_or_archived";
    if (["proposed", "blocked", "needs_recheck", "needs_rebind_review"].includes(st) || (fu && fu.future_valid)) {
      return "held_or_blocked";
    }
    if (st === "active") {
      if (fu && fu.max_sends > 0 && fu.sends_count >= fu.max_sends) return "awaiting_outcome_exhausted";
      return "actionable_scheduled";
    }
    return "held_or_blocked";
  }

  function operationalBucketBadge(fu) {
    const key = operationalBucketOf(fu);
    const pair = OPERATIONAL_BUCKET_LABELS[key] || [key || "—", "badge-neutral"];
    return el("span", "badge " + pair[1], pair[0]);
  }

  function deliveryBadge(stateKey) {
    const pair = DELIVERY_LABELS[stateKey] || [stateKey || "—", "badge-neutral"];
    return el("span", "badge " + pair[1], pair[0]);
  }

  function sourceBadge(stateKey) {
    const pair = SOURCE_STATE_LABELS[stateKey] || [stateKey || "—", "badge-neutral"];
    return el("span", "badge " + pair[1], pair[0]);
  }

  function buildSyntheticDemoSnapshot() {
    const nowIso = "2026-12-18T19:30:00+02:00";
    const snap = {
      schema: 3,
      display_timezone: DISPLAY_TZ,
      scope: "Συνθετική επίδειξη • owner-wide desktop, telegram",
      verified_channels: ["desktop", "telegram"],
      fact_channels: { "channel-neutral": 7, telegram: 1, desktop: 1 },
      as_of: nowIso,
      statuses: { active: 6, expired: 1, superseded: 1, archived: 1, forgotten: 1 },
      facts: [
        {
          id: "demo-f1",
          entity_id: "ent-vortex",
          entity: "Vortex",
          attribute: "host",
          domain: "infrastructure",
          memory_type: "fact",
          slot_key: "vortex.host",
          content: "Το σύστημα Vortex φιλοξενείται στον εξυπηρετητή Atlas στην Αθήνα.",
          verification_state: "user_confirmed",
          confidence: 0.96,
          importance: 0.9,
          status: "active",
          effective_status: "active",
          revision: 2,
          valid_from: "2026-12-01T10:00:00+02:00",
          valid_until: null,
          created_at: "2026-12-01T10:00:00+02:00",
          updated_at: "2026-12-15T11:30:00+02:00",
          origin_channel: "desktop",
          provenance_source: "curator",
          recall_count: 5,
          last_recalled_at: "2026-12-18T10:00:00+02:00",
          superseded_by: null,
        },
        {
          id: "demo-f2",
          entity_id: "ent-atlas",
          entity: "Atlas",
          attribute: "gateway",
          domain: "infrastructure",
          memory_type: "fact",
          slot_key: "atlas.gateway",
          content: "Atlas uses gateway Cedar for encrypted tunnel routing.",
          verification_state: "user_confirmed",
          confidence: 0.93,
          importance: 0.85,
          status: "active",
          effective_status: "active",
          revision: 1,
          valid_from: "2026-12-02T09:00:00+02:00",
          valid_until: null,
          created_at: "2026-12-02T09:00:00+02:00",
          updated_at: "2026-12-14T16:10:00+02:00",
          origin_channel: "telegram",
          provenance_source: "curator",
          recall_count: 4,
          last_recalled_at: "2026-12-18T09:20:00+02:00",
          superseded_by: null,
        },
        {
          id: "demo-f3",
          entity_id: "ent-cedar",
          entity: "Cedar",
          attribute: "ssh_port",
          domain: "security",
          memory_type: "fact",
          slot_key: "cedar.ssh_port",
          content: "Gateway Cedar exposes administrative SSH on port 2222.",
          verification_state: "user_confirmed",
          confidence: 0.95,
          importance: 0.8,
          status: "active",
          effective_status: "active",
          revision: 1,
          valid_from: "2026-12-03T14:00:00+02:00",
          valid_until: null,
          created_at: "2026-12-03T14:00:00+02:00",
          updated_at: "2026-12-12T12:00:00+02:00",
          origin_channel: "desktop",
          provenance_source: "tool",
          recall_count: 3,
          last_recalled_at: "2026-12-17T18:00:00+02:00",
          superseded_by: null,
        },
        {
          id: "demo-f4",
          entity_id: "ent-juniper",
          entity: "Juniper",
          attribute: "dependency",
          domain: "deployments",
          memory_type: "relationship",
          slot_key: "",
          content: "To Juniper den trexei pia sto Elm.",
          verification_state: "user_confirmed",
          confidence: 0.91,
          importance: 0.75,
          status: "active",
          effective_status: "active",
          revision: 1,
          valid_from: "2026-12-10T08:00:00+02:00",
          valid_until: null,
          created_at: "2026-12-10T08:00:00+02:00",
          updated_at: "2026-12-10T08:00:00+02:00",
          origin_channel: "telegram",
          applicable_channel: "telegram",
          provenance_source: "curator",
          recall_count: 1,
          last_recalled_at: "2026-12-15T08:00:00+02:00",
          superseded_by: null,
        },
        {
          id: "demo-f5",
          entity_id: "ent-nimbus",
          entity: "Nimbus",
          attribute: "protocol",
          domain: "deployments",
          memory_type: "fact",
          slot_key: "nimbus.sync",
          content: "Η υπηρεσία Nimbus εξαρτάται από το Vega.",
          verification_state: "user_confirmed",
          confidence: 0.89,
          importance: 0.7,
          status: "active",
          effective_status: "active",
          revision: 1,
          valid_from: "2026-12-11T10:00:00+02:00",
          valid_until: null,
          created_at: "2026-12-11T10:00:00+02:00",
          updated_at: "2026-12-11T10:00:00+02:00",
          origin_channel: "desktop",
          provenance_source: "curator",
          recall_count: 2,
          last_recalled_at: null,
          superseded_by: null,
        },
        {
          id: "demo-f6",
          entity_id: "ent-orion",
          entity: "Ορίωνας",
          attribute: "schedule",
          domain: "personal",
          memory_type: "preference",
          slot_key: "orion.backup_window",
          content: "Ο Ορίωνας εκτελεί εβδομαδιαία αντίγραφα κάθε Κυριακή πρωί (απομονωμένη οντότητα).",
          verification_state: "user_confirmed",
          confidence: 0.88,
          importance: 0.65,
          status: "active",
          effective_status: "active",
          revision: 1,
          valid_from: "2026-12-05T09:00:00+02:00",
          valid_until: null,
          created_at: "2026-12-05T09:00:00+02:00",
          updated_at: "2026-12-05T09:00:00+02:00",
          origin_channel: "desktop",
          provenance_source: "curator",
          recall_count: 0,
          last_recalled_at: null,
          superseded_by: null,
        },
        {
          id: "demo-f1-old",
          entity_id: "ent-vortex",
          entity: "Vortex",
          attribute: "host",
          domain: "infrastructure",
          memory_type: "fact",
          slot_key: "vortex.host",
          content: "Το σύστημα Vortex φιλοξενούνταν στον παλαιό εξυπηρετητή Orion.",
          verification_state: "user_confirmed",
          confidence: 0.9,
          importance: 0.8,
          status: "superseded",
          effective_status: "superseded",
          revision: 1,
          valid_from: "2026-11-15T10:00:00+02:00",
          valid_until: "2026-12-01T10:00:00+02:00",
          created_at: "2026-11-15T10:00:00+02:00",
          updated_at: "2026-12-01T10:00:00+02:00",
          origin_channel: "desktop",
          provenance_source: "curator",
          recall_count: 2,
          last_recalled_at: null,
          superseded_by: "demo-f1",
        },
        {
          id: "demo-f7",
          entity_id: "ent-beacon",
          entity: "Beacon",
          attribute: "maintenance",
          domain: "infrastructure",
          memory_type: "temporary_state",
          slot_key: "",
          content: "Προσωρινή συντήρηση στον κόμβο Beacon έως 2026-12-12.",
          verification_state: "user_confirmed",
          confidence: 0.85,
          importance: 0.5,
          status: "active",
          effective_status: "expired",
          revision: 1,
          valid_from: "2026-12-11T09:00:00+02:00",
          valid_until: "2026-12-12T23:59:59+02:00",
          created_at: "2026-12-11T09:00:00+02:00",
          updated_at: "2026-12-11T09:00:00+02:00",
          origin_channel: "telegram",
          provenance_source: "curator",
          recall_count: 1,
          last_recalled_at: null,
          superseded_by: null,
        },
        {
          id: "demo-f8",
          entity_id: "ent-solstice",
          entity: "Solstice",
          attribute: "note",
          domain: "notes",
          memory_type: "fact",
          slot_key: "",
          content: "Παλαιά σημείωση δοκιμών Solstice (αρχειοθετημένη).",
          verification_state: "assistant_inferred",
          confidence: 0.65,
          importance: 0.35,
          status: "archived",
          effective_status: "archived",
          revision: 1,
          valid_from: "2026-10-01T12:00:00+02:00",
          valid_until: null,
          created_at: "2026-10-01T12:00:00+02:00",
          updated_at: "2026-10-01T12:00:00+02:00",
          origin_channel: "desktop",
          provenance_source: "curator",
          recall_count: 0,
          last_recalled_at: null,
          superseded_by: null,
        },
      ],
      relations: [
        {
          id: "demo-r1", subject_entity_id: "ent-vortex", subject_name: "Vortex", predicate: "hosted_on",
          object_entity_id: "ent-atlas", object_name: "Atlas", polarity: "positive", confidence: 0.96,
          status: "active", effective_status: "active", applicable_channel: "",
          source_fact_id: "demo-f1", valid_from: "2026-12-15T11:30:00+02:00", valid_until: null,
        },
        {
          id: "demo-r2", subject_entity_id: "ent-atlas", subject_name: "Atlas", predicate: "uses",
          object_entity_id: "ent-cedar", object_name: "Cedar", polarity: "positive", confidence: 0.93,
          status: "active", effective_status: "active", applicable_channel: "",
          source_fact_id: "demo-f2", valid_from: "2026-12-14T16:10:00+02:00", valid_until: null,
        },
        {
          id: "demo-r3", subject_entity_id: "ent-juniper", subject_name: "Juniper", predicate: "runs_on",
          object_entity_id: "ent-elm", object_name: "Elm", polarity: "negated", confidence: 0.91,
          status: "active", effective_status: "active", applicable_channel: "telegram",
          source_fact_id: "demo-f4", valid_from: "2026-12-10T08:00:00+02:00", valid_until: null,
        },
        {
          id: "demo-r4", subject_entity_id: "ent-nimbus", subject_name: "Nimbus", predicate: "depends_on",
          object_entity_id: "ent-vega", object_name: "Vega", polarity: "positive", confidence: 0.89,
          status: "active", effective_status: "active", applicable_channel: "",
          source_fact_id: "demo-f5", valid_from: "2026-12-11T10:00:00+02:00", valid_until: null,
        },
      ],
      historical_relations: [
        {
          id: "demo-r-old", subject_entity_id: "ent-vortex", subject_name: "Vortex", predicate: "hosted_on",
          object_entity_id: "ent-orion", object_name: "Ορίωνας", polarity: "positive", confidence: 0.9,
          status: "superseded", effective_status: "superseded", applicable_channel: "",
          source_fact_id: "demo-f1-old", valid_from: "2026-11-15T10:00:00+02:00", valid_until: "2026-12-01T10:00:00+02:00",
        },
      ],
      relationship_quality: {
        counts: {
          proposed: 8, validated: 5, evidence_validated: 5, persisted: 4, unchanged: 1,
          rejected_evidence: 2, rejected_conflict: 1, recalled_1_hop: 3, recalled_2_hop: 1,
        },
        other_counts: {},
        sample_size: 8,
        small_sample: true,
        evidence_rejection_rate: 0.25,
        evidence_validation_rate: 0.625,
        rate_denominator: "proposed",
        rate_note: "Υπολογίζονται μόνο ποσοστά με συμβατό παρονομαστή (proposed).",
      },
      relationship_daily_trends: [
        { day: "2026-12-16", counts: { proposed: 3, evidence_validated: 2, persisted: 2, rejected_evidence: 1 } },
        { day: "2026-12-17", counts: { proposed: 2, evidence_validated: 2, persisted: 1, rejected_conflict: 1 } },
        { day: "2026-12-18", counts: { proposed: 3, evidence_validated: 1, persisted: 1, rejected_evidence: 1, recalled_1_hop: 3, recalled_2_hop: 1 } },
      ],
      recall_telemetry: {
        available_fields: [
          "facts.recall_count", "facts.last_recalled_at",
          "curator_metrics.relationship:recalled_1_hop", "curator_metrics.relationship:recalled_2_hop",
        ],
        unavailable_fields: [
          "per_turn_retrieved_fact_ids", "retrieval_method", "semantic_and_lexical_scores",
          "traversed_relationship_paths", "ranking_and_selection_outcomes",
        ],
        facts_recalled_count: 6,
        total_recall_hits: 16,
        last_recalled_at: "2026-12-18T10:00:00+02:00",
        recalled_1_hop: 3,
        recalled_2_hop: 1,
        recent_recalled: [
          { id: "demo-f1", entity: "Vortex", memory_type: "fact", applicable_channel: "", origin_channel: "desktop", effective_status: "active", recall_count: 5, last_recalled_at: "2026-12-18T10:00:00+02:00", content_preview: "Το σύστημα Vortex φιλοξενείται στον εξυπηρετητή Atlas στην Αθήνα." },
          { id: "demo-f2", entity: "Atlas", memory_type: "fact", applicable_channel: "", origin_channel: "telegram", effective_status: "active", recall_count: 4, last_recalled_at: "2026-12-18T09:20:00+02:00", content_preview: "Atlas uses gateway Cedar for encrypted tunnel routing." },
        ],
        top_recalled: [
          { id: "demo-f1", entity: "Vortex", memory_type: "fact", applicable_channel: "", origin_channel: "desktop", effective_status: "active", recall_count: 5, last_recalled_at: "2026-12-18T10:00:00+02:00", content_preview: "Το σύστημα Vortex φιλοξενείται στον εξυπηρετητή Atlas στην Αθήνα." },
          { id: "demo-f2", entity: "Atlas", memory_type: "fact", applicable_channel: "", origin_channel: "telegram", effective_status: "active", recall_count: 4, last_recalled_at: "2026-12-18T09:20:00+02:00", content_preview: "Atlas uses gateway Cedar for encrypted tunnel routing." },
        ],
      },
      live_activity: [
        { uid: "demo-act-1", ts: "2026-12-18T19:20:00+02:00", source_group: "relationships", category: "relationship_validation", event_type: "relationship:rejected_evidence", severity: "warning", channel: "profile", actor: "curator_metrics", summary: "relationship:rejected_evidence (ops_applied=1)", fact_id: null, followup_id: null, detail: { ops_applied: 1 } },
        { uid: "demo-act-2", ts: "2026-12-18T18:01:22+02:00", source_group: "bridge", category: "bridge_delivery", event_type: "LATE_DELIVERY_EVIDENCE_RECORDED", severity: "warning", channel: "telegram", actor: "worker", summary: "Επιβεβαίωση tunnel routing gateway Cedar", fact_id: "demo-f2", followup_id: "demo-fu-2", detail: { error_code: "transport_timeout" } },
        { uid: "demo-act-3", ts: "2026-12-18T12:00:15+02:00", source_group: "bridge", category: "bridge_delivery", event_type: "SENT", severity: "info", channel: "channel-neutral", actor: "worker", summary: "Έλεγχος μετεγκατάστασης Vortex στον Atlas", fact_id: "demo-f1", followup_id: "demo-fu-1", detail: { message_id: "tg-msg-9001" } },
        { uid: "demo-act-4", ts: "2026-12-15T11:30:00+02:00", source_group: "memory", category: "relationship_enrichment", event_type: "RELATIONSHIP_ENRICHMENT", severity: "info", channel: "channel-neutral", actor: "curator", summary: "[Vortex] Το σύστημα Vortex φιλοξενείται στον εξυπηρετητή Atlas στην Αθήνα.", fact_id: "demo-f1", followup_id: null, detail: {} },
      ],
      events: [
        { id: 105, ts: "2026-12-15T11:30:00+02:00", action: "RELATIONSHIP_ENRICHMENT", target_id: "demo-f1", source: "curator" },
        { id: 104, ts: "2026-12-14T16:10:00+02:00", action: "ADD", target_id: "demo-f2", source: "curator" },
        { id: 103, ts: "2026-12-12T12:00:00+02:00", action: "ADD", target_id: "demo-f3", source: "tool" },
        { id: 102, ts: "2026-12-11T10:00:00+02:00", action: "ADD", target_id: "demo-f5", source: "curator" },
        { id: 101, ts: "2026-12-10T08:00:00+02:00", action: "ADD", target_id: "demo-f4", source: "curator" },
        { id: 100, ts: "2026-12-01T10:00:00+02:00", action: "UPDATE", target_id: "demo-f1", source: "curator" },
      ],
      metrics: [
        { outcome: "ok", count: 42, avg_ms: 810.4, ops: 18 },
        { outcome: "noop", count: 19, avg_ms: 640.2, ops: 0 },
        { outcome: "timeout", count: 1, avg_ms: 4500.0, ops: 0 },
      ],
      relationship_outcomes: {
        proposed: 8, validated: 5, evidence_validated: 5, persisted: 4, unchanged: 1,
        rejected_evidence: 2, rejected_conflict: 1, superseded: 1, recalled_1_hop: 3, recalled_2_hop: 1,
      },
      relationship_statuses: { active: 4, superseded: 1, forgotten: 1 },
      truncated: false,
      relationships_truncated: false,
      duration_ms: 0.4,
      recall_traces: {
        status: "ok",
        reason: null,
        tracing_authorized: true,
        tracing_state: "enabled_with_traces",
        db_present: true,
        schema_version: "2",
        retention_cap: 500,
        db_size_bytes: 36864,
        trace_storage_bytes: 3540,
        excluded_traces_count: 0,
        redacted_items_total: 1,
        score_definitions: {
          score: "Υβριδική σύνθετη βαθμολογία (dense_score * 0.72 + min(0.20, rrf * 6.0) + importance * 0.05 + boost). Δεν είναι ποσοστό βεβαιότητας.",
          dense_score: "Ακατέργαστη ομοιότητα συνημιτόνου MPNet ONNX.",
          fts_rank: "Θέση κατάταξης BM25 από το FTS5 (0-based, null αν δεν ταιριάζει).",
          exact_id_hits: "Πλήθος αυστηρών αναγνωριστικών κωδικών που βρέθηκαν αυτούσια.",
        },
        traces: [
          {
            trace_id: "rt_demo_2hop_01",
            ts_utc: "2026-12-18T17:10:12+00:00",
            ts_athens: "2026-12-18T19:10:12+02:00",
            date_athens: "2026-12-18",
            authorized_channel: "telegram",
            entry_point: "prefetch",
            scoring_version: "hybrid_v1",
            strategies: ["greeklish_norm", "dense", "fts5", "hybrid", "bounded_2hop"],
            candidates: [
              { fact_id: "demo-f1", rank: 1, score: 0.6421, dense_score: 0.618, fts_rank: 0, exact_id_hits: 0, is_bridge: false, hop: 0, stage: "dense_fts", selected: true, entity: "Vortex", memory_type: "fact", applicable_channel: "", effective_status: "active", content_preview: "Το σύστημα Vortex φιλοξενείται στον εξυπηρετητή Atlas στην Αθήνα." },
              { fact_id: "demo-f2", rank: 2, score: 0.4812, dense_score: 0.442, fts_rank: 1, exact_id_hits: 0, is_bridge: false, hop: 0, stage: "dense_fts", selected: true, entity: "Atlas", memory_type: "fact", applicable_channel: "", effective_status: "active", content_preview: "Atlas uses gateway Cedar for encrypted tunnel routing." },
            ],
            rejections: [
              { fact_id: "demo-f4", reason_code: "precision", stage: "gate_select", entity: "Juniper", content_preview: "Juniper does not run on Elm." },
            ],
            traversed_edges: [
              { rel_id: "demo-r1", source_fact_id: "demo-f1", anchor_fact_id: "demo-f1", target_fact_id: "demo-f2", subject_entity_id: "ent-vortex", object_entity_id: "ent-atlas", subject_name: "Vortex", object_name: "Atlas", predicate: "hosted_on", polarity: "positive", effective_status: "active", direction: "outgoing", hop_depth: 1, stage: "bounded_2hop", stages: ["bounded_2hop"], selected: true, selected_stage: "bounded_2hop", source_preview: "Το σύστημα Vortex φιλοξενείται στον εξυπηρετητή Atlas στην Αθήνα." },
              { rel_id: "demo-r2", source_fact_id: "demo-f2", anchor_fact_id: "demo-f1", target_fact_id: "demo-f2", subject_entity_id: "ent-atlas", object_entity_id: "ent-cedar", subject_name: "Atlas", object_name: "Cedar", predicate: "routes_via", polarity: "positive", effective_status: "active", direction: "outgoing", hop_depth: 2, stage: "bounded_2hop", stages: ["bounded_2hop"], selected: true, selected_stage: "bounded_2hop", source_preview: "Atlas uses gateway Cedar for encrypted tunnel routing." },
            ],
            selected_facts: [
              { fact_id: "demo-f1", entity: "Vortex", memory_type: "fact", applicable_channel: "", effective_status: "active", content_preview: "Το σύστημα Vortex φιλοξενείται στον εξυπηρετητή Atlas στην Αθήνα." },
              { fact_id: "demo-f2", entity: "Atlas", memory_type: "fact", applicable_channel: "", effective_status: "active", content_preview: "Atlas uses gateway Cedar for encrypted tunnel routing." },
            ],
            selected_count: 2,
            hop_1_count: 1,
            hop_2_count: 1,
            max_hop: 2,
            context_inclusion: "prefetch_injected",
            stage_timings_ms: { query_prep_ms: 14.2, dense_fts_ms: 5.8, structured_expand_ms: 1.9, gate_select_ms: 0.7, bounded_expand_ms: 3.1, format_ms: 0.4 },
            total_latency_ms: 26.8,
            redacted_items_count: 0,
            redacted_only: false,
            payload_bytes: 1840,
          },
          {
            trace_id: "rt_demo_1hop_02",
            ts_utc: "2026-12-18T14:40:00+00:00",
            ts_athens: "2026-12-18T16:40:00+02:00",
            date_athens: "2026-12-18",
            authorized_channel: "desktop",
            entry_point: "prefetch",
            scoring_version: "hybrid_v1",
            strategies: ["dense", "fts5", "hybrid", "structured_1hop"],
            candidates: [
              { fact_id: "demo-f5", rank: 1, score: 0.715, dense_score: 0.692, fts_rank: 0, exact_id_hits: 0, is_bridge: false, hop: 0, stage: "dense_fts", selected: true, entity: "Nimbus", memory_type: "fact", applicable_channel: "", effective_status: "active", content_preview: "Nimbus depends on Vega." },
            ],
            rejections: [
              { fact_id: "demo-f3", reason_code: "below_confidence_floor", stage: "gate_select", entity: "Cedar", content_preview: "Cedar gateway certificate renewal." },
            ],
            traversed_edges: [
              { rel_id: "demo-r4", source_fact_id: "demo-f5", anchor_fact_id: "demo-f5", target_fact_id: "demo-f5", subject_entity_id: "ent-nimbus", object_entity_id: "ent-vega", subject_name: "Nimbus", object_name: "Vega", predicate: "depends_on", polarity: "positive", effective_status: "active", direction: "outgoing", hop_depth: 1, stage: "structured_1hop", stages: ["structured_1hop"], selected: true, selected_stage: "structured_1hop", source_preview: "Nimbus depends on Vega." },
            ],
            selected_facts: [
              { fact_id: "demo-f5", entity: "Nimbus", memory_type: "fact", applicable_channel: "", effective_status: "active", content_preview: "Nimbus depends on Vega." },
            ],
            selected_count: 1,
            hop_1_count: 1,
            hop_2_count: 0,
            max_hop: 1,
            context_inclusion: "prefetch_injected",
            stage_timings_ms: { query_prep_ms: 11.4, dense_fts_ms: 4.1, structured_expand_ms: 1.5, gate_select_ms: 0.6, bounded_expand_ms: null, format_ms: 0.3 },
            total_latency_ms: 18.2,
            redacted_items_count: 1,
            redacted_only: false,
            payload_bytes: 1290,
          },
        ],
        quality_dashboard: {
          sample_size: 2,
          observation_period: { first_ts: "2026-12-18T16:40:00+02:00", last_ts: "2026-12-18T19:10:12+02:00", span_hours: 2.5 },
          recall_frequency_per_day: 19.2,
          zero_result_tracking: "untracked_non_empty_only",
          zero_result_count: null,
          zero_result_denominator: null,
          zero_result_rate: null,
          redacted_selection_count: 0,
          candidate_to_selection: { total_candidates: 3, total_selected: 3, ratio: 1.0 },
          strategy_distribution: { dense: 2, fts5: 2, hybrid: 2, greeklish_norm: 1, bounded_2hop: 1, structured_1hop: 1 },
          hop_usage: { traces_with_1hop: 2, traces_with_2hop: 1, total_1hop_edges: 2, total_2hop_edges: 1 },
          latency_ms: { median: 22.5, p95: 26.37, min: 18.2, max: 26.8 },
          filtering_reasons: { precision: 1, below_confidence_floor: 1 },
          relationship_outcomes: { traces_with_traversal: 2, traces_with_selected_edges: 2, traces_with_aborted_overflow: 0, total_traversed_edges: 3, total_selected_edges: 3, total_unselected_edges: 0 },
          traces_with_redactions: 1,
          accuracy_disclaimer: "Η συχνότητα ανάκλησης, η καθυστέρηση και ο λόγος επιλογής δεν αποτελούν απόδειξη πραγματικής ορθότητας ή εσωτερικής χρήσης από το LLM. Οι ανακλήσεις με μηδενικά αποτελέσματα δεν αποθηκεύονται, οπότε ο ρυθμός μηδενικών αποτελεσμάτων δεν μετράται.",
        },
      },
      bridge: {
        status: "ok",
        schema: 6,
        display_timezone: DISPLAY_TZ,
        scope: "Συνθετική επίδειξη • φανταστικά δεδομένα",
        as_of: nowIso,
        independent_snapshot: true,
        db_health: { quick_check: "ok", size_bytes: 262144, wal_present: true, file_mtime: nowIso },
        operational_mode: {
          available: true,
          mode: "live",
          continuous: true,
          pilot_remaining_dms: null,
          pilot_exhausted: false,
          policy_hash_matched: true,
          plugin_enabled: true,
          channel: "telegram",
          language: "el",
          cron_enabled: true,
          live_delivery_enabled: true,
          continuous_delivery_enabled: true,
          show_notification_details: true,
          show_notification_questions: true,
          automatic_status: "enabled",
          automatic_level: 3,
          automatic_ceiling: 3,
          automatic_include_unscoped: true,
          quiet_hours: { start: 0, end: 8, timezone: DISPLAY_TZ },
          cooldown_minutes: 0,
          warnings: [],
        },
        cron: {
          available: true,
          job_id: "demo-cron",
          name: "Astakos Follow-up Bridge (demo)",
          schedule_display: "*/5 * * * *",
          enabled: true,
          state: "scheduled",
          paused: false,
          paused_reason: null,
          timezone: DISPLAY_TZ,
          last_run_at: "2026-12-18T19:25:12+02:00",
          next_run_at: "2026-12-18T19:35:00+02:00",
          last_status: "ok",
          failure_streak: 0,
          last_run_silent: true,
          has_error: false,
          last_execution: {
            status: "completed",
            started_at: "2026-12-18T19:25:12+02:00",
            finished_at: "2026-12-18T19:25:14+02:00",
            scheduled_instant: "2026-12-18T19:25:00+02:00",
            delivery_outcome: "suppressed",
            has_error: false,
          },
        },
        statuses: { active: 2, uncertain_sent: 1, needs_rebind_review: 1, completed: 1, cancelled: 1 },
        operational_buckets: {
          actionable_scheduled: 2,
          awaiting_outcome_exhausted: 0,
          uncertain_review: 1,
          held_or_blocked: 1,
          expired_or_archived: 0,
          completed: 1,
          cancelled: 1,
        },
        followups: [
          {
            id: "demo-fu-1",
            visibility: "user_private",
            origin_channel: "desktop",
            delivery_channel: "telegram",
            status: "active",
            operational_bucket: "actionable_scheduled",
            budget_exhausted: false,
            policy_expired: false,
            is_open: true,
            close_reason: "",
            closed_from_channel: "",
            title: "Έλεγχος μετεγκατάστασης Vortex στον Atlas",
            title_redacted: false,
            trigger_kind: "scheduled_recheck",
            timezone: DISPLAY_TZ,
            next_eval_at: "2026-12-18T21:00:00+02:00",
            deadline: "2026-12-20T20:00:00+02:00",
            is_due: false,
            sends_count: 1,
            max_sends: 2,
            backoff_step: 0,
            last_sent_at: "2026-12-18T12:00:15+02:00",
            last_sent_msg_id: "tg-msg-9001",
            last_sent_fact_id: "demo-f1",
            last_sent_revision: 2,
            last_sent_summary: "Ενημέρωση για επιβεβαίωση μετεγκατάστασης.",
            latest_delivery_state: "confirmed",
            attempt_count: 1,
            receipt_evidence_count: 0,
            has_active_lease: false,
            lease_until: null,
            lease_generation: 2,
            has_restore_hold: false,
            state_version: 5,
            source_authorized: true,
            source_fact_accessible: true,
            source_state: "bound_current",
            bound_fact_id: "demo-f1",
            bound_revision: 2,
            bound_slot_key: "vortex.host",
            bound_entity: "Vortex",
            bound_attribute: "host",
            bound_valid_from: "2026-12-01T10:00:00+02:00",
            bound_valid_until: null,
            source_fact_effective_status: "active",
            source_fact_current_revision: 2,
            source_superseded_by: null,
            root_fact_id: "demo-f1-old",
            dependency_followup_id: null,
            dependency_fact_id: null,
            condition: { category: "commitment", bridge_m4_review: true, bridge_m4_enrollment: "auto", event_policy_expiry: null, binding_field_path: null, has_dependency_rule: false },
            fact_links: [
              { role: "primary", fact_id: "demo-f1", accessible: true, ref_state: "authorized", linked_revision: 2, current_revision: 2, fact_effective_status: "active", linked_at: "2026-12-15T11:32:00+02:00" },
              { role: "previous_version", fact_id: "demo-f1-old", accessible: true, ref_state: "authorized", linked_revision: 1, current_revision: 1, fact_effective_status: "superseded", linked_at: "2026-12-01T10:05:00+02:00" },
            ],
            candidate: { id: "cand-demo-1", decision: "enrolled", reason: "policy_recheck", category: "commitment", semantic: "followup_v1", classifier: "v2", schedule_policy: "default_24h", trigger_kind: "scheduled_recheck", next_eval_at: "2026-12-18T12:00:00+02:00", deadline: "2026-12-20T20:00:00+02:00", created_at: "2026-12-15T11:31:00+02:00", updated_at: "2026-12-15T11:32:00+02:00" },
            created_at: "2026-12-15T11:32:00+02:00",
            updated_at: "2026-12-18T12:00:15+02:00",
          },
          {
            id: "demo-fu-2",
            visibility: "user_private",
            origin_channel: "telegram",
            delivery_channel: "telegram",
            status: "uncertain_sent",
            is_open: true,
            close_reason: "",
            closed_from_channel: "",
            title: "Επιβεβαίωση tunnel routing gateway Cedar",
            title_redacted: false,
            trigger_kind: "waiting_external",
            timezone: DISPLAY_TZ,
            next_eval_at: "2026-12-18T18:00:00+02:00",
            deadline: "2026-12-21T20:00:00+02:00",
            is_due: true,
            sends_count: 1,
            max_sends: 2,
            backoff_step: 1,
            last_sent_at: null,
            last_sent_msg_id: null,
            last_sent_fact_id: null,
            last_sent_revision: null,
            last_sent_summary: "",
            latest_delivery_state: "uncertain_unconfirmed",
            attempt_count: 1,
            receipt_evidence_count: 1,
            has_active_lease: false,
            lease_until: null,
            lease_generation: 3,
            has_restore_hold: false,
            state_version: 4,
            source_authorized: true,
            source_fact_accessible: true,
            source_state: "bound_current",
            bound_fact_id: "demo-f2",
            bound_revision: 1,
            bound_slot_key: "atlas.gateway",
            bound_entity: "Atlas",
            bound_attribute: "gateway",
            bound_valid_from: "2026-12-02T09:00:00+02:00",
            bound_valid_until: null,
            source_fact_effective_status: "active",
            source_fact_current_revision: 1,
            source_superseded_by: null,
            root_fact_id: "demo-f2",
            dependency_followup_id: null,
            dependency_fact_id: null,
            condition: { category: "reply", bridge_m4_review: true, bridge_m4_enrollment: "auto", event_policy_expiry: null, binding_field_path: null, has_dependency_rule: false },
            fact_links: [{ role: "primary", fact_id: "demo-f2", accessible: true, ref_state: "authorized", linked_revision: 1, current_revision: 1, fact_effective_status: "active", linked_at: "2026-12-14T16:15:00+02:00" }],
            candidate: { id: "cand-demo-2", decision: "enrolled", reason: "policy_recheck", category: "reply", semantic: "followup_v1", classifier: "v2", schedule_policy: "default_48h", trigger_kind: "waiting_external", next_eval_at: "2026-12-18T18:00:00+02:00", deadline: "2026-12-21T20:00:00+02:00", created_at: "2026-12-14T16:12:00+02:00", updated_at: "2026-12-14T16:15:00+02:00" },
            created_at: "2026-12-14T16:15:00+02:00",
            updated_at: "2026-12-18T18:01:05+02:00",
          },
          {
            id: "demo-fu-3",
            visibility: "user_private",
            origin_channel: "desktop",
            delivery_channel: "telegram",
            status: "needs_rebind_review",
            is_open: true,
            close_reason: "",
            closed_from_channel: "",
            title: "Αναθεώρηση μετά από split εξάρτησης Nimbus",
            title_redacted: false,
            trigger_kind: "dependency_gate",
            timezone: DISPLAY_TZ,
            next_eval_at: "2026-12-19T10:00:00+02:00",
            deadline: null,
            is_due: false,
            sends_count: 0,
            max_sends: 2,
            backoff_step: 0,
            last_sent_at: null,
            last_sent_msg_id: null,
            last_sent_fact_id: null,
            last_sent_revision: null,
            last_sent_summary: "",
            latest_delivery_state: "scheduled",
            attempt_count: 0,
            receipt_evidence_count: 0,
            has_active_lease: false,
            lease_until: null,
            lease_generation: 1,
            has_restore_hold: false,
            state_version: 3,
            source_authorized: true,
            source_fact_accessible: true,
            source_state: "revision_changed",
            bound_fact_id: "demo-f5",
            bound_revision: 1,
            bound_slot_key: "nimbus.sync",
            bound_entity: "Nimbus",
            bound_attribute: "protocol",
            bound_valid_from: "2026-12-11T10:00:00+02:00",
            bound_valid_until: null,
            source_fact_effective_status: "active",
            source_fact_current_revision: 1,
            source_superseded_by: null,
            root_fact_id: "demo-f5",
            dependency_followup_id: "demo-fu-1",
            dependency_fact_id: "demo-f1",
            condition: { category: "dependency", bridge_m4_review: true, bridge_m4_enrollment: "auto", event_policy_expiry: null, binding_field_path: "sync.target", has_dependency_rule: true },
            fact_links: [
              { role: "primary", fact_id: "demo-f5", accessible: true, ref_state: "authorized", linked_revision: 1, current_revision: 1, fact_effective_status: "active", linked_at: "2026-12-11T10:05:00+02:00" },
              { role: "split_candidate", fact_id: "demo-f4", accessible: true, ref_state: "authorized", linked_revision: 1, current_revision: 1, fact_effective_status: "active", linked_at: "2026-12-17T14:00:00+02:00" },
              { role: "merged_source", fact_id: null, accessible: false, ref_state: "missing_or_unauthorized", linked_revision: 1, current_revision: null, fact_effective_status: null, linked_at: "2026-12-17T14:00:00+02:00" },
            ],
            candidate: null,
            created_at: "2026-12-11T10:05:00+02:00",
            updated_at: "2026-12-17T14:00:00+02:00",
          },
          {
            id: "demo-fu-4",
            visibility: "user_private",
            origin_channel: "desktop",
            delivery_channel: "telegram",
            status: "completed",
            is_open: false,
            close_reason: "confirmed_completion",
            closed_from_channel: "telegram",
            title: "Ολοκληρωμένος έλεγχος θύρας SSH Cedar",
            title_redacted: false,
            trigger_kind: "deadline_no_reply",
            timezone: DISPLAY_TZ,
            next_eval_at: "2026-12-16T09:00:00+02:00",
            deadline: "2026-12-18T09:00:00+02:00",
            is_due: false,
            sends_count: 1,
            max_sends: 2,
            backoff_step: 0,
            last_sent_at: "2026-12-16T09:05:00+02:00",
            last_sent_msg_id: "tg-msg-8812",
            last_sent_fact_id: "demo-f3",
            last_sent_revision: 1,
            last_sent_summary: "Επιβεβαιώθηκε το άνοιγμα θύρας 2222.",
            latest_delivery_state: "confirmed",
            attempt_count: 2,
            receipt_evidence_count: 0,
            has_active_lease: false,
            lease_until: null,
            lease_generation: 2,
            has_restore_hold: false,
            state_version: 5,
            source_authorized: true,
            source_fact_accessible: true,
            source_state: "bound_current",
            bound_fact_id: "demo-f3",
            bound_revision: 1,
            bound_slot_key: "cedar.ssh_port",
            bound_entity: "Cedar",
            bound_attribute: "ssh_port",
            bound_valid_from: "2026-12-03T14:00:00+02:00",
            bound_valid_until: null,
            source_fact_effective_status: "active",
            source_fact_current_revision: 1,
            source_superseded_by: null,
            root_fact_id: "demo-f3",
            dependency_followup_id: null,
            dependency_fact_id: null,
            condition: { category: "task", bridge_m4_review: true, bridge_m4_enrollment: "auto", event_policy_expiry: null, binding_field_path: null, has_dependency_rule: false },
            fact_links: [{ role: "primary", fact_id: "demo-f3", accessible: true, ref_state: "authorized", linked_revision: 1, current_revision: 1, fact_effective_status: "active", linked_at: "2026-12-12T12:10:00+02:00" }],
            candidate: { id: "cand-demo-4", decision: "enrolled", reason: "explicit_schedule", category: "task", semantic: "followup_v1", classifier: "v2", schedule_policy: "explicit", trigger_kind: "deadline_no_reply", next_eval_at: "2026-12-16T09:00:00+02:00", deadline: "2026-12-18T09:00:00+02:00", created_at: "2026-12-12T12:05:00+02:00", updated_at: "2026-12-12T12:10:00+02:00" },
            created_at: "2026-12-12T12:10:00+02:00",
            updated_at: "2026-12-16T10:20:00+02:00",
          },
          {
            id: "demo-fu-5",
            visibility: "user_private",
            origin_channel: "desktop",
            delivery_channel: "telegram",
            status: "active",
            is_open: true,
            close_reason: "",
            closed_from_channel: "",
            title: null,
            title_redacted: true,
            trigger_kind: "scheduled_recheck",
            timezone: DISPLAY_TZ,
            next_eval_at: "2026-12-19T14:00:00+02:00",
            deadline: null,
            is_due: false,
            sends_count: 0,
            max_sends: 2,
            backoff_step: 0,
            last_sent_at: null,
            last_sent_msg_id: null,
            last_sent_fact_id: null,
            last_sent_revision: null,
            last_sent_summary: "",
            latest_delivery_state: "scheduled",
            attempt_count: 0,
            receipt_evidence_count: 0,
            has_active_lease: false,
            lease_until: null,
            lease_generation: 0,
            has_restore_hold: false,
            state_version: 1,
            source_authorized: false,
            source_fact_accessible: false,
            source_state: "missing_or_unauthorized",
            bound_fact_id: null,
            bound_revision: 1,
            bound_slot_key: "",
            bound_entity: "",
            bound_attribute: "",
            bound_valid_from: null,
            bound_valid_until: null,
            source_fact_effective_status: null,
            source_fact_current_revision: null,
            source_superseded_by: null,
            root_fact_id: null,
            dependency_followup_id: null,
            dependency_fact_id: null,
            condition: { category: "recheck", bridge_m4_review: true, bridge_m4_enrollment: "auto", event_policy_expiry: null, binding_field_path: null, has_dependency_rule: false },
            fact_links: [{ role: "primary", fact_id: null, accessible: false, ref_state: "missing_or_unauthorized", linked_revision: 1, current_revision: null, fact_effective_status: null, linked_at: "2026-12-15T09:00:00+02:00" }],
            candidate: null,
            created_at: "2026-12-15T09:00:00+02:00",
            updated_at: "2026-12-15T09:00:00+02:00",
          },
          {
            id: "demo-fu-6",
            visibility: "global",
            origin_channel: "desktop",
            delivery_channel: "telegram",
            status: "cancelled",
            is_open: false,
            close_reason: "fact_validity_expired",
            closed_from_channel: "",
            title: "Συντήρηση κόμβου Beacon (έληξε)",
            title_redacted: false,
            trigger_kind: "scheduled_recheck",
            timezone: DISPLAY_TZ,
            next_eval_at: "2026-12-13T10:00:00+02:00",
            deadline: "2026-12-13T20:00:00+02:00",
            is_due: false,
            sends_count: 0,
            max_sends: 1,
            backoff_step: 0,
            last_sent_at: null,
            last_sent_msg_id: null,
            last_sent_fact_id: null,
            last_sent_revision: null,
            last_sent_summary: "",
            latest_delivery_state: "none",
            attempt_count: 0,
            receipt_evidence_count: 0,
            has_active_lease: false,
            lease_until: null,
            lease_generation: 0,
            has_restore_hold: false,
            state_version: 2,
            source_authorized: true,
            source_fact_accessible: true,
            source_state: "expired",
            bound_fact_id: "demo-f7",
            bound_revision: 1,
            bound_slot_key: "",
            bound_entity: "Beacon",
            bound_attribute: "maintenance",
            bound_valid_from: "2026-12-11T09:00:00+02:00",
            bound_valid_until: "2026-12-12T23:59:59+02:00",
            source_fact_effective_status: "expired",
            source_fact_current_revision: 1,
            source_superseded_by: null,
            root_fact_id: "demo-f7",
            dependency_followup_id: null,
            dependency_fact_id: null,
            condition: { category: "repair", bridge_m4_review: false, bridge_m4_enrollment: null, event_policy_expiry: null, binding_field_path: null, has_dependency_rule: false },
            fact_links: [{ role: "primary", fact_id: "demo-f7", accessible: true, ref_state: "authorized", linked_revision: 1, current_revision: 1, fact_effective_status: "expired", linked_at: "2026-12-11T09:05:00+02:00" }],
            candidate: null,
            created_at: "2026-12-11T09:05:00+02:00",
            updated_at: "2026-12-13T00:05:00+02:00",
          },
        ],
        upcoming_actions: [
          { followup_id: "demo-fu-1", title: "Έλεγχος μετεγκατάστασης Vortex στον Atlas", title_redacted: false, status: "active", operational_bucket: "actionable_scheduled", trigger_kind: "scheduled_recheck", delivery_channel: "telegram", next_eval_at: "2026-12-18T21:00:00+02:00", deadline: "2026-12-20T20:00:00+02:00", is_due: false, sends_count: 1, max_sends: 2, latest_delivery_state: "confirmed", source_authorized: true },
          { followup_id: "demo-fu-5", title: null, title_redacted: true, status: "active", operational_bucket: "actionable_scheduled", trigger_kind: "scheduled_recheck", delivery_channel: "telegram", next_eval_at: "2026-12-19T14:00:00+02:00", deadline: null, is_due: false, sends_count: 0, max_sends: 2, latest_delivery_state: "scheduled", source_authorized: false },
        ],
        attempts: [
          { attempt_id: "att-demo-2", followup_id: "demo-fu-2", bound_fact_id: "demo-f2", bound_revision: 1, target_channel: "telegram", status: "uncertain", delivery_state: "uncertain_unconfirmed", message_id: null, error_code: "timeout", created_at: "2026-12-18T18:00:30+02:00", finished_at: "2026-12-18T18:01:05+02:00", lease_generation: 3 },
          { attempt_id: "att-demo-1", followup_id: "demo-fu-1", bound_fact_id: "demo-f1", bound_revision: 2, target_channel: "telegram", status: "sent", delivery_state: "confirmed", message_id: "tg-msg-9001", error_code: null, created_at: "2026-12-18T12:00:05+02:00", finished_at: "2026-12-18T12:00:15+02:00", lease_generation: 2 },
          { attempt_id: "att-demo-4b", followup_id: "demo-fu-4", bound_fact_id: "demo-f3", bound_revision: 1, target_channel: "telegram", status: "sent", delivery_state: "confirmed", message_id: "tg-msg-8812", error_code: null, created_at: "2026-12-16T09:04:50+02:00", finished_at: "2026-12-16T09:05:00+02:00", lease_generation: 2 },
          { attempt_id: "att-demo-4a", followup_id: "demo-fu-4", bound_fact_id: "demo-f3", bound_revision: 1, target_channel: "telegram", status: "failed", delivery_state: "failed", message_id: null, error_code: "transport_unavailable", created_at: "2026-12-16T09:00:05+02:00", finished_at: "2026-12-16T09:00:12+02:00", lease_generation: 1 },
        ],
        receipt_evidence: [
          { id: 1, attempt_id: "att-demo-2", followup_id: "demo-fu-2", target_channel: "telegram", evidence_kind: "late_timeout_report", message_id: null, error_code: "transport_timeout", raw_outcome: "timeout awaiting transport confirmation", observed_at: "2026-12-18T18:01:20+02:00", recorded_at: "2026-12-18T18:01:22+02:00" },
        ],
        events: [
          { id: 509, followup_id: "demo-fu-2", ts: "2026-12-18T18:01:22+02:00", event_type: "LATE_DELIVERY_EVIDENCE_RECORDED", category: "delivery", severity: "warning", actor: "worker", source_channel: "telegram", old_status: "uncertain_sent", new_status: "uncertain_sent", detail: { attempt_id: "att-demo-2", error_code: "transport_timeout" }, detail_redacted: false },
          { id: 508, followup_id: "demo-fu-2", ts: "2026-12-18T18:01:05+02:00", event_type: "SEND_UNCERTAIN", category: "delivery", severity: "warning", actor: "worker", source_channel: "telegram", old_status: "active", new_status: "uncertain_sent", detail: { attempt_id: "att-demo-2", error_code: "timeout" }, detail_redacted: false },
          { id: 507, followup_id: "demo-fu-1", ts: "2026-12-18T12:00:15+02:00", event_type: "SENT", category: "delivery", severity: "info", actor: "worker", source_channel: "telegram", old_status: "active", new_status: "active", detail: { attempt_id: "att-demo-1", message_id: "tg-msg-9001" }, detail_redacted: false },
          { id: 506, followup_id: "demo-fu-1", ts: "2026-12-18T12:00:05+02:00", event_type: "CLAIMED", category: "delivery", severity: "info", actor: "worker", source_channel: "telegram", old_status: "active", new_status: "active", detail: { attempt_id: "att-demo-1", lease_generation: 2 }, detail_redacted: false },
          { id: 505, followup_id: "demo-fu-3", ts: "2026-12-17T14:00:00+02:00", event_type: "SPLIT_REBIND_REVIEW", category: "reconciliation", severity: "warning", actor: "reconciler", source_channel: "", old_status: "active", new_status: "needs_rebind_review", detail: { reason: "split_ambiguous_surviving_child", old_fact_id: "demo-f5", new_fact_id: null }, detail_redacted: true },
          { id: 504, followup_id: "demo-fu-4", ts: "2026-12-16T10:20:00+02:00", event_type: "CANDIDATE_CONFIRMED_END", category: "completion", severity: "info", actor: "reconciler", source_channel: "telegram", old_status: "active", new_status: "completed", detail: { reason: "confirmed_completion" }, detail_redacted: false },
          { id: 503, followup_id: "demo-fu-1", ts: "2026-12-15T11:32:00+02:00", event_type: "REBOUND_UPDATE", category: "reconciliation", severity: "info", actor: "reconciler", source_channel: "", old_status: "active", new_status: "active", detail: { old_fact_id: "demo-f1-old", new_fact_id: "demo-f1", old_revision: 1, new_revision: 2 }, detail_redacted: false },
          { id: 502, followup_id: "demo-fu-1", ts: "2026-12-15T11:32:00+02:00", event_type: "REVIEW_ENROLLED", category: "scheduling", severity: "info", actor: "candidate_processor", source_channel: "", old_status: "active", new_status: "active", detail: { next_eval_at_utc: "2026-12-18T21:00:00+02:00" }, detail_redacted: false },
          { id: 501, followup_id: "demo-fu-1", ts: "2026-12-15T11:31:50+02:00", event_type: "CREATED", category: "state", severity: "info", actor: "candidate_processor", source_channel: "desktop", old_status: null, new_status: "active", detail: { trigger_kind: "scheduled_recheck", bound_fact_id: "demo-f1", bound_revision: 2 }, detail_redacted: false },
          { id: 500, followup_id: "demo-fu-6", ts: "2026-12-13T00:05:00+02:00", event_type: "FACT_VALIDITY_EXPIRED", category: "reconciliation", severity: "warning", actor: "reconciler", source_channel: "", old_status: "active", new_status: "cancelled", detail: { valid_until: "2026-12-12T23:59:59+02:00" }, detail_redacted: false },
        ],
        reservation: { status: "quarantined", delivery_channel: "telegram", followup_ids: ["demo-fu-2"], hidden_followup_count: 0, reserved_at: "2026-12-18T18:00:30+02:00", lease_until: "2026-12-18T18:03:30+02:00", updated_at: "2026-12-18T18:01:05+02:00" },
        delivery_counters: { confirmed: 2, attempted_unconfirmed: 0, uncertain_unconfirmed: 1, refused: 0, failed: 1, late_confirmed_receipt: 0, late_error_report: 0, late_timeout_report: 1, scheduled_open: 4 },
        reconciliation_outcomes: { REBOUND_UPDATE: 1, SPLIT_REBIND_REVIEW: 1, CANDIDATE_CONFIRMED_END: 1, FACT_VALIDITY_EXPIRED: 1 },
        hold_reasons: { blocked: 0, needs_recheck: 0, needs_rebind_review: 1, uncertain_sent: 1, restore_divergence: 0, reservation_quarantined: 1, source_redacted: 1, events: { SPLIT_REBIND_REVIEW: 1, SEND_UNCERTAIN: 1 } },
        candidate_diagnostics: {
          available: true,
          detected: 18,
          decisions: { rejected: 11, enrolled: 3, suppressed: 3, proposed: 1 },
          rejections: { unsupported_structure: 7, unconfirmed: 3, not_owner_responsibility: 1 },
          automatic_status: "enabled",
          automatic_level: 3,
          automatic_ceiling: 3,
          processing_failures: 0,
          last_page_size: 4,
          cursor: 105,
          sequence: 212,
          sweep_pending: false,
          restore_hold: false,
        },
        review_telemetry: {
          available: true,
          wakeups: 14,
          review_claims: 5,
          evaluations: 5,
          measured_calls: 4,
          total_tokens: 1840,
          generation: 5,
          batch_in_flight: false,
          autonomous_held_item_ticks: 0,
          autonomous_otherwise_eligible_item_ticks: 0,
          item_outcomes: { send: 3, snooze: 1 },
        },
        cursors: [
          { key: "schema_version", value: "6", updated_at: "2026-12-11T19:50:35+02:00" },
          { key: "curator_cursor", value: "105", updated_at: "2026-12-18T19:25:14+02:00" },
          { key: "astakos_mutation_seq", value: "212", updated_at: "2026-12-18T19:25:14+02:00" },
        ],
        truncated: false,
        attempts_truncated: false,
        events_truncated: false,
        duration_ms: 0.7,
      },
    };
    // Phase 3.5 synthetic enrichment (feedback, temporal validity, graph provenance, outcome check-ins)
    snap.facts.push(
      {
        id: "demo-f9",
        entity_id: "ent-beacon",
        entity: "Beacon",
        attribute: "certificate",
        domain: "security",
        memory_type: "temporary_state",
        slot_key: "beacon.tls_cert",
        content: "Το πιστοποιητικό TLS του κόμβου Beacon λήγει σύντομα (21 Δεκ. 2026).",
        verification_state: "user_confirmed",
        confidence: 0.94,
        importance: 0.82,
        status: "active",
        effective_status: "active",
        revision: 1,
        observed_at: "2026-12-15T09:00:00+02:00",
        valid_from: "2026-12-15T09:00:00+02:00",
        valid_until: "2026-12-21T20:00:00+02:00",
        created_at: "2026-12-15T09:00:00+02:00",
        updated_at: "2026-12-15T09:00:00+02:00",
        origin_channel: "desktop",
        provenance_source: "curator",
        recall_count: 1,
        last_recalled_at: "2026-12-18T08:00:00+02:00",
        superseded_by: null,
        superseded_by_ids: [],
        merged_from: [],
        valid_from_valid: true,
        valid_until_state: "valid",
        timestamp_invalid: false,
        temporal_state: "active",
        expiring_soon: true,
        days_until_expiry: 3.02,
        starts_in_days: null,
      },
      {
        id: "demo-f10",
        entity_id: "ent-vortex",
        entity: "Vortex",
        attribute: "planned_upgrade",
        domain: "infrastructure",
        memory_type: "event",
        slot_key: "vortex.upgrade_window",
        content: "Προγραμματισμένη αναβάθμιση Vortex στις 23 Δεκ. 2026 10:00 (future valid).",
        verification_state: "user_confirmed",
        confidence: 0.9,
        importance: 0.78,
        status: "active",
        effective_status: "future",
        revision: 1,
        observed_at: "2026-12-18T11:00:00+02:00",
        valid_from: "2026-12-23T10:00:00+02:00",
        valid_until: "2026-12-23T14:00:00+02:00",
        created_at: "2026-12-18T11:00:00+02:00",
        updated_at: "2026-12-18T11:00:00+02:00",
        origin_channel: "telegram",
        provenance_source: "curator",
        recall_count: 0,
        last_recalled_at: null,
        superseded_by: null,
        superseded_by_ids: [],
        merged_from: [],
        valid_from_valid: true,
        valid_until_state: "valid",
        timestamp_invalid: false,
        temporal_state: "future",
        expiring_soon: false,
        days_until_expiry: null,
        starts_in_days: 4.6,
      }
    );
    snap.statuses.active = 7;
    snap.statuses.future = 1;
    const demoFbMap = {
      "demo-f1": { observed: true, helpful_count: 3, irrelevant_count: 0, last_feedback_kind: "helpful", last_feedback_at: "2026-12-18T12:15:00+02:00" },
      "demo-f2": { observed: true, helpful_count: 0, irrelevant_count: 0, last_feedback_kind: "outdated", last_feedback_at: "2026-12-17T16:40:00+02:00" },
      "demo-f3": { observed: true, helpful_count: 0, irrelevant_count: 1, last_feedback_kind: "irrelevant", last_feedback_at: "2026-12-16T09:10:00+02:00" },
    };
    const factByIdDemo = new Map();
    for (const df of snap.facts) {
      if (!df.observed_at) df.observed_at = df.created_at;
      if (!Array.isArray(df.superseded_by_ids)) df.superseded_by_ids = [];
      if (!Array.isArray(df.merged_from)) df.merged_from = [];
      if (df.valid_until_state === undefined) df.valid_until_state = df.valid_until ? "valid" : "unset";
      if (df.valid_from_valid === undefined) df.valid_from_valid = true;
      if (df.timestamp_invalid === undefined) df.timestamp_invalid = false;
      if (df.temporal_state === undefined) df.temporal_state = df.effective_status;
      if (df.expiring_soon === undefined) df.expiring_soon = false;
      df.feedback = demoFbMap[df.id] || { observed: false, helpful_count: null, irrelevant_count: null, last_feedback_kind: "", last_feedback_at: null };
      factByIdDemo.set(df.id, df);
    }
    snap.feedback_summary = {
      status: "observed",
      reason: null,
      facts_with_feedback: 3,
      facts_zero_counts: 1,
      total_helpful: 3,
      total_irrelevant: 1,
      by_kind: { helpful: 1, outdated: 1, irrelevant: 1 },
      last_feedback_at: "2026-12-18T12:15:00+02:00",
      note: "Η ανατροφοδότηση (fact_feedback) αντανακλά σήματα σχετικότητας/χρησιμότητας και δεν αποδεικνύει ορθότητα ή ανακρίβεια ενός γεγονότος.",
    };
    snap.temporal_summary = {
      expiring_soon_days: 7,
      expiring_soon_count: 1,
      future_valid_count: 1,
      expired_count: 1,
      superseded_count: 1,
      archived_count: 1,
      invalid_timestamp_count: 0,
      unset_valid_until_count: 6,
      active_with_expiry_count: 1,
      expiring_soon: [
        { id: "demo-f9", entity: "Beacon", attribute: "certificate", memory_type: "temporary_state", applicable_channel: "", valid_from: "2026-12-15T09:00:00+02:00", valid_until: "2026-12-21T20:00:00+02:00", days_until_expiry: 3.02, starts_in_days: null, content_preview: "Το πιστοποιητικό TLS του κόμβου Beacon λήγει σύντομα (21 Δεκ. 2026)." },
      ],
      future_valid: [
        { id: "demo-f10", entity: "Vortex", attribute: "planned_upgrade", memory_type: "event", applicable_channel: "", valid_from: "2026-12-23T10:00:00+02:00", valid_until: "2026-12-23T14:00:00+02:00", days_until_expiry: null, starts_in_days: 4.6, content_preview: "Προγραμματισμένη αναβάθμιση Vortex στις 23 Δεκ. 2026 10:00 (future valid)." },
      ],
      note: "Η απουσία ή η μη έγκυρη τιμή valid_until δεν ερμηνεύεται ως μόνιμη εγκυρότητα. Τα χρονικά παράθυρα υπολογίζονται σε Europe/Athens.",
    };
    snap.historical_relations.push(
      {
        id: "demo-r-exp", subject_entity_id: "ent-beacon", subject_name: "Beacon", predicate: "maintenance_window",
        object_entity_id: "ent-atlas", object_name: "Atlas", polarity: "positive", confidence: 0.85,
        status: "active", effective_status: "expired", temporal_state: "expired", applicable_channel: "",
        source_fact_id: "demo-f7", valid_from: "2026-12-11T09:00:00+02:00", valid_until: "2026-12-12T23:59:59+02:00",
      },
      {
        id: "demo-r-fut", subject_entity_id: "ent-vortex", subject_name: "Vortex", predicate: "scheduled_upgrade_on",
        object_entity_id: "ent-atlas", object_name: "Atlas", polarity: "positive", confidence: 0.9,
        status: "active", effective_status: "future", temporal_state: "future", applicable_channel: "",
        source_fact_id: "demo-f10", valid_from: "2026-12-23T10:00:00+02:00", valid_until: "2026-12-23T14:00:00+02:00",
      }
    );
    snap.relationship_statuses.expired = 1;
    snap.relationship_statuses.future = 1;
    for (const rel of [...snap.relations, ...snap.historical_relations]) {
      const sf = factByIdDemo.get(rel.source_fact_id) || {};
      rel.temporal_state = rel.temporal_state || rel.effective_status;
      rel.valid_from_valid = true;
      rel.valid_until_state = rel.valid_until ? "valid" : "unset";
      rel.timestamp_invalid = false;
      rel.source_origin_channel = sf.origin_channel || "";
      rel.source_provenance = sf.provenance_source || "";
      rel.source_verification_state = sf.verification_state || "";
      rel.source_effective_status = sf.effective_status || "";
    }
    snap.bridge.operational_mode.automatic_recheck_hours = { outcome_checkin: 24, repair: 48 };
    snap.bridge.candidate_diagnostics.reasons_by_decision = {
      rejected: { unsupported_structure: 7, unconfirmed: 3, checkin_has_reminder_anchor: 1 },
      enrolled: { outcome_checkin: 1, explicit_schedule: 2 },
      suppressed: { duplicate_episode: 3 },
      proposed: { outcome_checkin_policy_disabled: 1 },
    };
    snap.bridge.candidate_diagnostics.categories = { outcome_checkin: 3, recheck: 8, repair: 7 };
    snap.bridge.followups.push({
      id: "demo-fu-7",
      visibility: "user_private",
      origin_channel: "telegram",
      delivery_channel: "telegram",
      status: "active",
      category: "outcome_checkin",
      is_outcome_checkin: true,
      scheduling_reason: "outcome_checkin",
      hold_reason: null,
      expiry_reason: null,
      operational_bucket: "actionable_scheduled",
      is_open: true,
      close_reason: "",
      closed_from_channel: "",
      title: "Πώς πήγε η ανανέωση TLS πιστοποιητικού Beacon;",
      title_redacted: false,
      trigger_kind: "scheduled_recheck",
      timezone: DISPLAY_TZ,
      next_eval_at: "2026-12-22T10:00:00+02:00",
      deadline: "2026-12-23T20:00:00+02:00",
      is_due: false,
      sends_count: 0,
      max_sends: 1,
      backoff_step: 0,
      last_sent_at: null,
      last_sent_msg_id: null,
      last_sent_fact_id: null,
      last_sent_revision: null,
      last_sent_summary: "",
      latest_delivery_state: "scheduled",
      attempt_count: 0,
      receipt_evidence_count: 0,
      has_active_lease: false,
      lease_until: null,
      lease_generation: 0,
      has_restore_hold: false,
      state_version: 1,
      source_authorized: true,
      source_fact_accessible: true,
      source_state: "bound_current",
      bound_fact_id: "demo-f9",
      bound_revision: 1,
      bound_slot_key: "beacon.tls_cert",
      bound_entity: "Beacon",
      bound_attribute: "certificate",
      bound_valid_from: "2026-12-15T09:00:00+02:00",
      bound_valid_until: "2026-12-21T20:00:00+02:00",
      source_fact_effective_status: "active",
      source_fact_current_revision: 1,
      source_superseded_by: null,
      root_fact_id: "demo-f9",
      dependency_followup_id: null,
      dependency_fact_id: null,
      condition: { category: "outcome_checkin", bridge_m4_review: true, bridge_m4_enrollment: "auto", event_policy_expiry: "2026-12-23T20:00:00+02:00", binding_field_path: null, has_dependency_rule: false },
      fact_links: [{ role: "primary", fact_id: "demo-f9", accessible: true, ref_state: "authorized", linked_revision: 1, current_revision: 1, fact_effective_status: "active", linked_at: "2026-12-15T09:05:00+02:00" }],
      candidate: { id: "demo-cand-7", decision: "enrolled", reason: "outcome_checkin", category: "outcome_checkin", semantic: "outcome_checkin", classifier: "deterministic", schedule_policy: "outcome_checkin", trigger_kind: "scheduled_recheck", next_eval_at: "2026-12-22T10:00:00+02:00", deadline: "2026-12-23T20:00:00+02:00", created_at: "2026-12-15T09:05:00+02:00", updated_at: "2026-12-15T09:05:00+02:00" },
      created_at: "2026-12-15T09:05:00+02:00",
      updated_at: "2026-12-15T09:05:00+02:00",
    });
    for (const bf of snap.bridge.followups) {
      if (bf.category === undefined) bf.category = (bf.condition && bf.condition.category) || "";
      if (bf.is_outcome_checkin === undefined) bf.is_outcome_checkin = bf.category === "outcome_checkin";
      if (bf.scheduling_reason === undefined) bf.scheduling_reason = bf.is_outcome_checkin ? "outcome_checkin" : null;
      if (bf.hold_reason === undefined) bf.hold_reason = bf.has_restore_hold ? "restore_divergence" : null;
      if (bf.expiry_reason === undefined) bf.expiry_reason = (bf.close_reason && /expir|stale|deadline/i.test(bf.close_reason)) ? bf.close_reason : null;
    }
    snap.bridge.statuses.active = (snap.bridge.statuses.active || 0) + 1;
    snap.bridge.upcoming_actions.push({
      followup_id: "demo-fu-7", title: "Πώς πήγε η ανανέωση TLS πιστοποιητικού Beacon;", title_redacted: false,
      status: "active", category: "outcome_checkin", is_outcome_checkin: true, operational_bucket: "actionable_scheduled",
      trigger_kind: "scheduled_recheck", delivery_channel: "telegram", next_eval_at: "2026-12-22T10:00:00+02:00",
      deadline: "2026-12-23T20:00:00+02:00", is_due: false, sends_count: 0, max_sends: 1, latest_delivery_state: "scheduled", source_authorized: true,
    });
    snap.bridge.outcome_checkin_summary = {
      available: true,
      policy_recheck_hours: 24,
      followup_count: 1,
      statuses: { active: 1 },
      operational_buckets: { actionable_scheduled: 1 },
      delivery_states: { scheduled: 1 },
      candidate_decisions: { enrolled: 1, proposed: 1, rejected: 1 },
      candidate_reasons_by_decision: {
        enrolled: { outcome_checkin: 1 },
        proposed: { outcome_checkin_policy_disabled: 1 },
        rejected: { checkin_has_reminder_anchor: 1 },
      },
      note: "Διακρίνονται επιβεβαιωμένη αποστολή (receipt), απόπειρα χωρίς επιβεβαίωση, αβέβαιη αποστολή και μη διαθέσιμη τηλεμετρία υποψηφίων.",
    };
    return snap;
  }

  function extractTokenFromFragment() {
    const rawHash = window.location.hash || "";
    if (rawHash.startsWith("#")) {
      const candidate = rawHash.slice(1).trim();
      if (candidate) {
        state.token = candidate;
      }
      if (window.history && typeof window.history.replaceState === "function") {
        window.history.replaceState(null, "", window.location.pathname + window.location.search);
      } else {
        window.location.hash = "";
      }
    }
  }

  function cacheDom() {
    const ids = [
      "mode-badge", "scope-pill", "conn-pill", "schema-pill", "bridge-pill", "trace-pill", "refresh-meta",
      "activity-new-badge",
      "auto-refresh-toggle", "refresh-btn", "demo-btn",
      "demo-banner", "exit-demo-btn", "error-banner", "error-title", "error-message",
      "truncation-banner", "truncation-message",
      "overview-kpis", "overview-meta-bar", "overview-bridge-body", "overview-bridge-snapshot-note",
      "overview-open-bridge", "overview-temporal-body",
      "chart-statuses", "chart-types", "chart-domains",
      "chart-status-denom", "chart-type-denom", "chart-domain-denom",
      "act-sub-feed", "act-sub-recall", "act-poll-status",
      "act-feed-view", "act-recall-view",
      "act-search", "act-source", "act-category", "act-channel", "act-recency", "act-severity",
      "act-clear-new", "act-reset", "act-count", "act-list",
      "recall-kpis", "recall-availability-body", "recall-recent-host", "recall-top-host",
      "recalls-unavailable-card", "recalls-unavailable-title", "recalls-unavailable-text", "recalls-try-demo",
      "recalls-quality-card", "recalls-quality-meta", "recalls-quality-kpis",
      "recalls-quality-breakdown", "recalls-accuracy-disclaimer",
      "rec-channel", "rec-method", "rec-date", "rec-hops", "rec-latency", "rec-result", "rec-reset",
      "rec-count", "rec-retention-meta", "rec-list", "rec-detail",
      "graph-observed-banner", "graph-observed-text", "graph-clear-observed",
      "browser-search", "browser-status", "browser-feedback", "browser-type", "browser-entity", "browser-domain",
      "browser-origin", "browser-channel", "browser-verification", "browser-sort", "browser-reset",
      "browser-count", "browser-prev", "browser-page-info", "browser-next",
      "browser-list", "browser-detail",
      "graph-search", "graph-polarity", "graph-predicate", "graph-channel", "graph-hop-mode",
      "graph-status", "graph-show-historical", "graph-show-isolated",
      "graph-zoom-in", "graph-zoom-out", "graph-zoom-reset", "graph-summary", "graph-recall-note",
      "graph-empty-banner", "graph-try-demo", "graph-svg", "graph-viewport",
      "graph-edges", "graph-nodes", "graph-inspector",
      "bridge-unavailable-banner", "bridge-unavailable-reason", "bridge-try-demo",
      "bridge-warnings-host", "bridge-content-shell", "bridge-status-strip",
      "bridge-kpis", "bridge-upcoming-list",
      "bridge-search", "bridge-status-filter", "bridge-trigger-filter", "bridge-category-filter", "bridge-channel-filter",
      "bridge-delivery-filter", "bridge-source-filter", "bridge-reset",
      "bridge-count", "bridge-list", "bridge-detail",
      "bt-search", "bt-category", "bt-type", "bt-case", "bt-severity", "bt-sort", "bt-reset",
      "bt-count", "bt-list",
      "timeline-search", "timeline-action", "timeline-source", "timeline-reset",
      "timeline-count", "timeline-list",
      "diag-curator-host", "diag-rel-host", "diag-rel-quality-host", "diag-rel-status-host",
      "diag-feedback-host",
      "diag-bridge-candidates", "diag-bridge-holds", "diag-bridge-reconcile",
      "diag-bridge-delivery", "diag-bridge-checkins", "diag-bridge-health",
    ];
    for (const id of ids) {
      dom[id] = document.getElementById(id);
    }
    dom.tabButtons = Array.from(document.querySelectorAll(".tab-btn"));
    dom.tabPanels = {
      overview: document.getElementById("panel-overview"),
      activity: document.getElementById("panel-activity"),
      recalls: document.getElementById("panel-recalls"),
      browser: document.getElementById("panel-browser"),
      graph: document.getElementById("panel-graph"),
      bridge: document.getElementById("panel-bridge"),
      "bridge-timeline": document.getElementById("panel-bridge-timeline"),
      timeline: document.getElementById("panel-timeline"),
      diagnostics: document.getElementById("panel-diagnostics"),
    };
  }

  function setActiveTab(tab) {
    if (!dom.tabPanels[tab]) {
      return;
    }
    state.activeTab = tab;
    for (const btn of dom.tabButtons) {
      const selected = btn.dataset.tab === tab;
      btn.classList.toggle("active", selected);
      btn.setAttribute("aria-selected", selected ? "true" : "false");
    }
    for (const [name, panel] of Object.entries(dom.tabPanels)) {
      panel.hidden = name !== tab;
    }
    if (tab === "graph") {
      renderGraph();
    } else if (tab === "activity") {
      renderActivitySection();
    } else if (tab === "recalls") {
      renderRecalls();
    } else if (tab === "bridge") {
      renderBridgeMonitor();
    } else if (tab === "bridge-timeline") {
      renderBridgeTimeline();
    }
  }

  function currentFactMap() {
    const map = new Map();
    const facts = (state.snapshot && state.snapshot.facts) || [];
    for (const f of facts) {
      map.set(f.id, f);
    }
    return map;
  }

  function currentBridge() {
    return (state.snapshot && state.snapshot.bridge) || null;
  }

  function bridgeReasonLabel(reason) {
    const map = {
      bridge_db_missing: "Η βάση bridge.db δεν βρέθηκε. Ο Memory Explorer παραμένει πλήρως λειτουργικός.",
      unsupported_schema: "Μη υποστηριζόμενο σχήμα Bridge (αναμένεται schema v6).",
      bridge_scope_unavailable: "Λείπει το εξουσιοδοτημένο τοπικό scope.",
      bridge_read_error: "Αποτυχία ανάγνωσης της βάσης Bridge σε read-only λειτουργία.",
    };
    return map[reason] || String(reason || "Μη διαθέσιμο");
  }

  function modeDisplayLabel(br) {
    if (!br || br.status !== "ok") {
      return "Μη διαθέσιμο";
    }
    const op = br.operational_mode || {};
    if (!op.available || !["live", "shadow"].includes(op.mode)) {
      return "Άγνωστη";
    }
    if (op.mode === "live") {
      return op.continuous ? "Live (continuous)" : `Live (pilot: ${op.pilot_remaining_dms ?? "?"})`;
    }
    if (op.pilot_exhausted) {
      return "Shadow (pilot exhausted)";
    }
    return op.consent_status === "invalid" ? "Shadow (μη έγκυρη εξουσιοδότηση)" : "Shadow";
  }

  function updateConnectionPill() {
    const pill = dom["conn-pill"];
    if (!pill) {
      return;
    }
    let text = "Συνδεδεμένο";
    let cls = "pill pill-conn pill-conn-ok";
    if (state.demoMode) {
      text = "Επίδειξη";
      cls = "pill pill-conn pill-conn-paused";
    } else if (state.authFailed) {
      text = "Αποσυνδεδεμένο (401)";
      cls = "pill pill-conn pill-conn-error";
    } else if (state.refreshInFlight) {
      text = "Ανανέωση…";
      cls = "pill pill-conn pill-conn-busy";
    } else if (state.staleError) {
      text = state.snapshot ? "Ανεπίκαιρο" : "Σφάλμα σύνδεσης";
      cls = "pill pill-conn pill-conn-stale";
    } else if (document.hidden && state.autoRefresh) {
      text = "Παύση (κρυφή καρτέλα)";
      cls = "pill pill-conn pill-conn-paused";
    } else if (!state.autoRefresh) {
      text = "Χειροκίνητο";
      cls = "pill pill-conn pill-conn-paused";
    }
    pill.className = cls;
    pill.textContent = text;
    if (dom["act-poll-status"]) {
      const refStr = state.lastRefreshedAt ? formatDateSec(state.lastRefreshedAt.toISOString()) : "—";
      dom["act-poll-status"].textContent = `Κατάσταση: ${text} • Τελευταία επιτυχής ανανέωση: ${refStr} • Νέα: ${state.demoMode ? 0 : state.newActivityUids.size}`;
    }
    const badge = dom["activity-new-badge"];
    if (badge) {
      const count = state.demoMode ? 0 : state.newActivityUids.size;
      badge.hidden = count === 0;
      badge.textContent = String(count);
    }
  }

  function updateBannersAndHeader() {
    updateConnectionPill();
    const snap = state.snapshot;
    const br = currentBridge();
    dom["demo-banner"].hidden = !state.demoMode;
    dom["demo-btn"].setAttribute("aria-pressed", state.demoMode ? "true" : "false");
    dom["demo-btn"].textContent = state.demoMode ? "Ζωντανά Δεδομένα" : "Συνθετική Επίδειξη";

    if (state.demoMode) {
      dom["mode-badge"].className = "badge badge-demo";
      dom["mode-badge"].textContent = "Συνθετική Επίδειξη";
    } else {
      dom["mode-badge"].className = "badge badge-live";
      dom["mode-badge"].textContent = "Ζωντανή Λειτουργία";
    }

    if (state.authFailed && !state.demoMode) {
      dom["error-banner"].hidden = false;
      dom["error-title"].textContent = "Απαιτείται εκκίνηση μέσω τοπικού launcher:";
      dom["error-message"].textContent =
        "Μη έγκυρο ή απόν session token (401). Κλείστε τη σελίδα και ανοίξτε ξανά την εφαρμογή με launch.bat ή python server.py --open, ή πατήστε Συνθετική Επίδειξη.";
    } else if (state.staleError && !state.demoMode) {
      dom["error-banner"].hidden = false;
      dom["error-title"].textContent = state.snapshot ? "Ανεπίκαιρο στιγμιότυπο:" : "Υπηρεσία μη διαθέσιμη:";
      dom["error-message"].textContent = state.staleError;
    } else {
      dom["error-banner"].hidden = true;
    }

    const truncParts = [];
    if (snap && snap.truncated) {
      truncParts.push("Η λίστα μνημών περικόπηκε στο ανώτατο όριο εγγραφών στιγμιότυπου.");
    }
    if (snap && snap.relationships_truncated) {
      truncParts.push("Η λίστα ακμών γράφου περικόπηκε στο ανώτατο όριο στιγμιότυπου.");
    }
    if (br && br.status === "ok" && br.truncated) {
      truncParts.push("Η λίστα Bridge follow-ups περικόπηκε στο όριο στιγμιότυπου.");
    }
    if (br && br.status === "ok" && br.attempts_truncated) {
      truncParts.push("Η λίστα αποπειρών αποστολής περικόπηκε στο όριο στιγμιότυπου.");
    }
    if (br && br.status === "ok" && br.events_truncated) {
      truncParts.push("Η λίστα συμβάντων Bridge περικόπηκε στο όριο στιγμιότυπου.");
    }
    const rtTrunc = snap && snap.recall_traces;
    if (rtTrunc && rtTrunc.status === "ok" && rtTrunc.truncated) {
      truncParts.push("Η λίστα ιχνών ανάκλησης περικόπηκε στα 500 πιο πρόσφατα ίχνη.");
    }
    if (truncParts.length) {
      dom["truncation-message"].textContent = truncParts.join(" ");
      dom["truncation-banner"].hidden = false;
    } else {
      dom["truncation-banner"].hidden = true;
    }

    if (snap) {
      dom["scope-pill"].textContent = snap.scope || "—";
      dom["schema-pill"].textContent = "Μνήμη v" + (snap.schema ?? "?");
      dom["bridge-pill"].textContent = br && br.status === "ok"
        ? `Bridge v${br.schema} • ${modeDisplayLabel(br)}`
        : "Bridge μη διαθέσιμο";
      const rtSnap = snap.recall_traces || null;
      if (dom["trace-pill"]) {
        if (rtSnap && rtSnap.status === "ok") {
          const cnt = (rtSnap.traces || []).length;
          dom["trace-pill"].textContent = rtSnap.tracing_state === "disabled_with_traces"
            ? `Ίχνη: ${cnt} (ανενεργό)`
            : `Ίχνη: ${cnt}`;
        } else if (rtSnap && rtSnap.tracing_state === "enabled_awaiting_first_trace") {
          dom["trace-pill"].textContent = "Ίχνη: Αναμονή 1ου";
        } else {
          dom["trace-pill"].textContent = "Ίχνη: Ανενεργό";
        }
      }
      const refreshedStr = state.lastRefreshedAt ? formatDate(state.lastRefreshedAt.toISOString()) : formatDate(snap.as_of);
      const staleTag = (!state.demoMode && state.staleError) ? " • ανεπίκαιρο" : "";
      const brDur = br && br.duration_ms !== undefined ? ` / Bridge ${br.duration_ms} ms` : "";
      dom["refresh-meta"].textContent =
        "Τελευταία ανανέωση: " + refreshedStr + " (Μνήμη " + snap.duration_ms + " ms" + brDur + ")" + staleTag;
    } else {
      dom["scope-pill"].textContent = "Χωρίς ενεργή σύνδεση";
      dom["bridge-pill"].textContent = "Bridge —";
      dom["refresh-meta"].textContent = state.authFailed ? "Μη εξουσιοδοτημένο" : "Χωρίς δεδομένα";
    }
  }

  function renderSvgBarChart(host, rows, denominator, emptyText) {
    clearNode(host);
    if (!rows.length || denominator <= 0) {
      host.appendChild(el("div", "empty-state", emptyText));
      return;
    }
    const labelW = 148;
    const barMaxW = 180;
    const rightW = 78;
    const rowH = 26;
    const totalW = labelW + barMaxW + rightW;
    const totalH = rows.length * rowH + 8;

    const svg = svgEl("svg", {
      class: "chart-svg",
      viewBox: `0 0 ${totalW} ${totalH}`,
      role: "img",
    });

    rows.forEach((row, idx) => {
      const y = idx * rowH + 4;
      const pct = denominator > 0 ? Math.round((row.count / denominator) * 1000) / 10 : 0;
      const width = Math.max(row.count > 0 ? 3 : 0, Math.round((row.count / denominator) * barMaxW));
      const label = row.label.length > 20 ? row.label.slice(0, 19) + "…" : row.label;

      const labelNode = svgEl("text", { x: 4, y: y + 15, class: "chart-label" }, label);
      labelNode.appendChild(svgEl("title", null, row.label));
      svg.appendChild(labelNode);

      svg.appendChild(svgEl("rect", {
        x: labelW, y: y + 4, width: barMaxW, height: 14, rx: 4, class: "chart-track",
      }));

      if (width > 0) {
        svg.appendChild(svgEl("rect", {
          x: labelW, y: y + 4, width, height: 14, rx: 4, class: row.barClass || "bar-default",
        }));
      }

      svg.appendChild(svgEl("text", {
        x: labelW + barMaxW + 8, y: y + 15, class: "chart-val",
      }, `${row.count} (${pct}%)`));
    });

    host.appendChild(svg);
  }

  function renderOverviewBridgeSummary() {
    const body = dom["overview-bridge-body"];
    const note = dom["overview-bridge-snapshot-note"];
    clearNode(body);
    const br = currentBridge();
    if (!br || br.status !== "ok") {
      note.textContent = "Μη διαθέσιμο";
      body.appendChild(el("div", "muted-note", bridgeReasonLabel(br ? br.reason : "bridge_db_missing")));
      return;
    }
    note.textContent = `Ανεξάρτητο snapshot (${formatDateSec(br.as_of)}) · Schema v${br.schema}`;
    const st = br.statuses || {};
    const ob = br.operational_buckets || {};
    const dc = br.delivery_counters || {};
    const actionableCount = ob.actionable_scheduled ?? (br.followups || []).filter((f) => operationalBucketOf(f) === "actionable_scheduled").length;
    const awaitingCount = ob.awaiting_outcome_exhausted ?? (br.followups || []).filter((f) => operationalBucketOf(f) === "awaiting_outcome_exhausted").length;
    const uncertainCount = ob.uncertain_review ?? (st.uncertain_sent || 0);
    const expiredCount = ob.expired_or_archived ?? (st.expired || 0);
    const closedCount = (ob.completed ?? (st.completed || 0)) + (ob.cancelled ?? (st.cancelled || 0));
    const heldCount = ob.held_or_blocked ?? ((st.blocked || 0) + (st.needs_recheck || 0) + (st.needs_rebind_review || 0));
    const items = [
      ["Λειτουργία", modeDisplayLabel(br), "kpi-accent"],
      ["Ενεργά προγρ.", String(actionableCount), "kpi-active"],
      ["Αναμονή έκβασης", String(awaitingCount), awaitingCount > 0 ? "kpi-expired" : "kpi-archived"],
      ["Αβέβαια / Hold", String(uncertainCount + heldCount), (uncertainCount + heldCount) > 0 ? "kpi-expired" : "kpi-archived"],
      ["Ληγμένα", String(expiredCount), "kpi-archived"],
      ["Ολοκλ. / Ακυρ.", String(closedCount), "kpi-active"],
    ];
    const grid = el("div", "bridge-overview-grid");
    for (const [label, val, cls] of items) {
      const card = el("div", "kpi-card " + cls);
      card.appendChild(el("span", "kpi-label", label));
      card.appendChild(el("span", "kpi-value", val));
      grid.appendChild(card);
    }
    body.appendChild(grid);

    const meta = el("div", "bridge-overview-meta");
    const cron = br.cron || {};
    meta.appendChild(el("span", null, `Τελευταίο cron: ${cron.available ? `${formatDateSec(cron.last_run_at)} (${cron.last_status || "—"})` : "μη διαθέσιμο"}`));
    const nextAction = (br.upcoming_actions || [])[0];
    if (nextAction) {
      const label = nextAction.title_redacted ? "[Πηγή μη εξουσιοδοτημένη]" : nextAction.title;
      meta.appendChild(el("span", null, `Επόμενη αξιολόγηση: ${formatDate(nextAction.next_eval_at)} • ${label}`));
    } else {
      meta.appendChild(el("span", null, "Επόμενη αξιολόγηση: καμία ανοιχτή"));
    }
    if (br.reservation) {
      meta.appendChild(el("span", null, `Κράτηση αποστολής: ${br.reservation.status}`));
    }
    body.appendChild(meta);
  }

  function renderOverviewTemporalSummary() {
    const host = dom["overview-temporal-body"];
    clearNode(host);
    const snap = state.snapshot;
    const tm = snap && snap.temporal_summary;
    if (!tm) {
      host.appendChild(el("div", "muted-note", "Μη διαθέσιμη χρονική σύνοψη."));
      return;
    }
    const grid = el("div", "kpi-grid");
    const specs = [
      ["Λήγουν ≤" + (tm.expiring_soon_days || 7) + " ημ.", tm.expiring_soon_count ?? 0, "Ενεργές με κοντινή λήξη", (tm.expiring_soon_count || 0) > 0 ? "kpi-expired" : "kpi-archived"],
      ["Μελλοντικές (future)", tm.future_valid_count ?? 0, "valid_from στο μέλλον", (tm.future_valid_count || 0) > 0 ? "kpi-accent" : "kpi-archived"],
      ["Μη έγκυρες χρονοσημ.", tm.invalid_timestamp_count ?? 0, "Δεν θεωρούνται μόνιμες", (tm.invalid_timestamp_count || 0) > 0 ? "kpi-forgotten" : "kpi-archived"],
      ["Ενεργές με valid_until", tm.active_with_expiry_count ?? 0, "Με ρητή ημερομηνία λήξης", "kpi-active"],
      ["Χωρίς valid_until", tm.unset_valid_until_count ?? 0, "Δεν σημαίνει μόνιμη ισχύ", "kpi-archived"],
    ];
    for (const [label, val, sub, cls] of specs) {
      const card = el("div", "kpi-card " + cls);
      card.appendChild(el("span", "kpi-label", label));
      card.appendChild(el("span", "kpi-value", String(val)));
      card.appendChild(el("span", "kpi-sub", sub));
      grid.appendChild(card);
    }
    host.appendChild(grid);

    const expList = tm.expiring_soon || [];
    const futList = tm.future_valid || [];
    if (expList.length || futList.length) {
      const listsWrap = el("div", "diag-grid");
      const makeCol = (title, items, fmtMeta) => {
        const box = el("div", "sub-list");
        box.appendChild(el("h3", null, `${title} (${items.length})`));
        if (!items.length) {
          box.appendChild(el("div", "muted-note", "Καμία εγγραφή."));
        } else {
          for (const it of items.slice(0, 6)) {
            const btn = el("button", "link-btn", `${fmtMeta(it)} · ${(it.entity ? `[${it.entity}] ` : "")}${it.content_preview || it.id}`);
            btn.type = "button";
            btn.addEventListener("click", () => jumpToFact(it.id));
            box.appendChild(btn);
          }
        }
        return box;
      };
      listsWrap.appendChild(makeCol(
        `Επερχόμενες λήξεις (≤${tm.expiring_soon_days || 7} ημ.)`,
        expList,
        (it) => formatDate(it.valid_until)
      ));
      listsWrap.appendChild(makeCol(
        "Μελλοντική εγκυρότητα (future)",
        futList,
        (it) => `από ${formatDate(it.valid_from)}`
      ));
      host.appendChild(listsWrap);
    }
    if (tm.note) {
      host.appendChild(el("div", "muted-note", tm.note));
    }
  }

  function renderOverview() {
    const snap = state.snapshot;
    clearNode(dom["overview-kpis"]);
    clearNode(dom["overview-meta-bar"]);
    renderOverviewBridgeSummary();
    renderOverviewTemporalSummary();
    if (!snap) {
      clearNode(dom["chart-statuses"]);
      clearNode(dom["chart-types"]);
      clearNode(dom["chart-domains"]);
      dom["overview-kpis"].appendChild(el("div", "empty-state", "Δεν υπάρχει διαθέσιμο στιγμιότυπο."));
      return;
    }

    const st = snap.statuses || {};
    const totalAllStatuses = Object.values(st).reduce((acc, n) => acc + Number(n || 0), 0);
    const kpiSpecs = [
      { key: "active", label: "Ενεργές (active)", val: st.active || 0, sub: "Τρέχουσες εξουσιοδοτημένες", cls: "kpi-active" },
      { key: "expired", label: "Ληγμένες (expired)", val: st.expired || 0, sub: "Εκτός χρονικού παραθύρου", cls: "kpi-expired" },
      { key: "superseded", label: "Αντικατεστημένες", val: st.superseded || 0, sub: "superseded ιστορικό", cls: "kpi-superseded" },
      { key: "archived", label: "Αρχειοθετημένες", val: st.archived || 0, sub: "archived συντήρησης", cls: "kpi-archived" },
      { key: "forgotten", label: "Ξεχασμένες (πλήθος μόνο)", val: st.forgotten || 0, sub: "Το περιεχόμενο αποκρύπτεται", cls: "kpi-forgotten" },
      { key: "visible", label: "Ορατές Εγγραφές", val: snap.facts.length, sub: snap.truncated ? "Περικοπή στο όριο" : "Εκτός forgotten", cls: "kpi-accent" },
      { key: "relations", label: "Ρητές Σχέσεις Γράφου", val: snap.relations.length, sub: "Ενεργές τρέχουσες ακμές", cls: "kpi-accent" },
      { key: "events", label: "Συμβάντα Μνήμης", val: snap.events.length, sub: "Εξουσιοδοτημένο curator_log", cls: "kpi-accent" },
    ];
    if ((st.future || 0) > 0) {
      kpiSpecs.splice(4, 0, {
        key: "future", label: "Μελλοντικές (future)", val: st.future, sub: "valid_from στο μέλλον", cls: "kpi-accent",
      });
    }
    if ((st.revoked || 0) > 0) {
      kpiSpecs.splice(5, 0, {
        key: "revoked", label: "Ανακλημένες (πλήθος μόνο)", val: st.revoked, sub: "Το περιεχόμενο αποκρύπτεται", cls: "kpi-forgotten",
      });
    }

    for (const k of kpiSpecs) {
      const card = el("div", "kpi-card " + k.cls);
      card.appendChild(el("span", "kpi-label", k.label));
      card.appendChild(el("span", "kpi-value", String(k.val)));
      card.appendChild(el("span", "kpi-sub", k.sub));
      dom["overview-kpis"].appendChild(card);
    }

    const metaItems = [
      ["Σχήμα Μνήμης", "v" + snap.schema],
      ["Scope", snap.scope],
      ["Στιγμιότυπο (Europe/Athens)", formatDateSec(snap.as_of)],
      ["Διάρκεια ερωτήματος", snap.duration_ms + " ms"],
      ["Σύνολο καταστάσεων", String(totalAllStatuses)],
    ];
    for (const [label, value] of metaItems) {
      const pair = el("div", "meta-pair");
      pair.appendChild(el("strong", null, label + ":"));
      pair.appendChild(el("span", null, value));
      dom["overview-meta-bar"].appendChild(pair);
    }

    const statusOrder = ["active", "expired", "superseded", "archived", "future", "revoked", "forgotten"];
    const statusRows = statusOrder
      .filter((k) => (st[k] || 0) > 0)
      .map((k) => ({ label: k, count: st[k], barClass: "bar-" + k }));
    dom["chart-status-denom"].textContent = `Παρονομαστής: ${totalAllStatuses} (συμπερ. forgotten)`;
    renderSvgBarChart(dom["chart-statuses"], statusRows, totalAllStatuses, "Δεν υπάρχουν καταγεγραμμένες μνήμες.");

    const typeCounts = new Map();
    const domainCounts = new Map();
    for (const f of snap.facts) {
      const mt = f.memory_type || "unknown";
      typeCounts.set(mt, (typeCounts.get(mt) || 0) + 1);
      const dm = (f.domain || "").trim() || "(χωρίς domain)";
      domainCounts.set(dm, (domainCounts.get(dm) || 0) + 1);
    }
    const typeRows = Array.from(typeCounts.entries())
      .sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0]))
      .slice(0, 10)
      .map(([label, count]) => ({ label, count, barClass: "bar-default" }));
    dom["chart-type-denom"].textContent = `Παρονομαστής: ${snap.facts.length} ορατές`;
    renderSvgBarChart(dom["chart-types"], typeRows, snap.facts.length, "Καμία ορατή εγγραφή.");

    const domainRows = Array.from(domainCounts.entries())
      .sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0]))
      .slice(0, 10)
      .map(([label, count]) => ({ label, count, barClass: "bar-superseded" }));
    dom["chart-domain-denom"].textContent = `Παρονομαστής: ${snap.facts.length} ορατές`;
    renderSvgBarChart(dom["chart-domains"], domainRows, snap.facts.length, "Καμία ορατή εγγραφή.");
  }

  function populateSelectOptions(selectEl, values, allLabel, currentValue, labelMap) {
    clearNode(selectEl);
    const optAll = el("option", null, allLabel);
    optAll.value = "all";
    selectEl.appendChild(optAll);
    for (const v of values) {
      const label = labelMap && labelMap.has(v) ? labelMap.get(v) : v;
      const opt = el("option", null, label);
      opt.value = v;
      selectEl.appendChild(opt);
    }
    selectEl.value = values.includes(currentValue) || currentValue === "all" ? currentValue : "all";
    return selectEl.value;
  }

  function syncBrowserSelects() {
    const facts = (state.snapshot && state.snapshot.facts) || [];
    const types = Array.from(new Set(facts.map((f) => f.memory_type).filter(Boolean))).sort();
    const entities = Array.from(new Set(facts.map((f) => (f.entity || "").trim()).filter(Boolean))).sort((a, b) => a.localeCompare(b, "el"));
    const domains = Array.from(new Set(facts.map((f) => (f.domain || "").trim() || "(χωρίς domain)"))).sort((a, b) => a.localeCompare(b, "el"));
    const origins = Array.from(new Set(facts.map((f) => ((f.origin_channel || "").trim() || "χωρίς κανάλι") + " / " + (f.provenance_source || "—")))).sort();
    const channels = Array.from(new Set(facts.map((f) => (f.applicable_channel || "").trim() || "channel-neutral"))).sort();
    const verifications = Array.from(new Set(facts.map((f) => f.verification_state).filter(Boolean))).sort();

    state.browserFilters.type = populateSelectOptions(dom["browser-type"], types, "Όλοι οι τύποι", state.browserFilters.type);
    state.browserFilters.entity = populateSelectOptions(dom["browser-entity"], entities, "Όλες οι οντότητες", state.browserFilters.entity);
    state.browserFilters.domain = populateSelectOptions(dom["browser-domain"], domains, "Όλα τα domains", state.browserFilters.domain);
    state.browserFilters.origin = populateSelectOptions(dom["browser-origin"], origins, "Όλες οι προελεύσεις", state.browserFilters.origin);
    state.browserFilters.channel = populateSelectOptions(dom["browser-channel"], channels, "Όλα τα κανάλια", state.browserFilters.channel);
    state.browserFilters.verification = populateSelectOptions(dom["browser-verification"], verifications, "Όλες οι καταστάσεις", state.browserFilters.verification);
  }

  function filteredFacts() {
    const facts = (state.snapshot && state.snapshot.facts) || [];
    const f = state.browserFilters;
    const q = foldGreek(f.search).trim();

    const list = facts.filter((item) => {
      if (f.status === "current_only" && item.effective_status !== "active") {
        return false;
      }
      if (f.status === "expiring_soon" && !item.expiring_soon) {
        return false;
      }
      if (f.status === "invalid_timestamp" && !item.timestamp_invalid) {
        return false;
      }
      if (f.status === "historical_only" && item.effective_status === "active") {
        return false;
      }
      if (!["all", "current_only", "expiring_soon", "invalid_timestamp", "historical_only"].includes(f.status) && item.effective_status !== f.status) {
        return false;
      }
      if (f.feedback && f.feedback !== "all") {
        const fb = item.feedback;
        if (f.feedback === "unavailable" && fb !== null) return false;
        if (f.feedback === "no_observations" && !(fb && !fb.observed)) return false;
        if (f.feedback === "with_feedback" && !(fb && fb.observed)) return false;
        if (f.feedback === "zero_counts" && !(fb && fb.observed && fb.helpful_count === 0 && fb.irrelevant_count === 0)) return false;
        if (f.feedback === "helpful" && !(fb && fb.observed && (fb.helpful_count > 0 || fb.last_feedback_kind === "helpful"))) return false;
        if (f.feedback === "irrelevant" && !(fb && fb.observed && (fb.irrelevant_count > 0 || fb.last_feedback_kind === "irrelevant"))) return false;
        if (f.feedback === "outdated" && !(fb && fb.observed && fb.last_feedback_kind === "outdated")) return false;
      }
      if (f.type !== "all" && item.memory_type !== f.type) {
        return false;
      }
      if (f.entity !== "all" && (item.entity || "").trim() !== f.entity) {
        return false;
      }
      const domVal = (item.domain || "").trim() || "(χωρίς domain)";
      if (f.domain !== "all" && domVal !== f.domain) {
        return false;
      }
      const origVal = ((item.origin_channel || "").trim() || "χωρίς κανάλι") + " / " + (item.provenance_source || "—");
      if (f.origin !== "all" && origVal !== f.origin) {
        return false;
      }
      const chVal = (item.applicable_channel || "").trim() || "channel-neutral";
      if (f.channel !== "all" && chVal !== f.channel) {
        return false;
      }
      if (f.verification !== "all" && item.verification_state !== f.verification) {
        return false;
      }
      if (q) {
        const hay = foldGreek([
          item.id, item.content, item.entity, item.attribute, item.domain,
          item.slot_key, item.memory_type, item.origin_channel,
        ].join(" "));
        if (!hay.includes(q)) {
          return false;
        }
      }
      return true;
    });

    list.sort((a, b) => {
      if (f.sort === "updated_asc") {
        return String(a.updated_at).localeCompare(String(b.updated_at));
      }
      if (f.sort === "valid_until_asc") {
        const ta = a.valid_until && a.valid_until_state === "valid" ? Date.parse(a.valid_until) : Number.POSITIVE_INFINITY;
        const tb = b.valid_until && b.valid_until_state === "valid" ? Date.parse(b.valid_until) : Number.POSITIVE_INFINITY;
        return ta - tb;
      }
      if (f.sort === "helpful_desc") {
        const ha = a.feedback && a.feedback.observed ? Number(a.feedback.helpful_count || 0) : -1;
        const hb = b.feedback && b.feedback.observed ? Number(b.feedback.helpful_count || 0) : -1;
        return hb - ha;
      }
      if (f.sort === "irrelevant_desc") {
        const ia = a.feedback && a.feedback.observed ? Number(a.feedback.irrelevant_count || 0) : -1;
        const ib = b.feedback && b.feedback.observed ? Number(b.feedback.irrelevant_count || 0) : -1;
        return ib - ia;
      }
      if (f.sort === "confidence_desc") {
        return (Number(b.confidence) || 0) - (Number(a.confidence) || 0);
      }
      if (f.sort === "importance_desc") {
        return (Number(b.importance) || 0) - (Number(a.importance) || 0);
      }
      if (f.sort === "recall_desc") {
        return (Number(b.recall_count) || 0) - (Number(a.recall_count) || 0);
      }
      if (f.sort === "revision_desc") {
        return (Number(b.revision) || 0) - (Number(a.revision) || 0);
      }
      return String(b.updated_at).localeCompare(String(a.updated_at));
    });
    return list;
  }

  function jumpToFact(factId) {
    if (!factId) {
      return;
    }
    state.selectedFactId = factId;
    state.browserFilters = {
      search: "", status: "all", feedback: "all", type: "all", entity: "all",
      domain: "all", origin: "all", channel: "all", verification: "all", sort: "updated_desc",
    };
    dom["browser-search"].value = "";
    dom["browser-status"].value = "all";
    dom["browser-feedback"].value = "all";
    dom["browser-sort"].value = "updated_desc";
    syncBrowserSelects();
    const list = filteredFacts();
    const idx = list.findIndex((x) => x.id === factId);
    state.browserPage = idx >= 0 ? Math.floor(idx / PAGE_SIZE) + 1 : 1;
    setActiveTab("browser");
    renderBrowser();
  }

  function jumpToBridgeCase(followupId) {
    if (!followupId) {
      return;
    }
    state.selectedBridgeId = followupId;
    state.selectedBridgeStage = null;
    state.bridgeFilters = { search: "", status: "all", trigger: "all", category: "all", channel: "all", delivery: "all", source: "all" };
    dom["bridge-search"].value = "";
    dom["bridge-status-filter"].value = "all";
    dom["bridge-category-filter"].value = "all";
    dom["bridge-delivery-filter"].value = "all";
    dom["bridge-source-filter"].value = "all";
    setActiveTab("bridge");
  }

  function jumpToBridgeTimelineForCase(followupId) {
    state.btFilters = { search: "", category: "all", type: "all", caseId: followupId || "all", severity: "all", sort: "desc" };
    dom["bt-search"].value = "";
    dom["bt-category"].value = "all";
    dom["bt-severity"].value = "all";
    dom["bt-sort"].value = "desc";
    setActiveTab("bridge-timeline");
  }

  function renderFactDetail(fact) {
    const pane = dom["browser-detail"];
    clearNode(pane);
    if (!fact) {
      pane.appendChild(el("div", "empty-state", "Επιλέξτε μια εγγραφή από τη λίστα για προβολή λεπτομερειών."));
      return;
    }

    const titleRow = el("div", "detail-title-row");
    titleRow.appendChild(el("span", statusBadgeClass(fact.effective_status), fact.effective_status));
    titleRow.appendChild(el("span", "pill", fact.effective_status === "active" ? "Τρέχουσα" : "Ιστορική / Μη ενεργή"));
    titleRow.appendChild(el("span", "pill", "rev " + fact.revision));
    titleRow.appendChild(el("span", "pill", fact.memory_type));
    pane.appendChild(titleRow);

    pane.appendChild(el("div", "detail-content-box", fact.content));

    const kv = el("div", "kv-grid");
    const validUntilLabel = fact.valid_until_state === "invalid"
      ? `Μη έγκυρη χρονοσήμανση (${String(fact.valid_until)})`
      : (fact.valid_until ? formatDate(fact.valid_until) : "Χωρίς λήξη (δεν υποθέτει μόνιμη εγκυρότητα)");
    const pairs = [
      ["ID", fact.id, true],
      ["Οντότητα", fact.entity || "—", false],
      ["Ιδιότητα (Attribute)", fact.attribute || "—", false],
      ["Πεδίο (Domain)", fact.domain || "—", false],
      ["Slot Key", fact.slot_key || "—", true],
      ["Επιβεβαίωση", fact.verification_state || "—", false],
      ["Βεβαιότητα (Confidence)", String(fact.confidence ?? "—"), false],
      ["Σπουδαιότητα (Importance)", String(fact.importance ?? "—"), false],
      ["Ακατέργαστο status", fact.status, false],
      ["Χρονική κατάσταση", fact.temporal_state || fact.effective_status, false],
      ["Καταγράφηκε (observed_at)", fact.observed_at ? formatDate(fact.observed_at) : "—", false],
      ["Ισχύει από", fact.valid_from_valid === false ? `Μη έγκυρη (${String(fact.valid_from || "")})` : formatDate(fact.valid_from), false],
      ["Ισχύει έως", validUntilLabel, false],
      ["Κανάλι Scope", fact.applicable_channel || "channel-neutral", false],
      ["Κανάλι προέλευσης", fact.origin_channel || "—", false],
      ["Πηγή (Provenance)", fact.provenance_source || "—", false],
      ["Ανακλήσεις", String(fact.recall_count ?? 0), false],
      ["Τελευταία ανάκληση", formatDate(fact.last_recalled_at), false],
      ["Ενημερώθηκε", formatDate(fact.updated_at), false],
    ];
    for (const [k, v, mono] of pairs) {
      const item = el("div", "kv-item");
      item.appendChild(el("div", "kv-label", k));
      item.appendChild(el("div", mono ? "kv-val mono" : "kv-val", v));
      kv.appendChild(item);
    }
    pane.appendChild(kv);

    // Feedback section (distinguishes unavailable table, no observations, and zero counts)
    const fbBox = el("div", "sub-list");
    fbBox.appendChild(el("h3", null, "Ανατροφοδότηση (fact_feedback)"));
    if (fact.feedback === null || fact.feedback === undefined) {
      fbBox.appendChild(el("div", "muted-note", "Ο πίνακας fact_feedback δεν είναι διαθέσιμος σε αυτή τη βάση."));
    } else if (!fact.feedback.observed) {
      fbBox.appendChild(el("div", "muted-note", "Δεν υπάρχουν καταγεγραμμένες παρατηρήσεις feedback για αυτή τη μνήμη."));
    } else {
      const fb = fact.feedback;
      const fbKv = el("div", "kv-grid");
      for (const [k, v] of [
        ["helpful_count", String(fb.helpful_count ?? 0)],
        ["irrelevant_count", String(fb.irrelevant_count ?? 0)],
        ["last_feedback_kind", fb.last_feedback_kind || "—"],
        ["last_feedback_at", fb.last_feedback_at ? formatDateSec(fb.last_feedback_at) : "—"],
      ]) {
        const item = el("div", "kv-item");
        item.appendChild(el("div", "kv-label", k));
        item.appendChild(el("div", "kv-val mono", v));
        fbKv.appendChild(item);
      }
      fbBox.appendChild(fbKv);
      if (fb.helpful_count === 0 && fb.irrelevant_count === 0) {
        fbBox.appendChild(el("div", "muted-note", "Καταγεγραμμένη παρατήρηση με μηδενικά helpful/irrelevant counts (π.χ. outdated)."));
      }
      fbBox.appendChild(el("div", "muted-note", "Το feedback αποτελεί σήμα σχετικότητας και δεν χαρακτηρίζει τη μνήμη ως εσφαλμένη."));
    }
    pane.appendChild(fbBox);

    const facts = (state.snapshot && state.snapshot.facts) || [];
    const byId = currentFactMap();
    const predecessors = facts.filter((x) => x.superseded_by === fact.id);
    const supIds = Array.isArray(fact.superseded_by_ids) ? fact.superseded_by_ids.filter((id) => id && byId.has(id) && id !== fact.superseded_by) : [];
    const mergedFrom = Array.isArray(fact.merged_from) ? fact.merged_from.filter((id) => id && byId.has(id)) : [];
    if (fact.superseded_by || predecessors.length || supIds.length || mergedFrom.length) {
      const lineageBox = el("div", "sub-list");
      lineageBox.appendChild(el("h3", null, "Γενεαλογία Αντικατάστασης & Συγχώνευσης (Εξουσιοδοτημένη)"));
      if (fact.superseded_by && byId.has(fact.superseded_by)) {
        const nextFact = byId.get(fact.superseded_by);
        const btn = el("button", "link-btn", "Αντικαταστάθηκε από: rev " + nextFact.revision + " • " + nextFact.content.slice(0, 80));
        btn.type = "button";
        btn.addEventListener("click", () => jumpToFact(nextFact.id));
        lineageBox.appendChild(btn);
      }
      for (const sid of supIds) {
        const sf = byId.get(sid);
        const btn = el("button", "link-btn", "Split/superseded_by_ids: rev " + sf.revision + " • " + sf.content.slice(0, 80));
        btn.type = "button";
        btn.addEventListener("click", () => jumpToFact(sf.id));
        lineageBox.appendChild(btn);
      }
      for (const mid of mergedFrom) {
        const mf = byId.get(mid);
        const btn = el("button", "link-btn", "Συγχωνεύτηκε από (merged_from): rev " + mf.revision + " • " + mf.content.slice(0, 80));
        btn.type = "button";
        btn.addEventListener("click", () => jumpToFact(mf.id));
        lineageBox.appendChild(btn);
      }
      for (const prev of predecessors) {
        const btn = el("button", "link-btn", "Αντικατέστησε την: rev " + prev.revision + " • " + prev.content.slice(0, 80));
        btn.type = "button";
        btn.addEventListener("click", () => jumpToFact(prev.id));
        lineageBox.appendChild(btn);
      }
      pane.appendChild(lineageBox);
    }

    const rels = ((state.snapshot && state.snapshot.relations) || []).filter((r) => r.source_fact_id === fact.id);
    if (rels.length) {
      const relBox = el("div", "sub-list");
      relBox.appendChild(el("h3", null, "Συνδεδεμένες Τρέχουσες Ακμές (" + rels.length + ")"));
      for (const r of rels) {
        const polLabel = r.polarity === "negated" ? " [ΑΡΝΗΣΗ]" : "";
        const btn = el("button", "link-btn", `${r.subject_name} —${r.predicate}→ ${r.object_name}${polLabel}`);
        btn.type = "button";
        btn.addEventListener("click", () => {
          state.graphSelectedEdgeId = r.id;
          state.graphSelectedNode = null;
          setActiveTab("graph");
          renderGraph();
        });
        relBox.appendChild(btn);
      }
      pane.appendChild(relBox);
    }

    // Bidirectional link to authorized Bridge follow-ups referencing this fact.
    const br = currentBridge();
    if (br && br.status === "ok") {
      const matchingFus = (br.followups || []).filter((fu) =>
        fu.bound_fact_id === fact.id
        || fu.root_fact_id === fact.id
        || fu.dependency_fact_id === fact.id
        || (fu.fact_links || []).some((lk) => lk.accessible && lk.fact_id === fact.id)
      );
      if (matchingFus.length) {
        const brBox = el("div", "sub-list");
        brBox.appendChild(el("h3", null, `Σχετικά Bridge Follow-ups (${matchingFus.length})`));
        for (const fu of matchingFus) {
          const role = fu.bound_fact_id === fact.id ? "bound" : "linked";
          const title = fu.title_redacted ? "[Πηγή μη εξουσιοδοτημένη]" : (fu.title || fu.id);
          const btn = el("button", "link-btn", `[${fu.status} • ${role}] ${title}`);
          btn.type = "button";
          btn.addEventListener("click", () => jumpToBridgeCase(fu.id));
          brBox.appendChild(btn);
        }
        pane.appendChild(brBox);
      }
    }
  }

  function renderBrowser() {
    if (!state.snapshot) {
      clearNode(dom["browser-list"]);
      clearNode(dom["browser-detail"]);
      dom["browser-count"].textContent = "0 εγγραφές";
      return;
    }
    syncBrowserSelects();
    const list = filteredFacts();
    const totalPages = Math.max(1, Math.ceil(list.length / PAGE_SIZE));
    if (state.browserPage > totalPages) {
      state.browserPage = totalPages;
    }
    if (state.browserPage < 1) {
      state.browserPage = 1;
    }

    const start = (state.browserPage - 1) * PAGE_SIZE;
    const pageItems = list.slice(start, start + PAGE_SIZE);
    dom["browser-count"].textContent = `${list.length} από ${state.snapshot.facts.length} ορατές εγγραφές`;
    dom["browser-page-info"].textContent = `Σελίδα ${state.browserPage}/${totalPages}`;
    dom["browser-prev"].disabled = state.browserPage <= 1;
    dom["browser-next"].disabled = state.browserPage >= totalPages;

    if (!state.selectedFactId || !list.some((f) => f.id === state.selectedFactId)) {
      state.selectedFactId = pageItems.length ? pageItems[0].id : (list.length ? list[0].id : null);
    }

    const listEl = dom["browser-list"];
    clearNode(listEl);
    if (!pageItems.length) {
      listEl.appendChild(el("div", "empty-state", "Καμία μνήμη δεν ταιριάζει με τα τρέχοντα φίλτρα."));
      renderFactDetail(null);
      return;
    }

    const byId = currentFactMap();
    for (const fact of pageItems) {
      const btn = el("button", "fact-row" + (fact.id === state.selectedFactId ? " selected" : "") + (fact.effective_status !== "active" ? " historical" : ""));
      btn.type = "button";
      btn.setAttribute("role", "option");
      btn.setAttribute("aria-selected", fact.id === state.selectedFactId ? "true" : "false");

      const top = el("div", "fact-row-top");
      top.appendChild(el("span", statusBadgeClass(fact.effective_status), fact.effective_status));
      top.appendChild(el("span", "pill", fact.effective_status === "active" ? "Τρέχουσα" : "Ιστορική"));
      if (fact.applicable_channel) {
        top.appendChild(el("span", "badge badge-info", fact.applicable_channel));
      }
      if (fact.expiring_soon) {
        top.appendChild(el("span", "badge badge-warn", "λήγει ≤7ημ"));
      }
      if (fact.timestamp_invalid) {
        top.appendChild(el("span", "badge badge-error", "invalid ts"));
      }
      if (fact.feedback && fact.feedback.observed) {
        const fbLabel = (fact.feedback.helpful_count > 0 || fact.feedback.irrelevant_count > 0)
          ? `+${fact.feedback.helpful_count}/-${fact.feedback.irrelevant_count}`
          : (fact.feedback.last_feedback_kind || "fb:0");
        top.appendChild(el("span", "pill mono", fbLabel));
      }
      if (fact.entity) {
        top.appendChild(el("span", "pill", fact.entity));
      }
      top.appendChild(el("span", "muted-note", fact.memory_type));
      btn.appendChild(top);
      btn.appendChild(el("div", "fact-row-content", fact.content));

      const meta = el("div", "fact-row-meta");
      meta.appendChild(el("span", null, "rev " + fact.revision));
      meta.appendChild(el("span", null, "conf " + fact.confidence));
      if (fact.domain) {
        meta.appendChild(el("span", null, fact.domain));
      }
      if (fact.origin_channel) {
        meta.appendChild(el("span", null, fact.origin_channel));
      }
      meta.appendChild(el("span", null, formatDate(fact.updated_at)));
      btn.appendChild(meta);

      btn.addEventListener("click", () => {
        state.selectedFactId = fact.id;
        renderBrowser();
      });
      listEl.appendChild(btn);
    }

    renderFactDetail(byId.get(state.selectedFactId) || pageItems[0]);
  }

  function edgeNodeKey(id, name) {
    return id || ("name:" + foldGreek(name));
  }

  function buildGraphModel() {
    const snap = state.snapshot;
    if (!snap) {
      return { nodes: [], edges: [], predicates: [], channels: [], allEligibleEdges: [], activeById: new Map() };
    }
    const f = state.graphFilters;
    const q = foldGreek(f.search).trim();
    const activeFacts = snap.facts.filter((item) => item.effective_status === "active");
    const activeById = new Map(activeFacts.map((item) => [item.id, item]));
    const factById = new Map(snap.facts.map((item) => [item.id, item]));

    const gStatus = f.status || (f.showHistorical ? "all" : "current");
    const combinedRels = (gStatus !== "current" || f.showHistorical)
      ? [
        ...(snap.relations || []).map((r) => ({ ...r, _isHistoricalEdge: false })),
        ...(snap.historical_relations || []).map((r) => ({ ...r, _isHistoricalEdge: true })),
      ]
      : (snap.relations || []).map((r) => ({ ...r, _isHistoricalEdge: false }));

    const allPredicates = Array.from(new Set(combinedRels.map((r) => r.predicate).filter(Boolean))).sort();
    const allChannels = Array.from(new Set([
      ...combinedRels.map((r) => (r.applicable_channel || "").trim() || "channel-neutral"),
      ...activeFacts.map((x) => (x.applicable_channel || "").trim() || "channel-neutral"),
    ])).sort();

    const baseEdges = combinedRels.filter((edge) => {
      const isHist = Boolean(edge._isHistoricalEdge) || (edge.effective_status && edge.effective_status !== "active");
      const edgeTState = edge.temporal_state || edge.effective_status || edge.status || "active";
      if (gStatus === "current" && isHist) {
        return false;
      }
      if (gStatus === "historical" && !isHist) {
        return false;
      }
      if (!["current", "all", "historical"].includes(gStatus) && edgeTState !== gStatus) {
        return false;
      }
      if (!isHist && !activeById.has(edge.source_fact_id)) {
        return false;
      }
      if (f.polarity !== "all" && edge.polarity !== f.polarity) {
        return false;
      }
      if (f.predicate !== "all" && edge.predicate !== f.predicate) {
        return false;
      }
      const ch = (edge.applicable_channel || "").trim() || "channel-neutral";
      if (f.channel !== "all" && ch !== f.channel) {
        return false;
      }
      if (q && f.hopMode === "all") {
        const hay = foldGreek([edge.subject_name, edge.predicate, edge.object_name].join(" "));
        if (!hay.includes(q)) {
          return false;
        }
      }
      return true;
    });

    // Optional manual 1-hop / 2-hop neighborhood filter around selected entity.
    let filteredEdges = baseEdges;
    let allowedNodeKeys = null;
    if ((f.hopMode === "1" || f.hopMode === "2") && state.graphSelectedNode) {
      const maxHops = Number(f.hopMode);
      const dist = new Map([[state.graphSelectedNode, 0]]);
      const queue = [state.graphSelectedNode];
      while (queue.length) {
        const cur = queue.shift();
        const d = dist.get(cur);
        if (d >= maxHops) {
          continue;
        }
        for (const e of baseEdges) {
          const sk = edgeNodeKey(e.subject_entity_id, e.subject_name);
          const ok = edgeNodeKey(e.object_entity_id, e.object_name);
          if (sk === cur && !dist.has(ok)) {
            dist.set(ok, d + 1);
            queue.push(ok);
          } else if (ok === cur && !dist.has(sk)) {
            dist.set(sk, d + 1);
            queue.push(sk);
          }
        }
      }
      allowedNodeKeys = new Set(dist.keys());
      filteredEdges = baseEdges.filter((e) => {
        const sk = edgeNodeKey(e.subject_entity_id, e.subject_name);
        const ok = edgeNodeKey(e.object_entity_id, e.object_name);
        return allowedNodeKeys.has(sk) && allowedNodeKeys.has(ok);
      });
    }

    const nodeMap = new Map();
    function ensureNode(id, name, connected) {
      const key = edgeNodeKey(id, name);
      if (!nodeMap.has(key)) {
        nodeMap.set(key, {
          id: key, entityId: id || "", name: name || key,
          connected: Boolean(connected), currentFacts: [], edgeCount: 0,
        });
      }
      const n = nodeMap.get(key);
      if (connected) {
        n.connected = true;
      }
      if (name && n.name === key) {
        n.name = name;
      }
      return n;
    }

    for (const edge of filteredEdges) {
      const s = ensureNode(edge.subject_entity_id, edge.subject_name, true);
      const o = ensureNode(edge.object_entity_id, edge.object_name, true);
      s.edgeCount += 1;
      o.edgeCount += 1;
    }

    const factsByEntityKey = new Map();
    for (const fact of activeFacts) {
      const ch = (fact.applicable_channel || "").trim() || "channel-neutral";
      if (f.channel !== "all" && ch !== f.channel) {
        continue;
      }
      const entName = (fact.entity || "").trim();
      if (!entName) {
        continue;
      }
      const key = edgeNodeKey(fact.entity_id, entName);
      if (!factsByEntityKey.has(key)) {
        factsByEntityKey.set(key, []);
      }
      factsByEntityKey.get(key).push(fact);
      if (f.showIsolated && (!allowedNodeKeys || allowedNodeKeys.has(key))) {
        if (!q || foldGreek(entName).includes(q)) {
          ensureNode(fact.entity_id, entName, false);
        }
      }
    }

    for (const node of nodeMap.values()) {
      node.currentFacts = factsByEntityKey.get(node.id) || [];
    }

    const nodes = Array.from(nodeMap.values()).sort((a, b) => {
      if (a.connected !== b.connected) {
        return a.connected ? -1 : 1;
      }
      return b.currentFacts.length - a.currentFacts.length || a.name.localeCompare(b.name, "el");
    });

    return { nodes, edges: filteredEdges, allEligibleEdges: baseEdges, predicates: allPredicates, channels: allChannels, activeById, factById };
  }

  function computeManualPaths(nodeId, edges) {
    const oneHop = [];
    const twoHop = [];
    const adj = new Map();
    for (const e of edges) {
      const sk = edgeNodeKey(e.subject_entity_id, e.subject_name);
      const ok = edgeNodeKey(e.object_entity_id, e.object_name);
      if (!adj.has(sk)) adj.set(sk, []);
      if (!adj.has(ok)) adj.set(ok, []);
      adj.get(sk).push({ edge: e, dir: "out", next: ok, nextName: e.object_name });
      adj.get(ok).push({ edge: e, dir: "in", next: sk, nextName: e.subject_name });
    }
    const first = adj.get(nodeId) || [];
    for (const step1 of first.slice(0, 12)) {
      oneHop.push({
        label: step1.dir === "out"
          ? `${step1.edge.subject_name} —${step1.edge.predicate}→ ${step1.edge.object_name}`
          : `${step1.edge.subject_name} —${step1.edge.predicate}→ ${step1.edge.object_name} (εισερχ.)`,
        edgeIds: [step1.edge.id],
        nodeIds: [nodeId, step1.next],
        polarity: step1.edge.polarity,
      });
      const second = adj.get(step1.next) || [];
      for (const step2 of second) {
        if (step2.edge.id === step1.edge.id || step2.next === nodeId) {
          continue;
        }
        if (twoHop.length >= 16) {
          break;
        }
        twoHop.push({
          label: `${step1.nextName} ↔ ${step2.nextName} (${step1.edge.predicate} → ${step2.edge.predicate})`,
          edgeIds: [step1.edge.id, step2.edge.id],
          nodeIds: [nodeId, step1.next, step2.next],
          polarity: (step1.edge.polarity === "negated" || step2.edge.polarity === "negated") ? "negated" : "positive",
        });
      }
    }
    return { oneHop, twoHop };
  }

  function computeGraphLayout(nodes, edges) {
    const cacheKey = nodes.map((n) => n.id).join("|") + "::" + edges.map((e) => e.id).join("|");
    if (state.graphCacheKey === cacheKey && state.graphLayout) {
      return state.graphLayout;
    }
    const pos = new Map();
    const connectedNodes = nodes.filter((n) => n.connected);
    const isolatedNodes = nodes.filter((n) => !n.connected);

    if (connectedNodes.length > 0) {
      const cx = 480;
      const cy = isolatedNodes.length ? 225 : 300;
      const rad = Math.min(185, Math.max(95, connectedNodes.length * 24));
      connectedNodes.forEach((n, idx) => {
        const angle = (2 * Math.PI * idx) / connectedNodes.length - Math.PI / 2;
        pos.set(n.id, { x: cx + rad * Math.cos(angle), y: cy + rad * Math.sin(angle) });
      });

      const nodeIndex = new Map(connectedNodes.map((n, i) => [n.id, i]));
      const vx = new Float64Array(connectedNodes.length);
      const vy = new Float64Array(connectedNodes.length);
      for (let step = 0; step < 90; step++) {
        for (let i = 0; i < connectedNodes.length; i++) {
          const pi = pos.get(connectedNodes[i].id);
          let fx = (cx - pi.x) * 0.015;
          let fy = (cy - pi.y) * 0.015;
          for (let j = 0; j < connectedNodes.length; j++) {
            if (i === j) {
              continue;
            }
            const pj = pos.get(connectedNodes[j].id);
            const dx = pi.x - pj.x;
            const dy = pi.y - pj.y;
            let d2 = dx * dx + dy * dy;
            if (d2 < 16) {
              d2 = 16;
            }
            const rep = 4200 / d2;
            const d = Math.sqrt(d2);
            fx += (dx / d) * rep;
            fy += (dy / d) * rep;
          }
          vx[i] = (vx[i] + fx) * 0.72;
          vy[i] = (vy[i] + fy) * 0.72;
        }
        for (const e of edges) {
          const sk = e.subject_entity_id || ("name:" + foldGreek(e.subject_name));
          const ok = e.object_entity_id || ("name:" + foldGreek(e.object_name));
          const si = nodeIndex.get(sk);
          const oi = nodeIndex.get(ok);
          if (si === undefined || oi === undefined) {
            continue;
          }
          const ps = pos.get(sk);
          const po = pos.get(ok);
          const dx = po.x - ps.x;
          const dy = po.y - ps.y;
          const d = Math.max(1, Math.hypot(dx, dy));
          const force = (d - 165) * 0.05;
          const fx = (dx / d) * force;
          const fy = (dy / d) * force;
          vx[si] += fx;
          vy[si] += fy;
          vx[oi] -= fx;
          vy[oi] -= fy;
        }
        for (let i = 0; i < connectedNodes.length; i++) {
          const p = pos.get(connectedNodes[i].id);
          p.x = Math.max(90, Math.min(870, p.x + vx[i]));
          p.y = Math.max(65, Math.min(isolatedNodes.length ? 360 : 525, p.y + vy[i]));
        }
      }
    }

    if (isolatedNodes.length > 0) {
      const startY = connectedNodes.length > 0 ? 430 : 85;
      const cols = 5;
      const colStep = 172;
      const rowStep = 82;
      isolatedNodes.forEach((n, idx) => {
        const col = idx % cols;
        const row = Math.floor(idx / cols);
        const totalInRow = Math.min(cols, isolatedNodes.length - row * cols);
        const rowWidth = (totalInRow - 1) * colStep;
        const x0 = 480 - rowWidth / 2;
        pos.set(n.id, { x: x0 + col * colStep, y: startY + row * rowStep });
      });
    }

    state.graphCacheKey = cacheKey;
    state.graphLayout = pos;
    return pos;
  }

  function applyGraphTransform() {
    const t = state.graphTransform;
    dom["graph-viewport"].setAttribute("transform", `translate(${t.x.toFixed(1)}, ${t.y.toFixed(1)}) scale(${t.k.toFixed(3)})`);
  }

  function renderGraphInspector(model) {
    const pane = dom["graph-inspector"];
    clearNode(pane);
    if (!model) {
      pane.appendChild(el("div", "empty-state", "Δεν υπάρχει διαθέσιμο στιγμιότυπο."));
      return;
    }

    if (state.graphSelectedEdgeId) {
      const edge = model.edges.find((e) => e.id === state.graphSelectedEdgeId);
      if (edge) {
        const titleRow = el("div", "detail-title-row");
        titleRow.appendChild(el("span", edge.polarity === "negated" ? "badge badge-forgotten" : "badge badge-active", edge.polarity));
        titleRow.appendChild(el("span", "pill", edge.predicate));
        titleRow.appendChild(el("span", "pill", "conf " + edge.confidence));
        pane.appendChild(titleRow);
        pane.appendChild(el("div", "detail-content-box", `${edge.subject_name} —${edge.predicate}→ ${edge.object_name}`));

        const kv = el("div", "kv-grid");
        const edgeUntilLabel = edge.valid_until_state === "invalid"
          ? `Μη έγκυρη (${String(edge.valid_until || "")})`
          : (edge.valid_until ? formatDate(edge.valid_until) : "Χωρίς λήξη (όχι μόνιμη)");
        for (const [k, v] of [
          ["Κατεύθυνση", `${edge.subject_name} → ${edge.object_name}`],
          ["Πολικότητα", edge.polarity],
          ["Χρονική κατάσταση", edge.temporal_state || edge.effective_status || edge.status || "active"],
          ["Ακατέργαστο status", edge.status || "active"],
          ["Κανάλι Scope", edge.applicable_channel || "channel-neutral"],
          ["Προέλευση πηγής", `${edge.source_origin_channel || "—"} / ${edge.source_provenance || "—"}`],
          ["Επιβεβαίωση πηγής", edge.source_verification_state || "—"],
          ["Κατάσταση πηγής", edge.source_effective_status || "—"],
          ["Ισχύς ακμής από", edge.valid_from_valid === false ? `Μη έγκυρη (${String(edge.valid_from || "")})` : formatDate(edge.valid_from)],
          ["Ισχύς ακμής έως", edgeUntilLabel],
        ]) {
          const item = el("div", "kv-item");
          item.appendChild(el("div", "kv-label", k));
          item.appendChild(el("div", "kv-val", v));
          kv.appendChild(item);
        }
        pane.appendChild(kv);

        const sourceFact = model.factById.get(edge.source_fact_id) || model.activeById.get(edge.source_fact_id);
        const srcBox = el("div", "sub-list");
        srcBox.appendChild(el("h3", null, "Εξουσιοδοτημένη Πηγή Μνήμης"));
        if (sourceFact) {
          srcBox.appendChild(el("div", "detail-content-box", sourceFact.content));
          if (sourceFact.feedback && sourceFact.feedback.observed) {
            srcBox.appendChild(el("div", "muted-note", `Feedback πηγής (σχετικότητα μόνο): helpful=${sourceFact.feedback.helpful_count}, irrelevant=${sourceFact.feedback.irrelevant_count}` + (sourceFact.feedback.last_feedback_kind ? `, kind=${sourceFact.feedback.last_feedback_kind}` : "")));
          }
          const btn = el("button", "link-btn", `Άνοιγμα στις Μνήμες (${sourceFact.effective_status} • rev ${sourceFact.revision})`);
          btn.type = "button";
          btn.addEventListener("click", () => jumpToFact(sourceFact.id));
          srcBox.appendChild(btn);
        } else {
          srcBox.appendChild(el("div", "muted-note", "Η πηγή δεν είναι πλέον ενεργή ή ορατή."));
        }
        pane.appendChild(srcBox);
        return;
      }
      state.graphSelectedEdgeId = null;
    }

    if (state.graphSelectedNode) {
      const node = model.nodes.find((n) => n.id === state.graphSelectedNode);
      if (node) {
        const titleRow = el("div", "detail-title-row");
        titleRow.appendChild(el("span", node.connected ? "badge badge-future" : "badge badge-archived", node.connected ? "Συνδεδεμένη" : "Απομονωμένη"));
        titleRow.appendChild(el("span", "pill", node.currentFacts.length + " τρέχοντα γεγονότα"));
        if (state.graphHighlightedPathEdgeIds.size > 0) {
          const clrBtn = el("button", "btn btn-small", "Καθαρισμός διαδρομής");
          clrBtn.type = "button";
          clrBtn.addEventListener("click", () => {
            state.graphHighlightedPathEdgeIds.clear();
            state.graphHighlightedPathNodeIds.clear();
            renderGraph();
          });
          titleRow.appendChild(clrBtn);
        }
        pane.appendChild(titleRow);
        pane.appendChild(el("div", "detail-content-box", node.name));

        const outgoing = model.allEligibleEdges.filter((e) => edgeNodeKey(e.subject_entity_id, e.subject_name) === node.id);
        const incoming = model.allEligibleEdges.filter((e) => edgeNodeKey(e.object_entity_id, e.object_name) === node.id);

        function renderDirSection(title, relList) {
          const box = el("div", "sub-list");
          box.appendChild(el("h3", null, `${title} (${relList.length})`));
          if (!relList.length) {
            box.appendChild(el("div", "muted-note", "Καμία καταγεγραμμένη σχέση."));
          } else {
            for (const r of relList) {
              const tags = [];
              if (r.polarity === "negated") tags.push("negated");
              if (r.effective_status && r.effective_status !== "active") tags.push(r.effective_status);
              if (r.applicable_channel) tags.push(r.applicable_channel);
              const suffix = tags.length ? ` [${tags.join(" · ")}]` : "";
              const btn = el("button", "link-btn", `${r.subject_name} —${r.predicate}→ ${r.object_name}${suffix}`);
              btn.type = "button";
              btn.addEventListener("click", () => {
                state.graphSelectedEdgeId = r.id;
                state.graphSelectedNode = null;
                state.graphHighlightedPathEdgeIds.clear();
                state.graphHighlightedPathNodeIds.clear();
                renderGraph();
              });
              box.appendChild(btn);
            }
          }
          pane.appendChild(box);
        }
        renderDirSection("Εξερχόμενες Σχέσεις", outgoing);
        renderDirSection("Εισερχόμενες Σχέσεις", incoming);

        const paths = computeManualPaths(node.id, model.allEligibleEdges);
        if (paths.twoHop.length || paths.oneHop.length) {
          const pBox = el("div", "sub-list");
          pBox.appendChild(el("h3", null, "Χειροκίνητη Εξερεύνηση Διαδρομών (1-hop / 2-hop)"));
          pBox.appendChild(el("div", "muted-note", "Δεν πρόκειται για καταγεγραμμένη ανάκληση agent· είναι υπολογισμένη διέλευση αποθηκευμένων σχέσεων."));
          for (const p of paths.twoHop.slice(0, 8)) {
            const btn = el("button", "link-btn", `[2-hop${p.polarity === "negated" ? " · negated" : ""}] ${p.label}`);
            btn.type = "button";
            btn.addEventListener("click", () => {
              state.graphHighlightedPathEdgeIds = new Set(p.edgeIds);
              state.graphHighlightedPathNodeIds = new Set(p.nodeIds);
              renderGraph();
            });
            pBox.appendChild(btn);
          }
          for (const p of paths.oneHop.slice(0, 6)) {
            const btn = el("button", "link-btn", `[1-hop${p.polarity === "negated" ? " · negated" : ""}] ${p.label}`);
            btn.type = "button";
            btn.addEventListener("click", () => {
              state.graphHighlightedPathEdgeIds = new Set(p.edgeIds);
              state.graphHighlightedPathNodeIds = new Set(p.nodeIds);
              renderGraph();
            });
            pBox.appendChild(btn);
          }
          pane.appendChild(pBox);
        }

        const factsBox = el("div", "sub-list");
        factsBox.appendChild(el("h3", null, "Εξουσιοδοτημένες Τρέχουσες Μνήμες"));
        if (!node.currentFacts.length) {
          factsBox.appendChild(el("div", "muted-note", "Δεν υπάρχουν άμεσα τρέχουσες μνήμες με αυτή την οντότητα ως κύριο entity."));
        } else {
          for (const f of node.currentFacts) {
            const btn = el("button", "link-btn", `[${f.memory_type} • rev ${f.revision}] ${f.content}`);
            btn.type = "button";
            btn.addEventListener("click", () => jumpToFact(f.id));
            factsBox.appendChild(btn);
          }
        }
        pane.appendChild(factsBox);
        return;
      }
      state.graphSelectedNode = null;
    }

    if (state.observedTraceId) {
      const rtSnap = (state.snapshot && state.snapshot.recall_traces) || {};
      const obsTrace = (rtSnap.traces || []).find((t) => t.trace_id === state.observedTraceId);
      if (obsTrace) {
        const titleRow = el("div", "detail-title-row");
        titleRow.appendChild(el("span", "badge badge-observed", "Observed Trace"));
        titleRow.appendChild(el("span", "pill mono", obsTrace.trace_id));
        pane.appendChild(titleRow);
        pane.appendChild(el("div", "muted-note", `Απεικονίζονται μόνο οι εξουσιοδοτημένες ακμές που διασχίστηκαν σε αυτή την ανάκληση (${obsTrace.authorized_channel}, ${obsTrace.total_latency_ms} ms).`));
        const rawEdges = obsTrace.traversed_edges || [];
        // Group duplicate traversals of the same (rel_id, hop_depth) preferring selected stage
        const edgeDedup = new Map();
        for (const e of rawEdges) {
          const dk = `${e.rel_id}|${e.hop_depth}`;
          const prev = edgeDedup.get(dk);
          if (!prev) {
            edgeDedup.set(dk, { edge: e, stages: [e.stage], selected: Boolean(e.selected) });
          } else {
            if (!prev.stages.includes(e.stage)) prev.stages.push(e.stage);
            if (e.selected) {
              prev.edge = e;
              prev.selected = true;
            }
          }
        }
        const uniqueEdges = Array.from(edgeDedup.values());
        const box = el("div", "sub-list");
        box.appendChild(el("h3", null, `Παρατηρημένες Ακμές (${uniqueEdges.length} μοναδικές / ${rawEdges.length} διελεύσεις)`));
        for (const item of uniqueEdges) {
          const e = item.edge;
          const stLabel = item.stages.join(", ");
          const selTag = item.selected ? " · selected" : "";
          const btn = el("button", "link-btn", `[${e.hop_depth}-hop · ${e.direction}${selTag}] ${e.subject_name} —${e.predicate}→ ${e.object_name} (${stLabel})`);
          btn.type = "button";
          btn.addEventListener("click", () => jumpToFact(e.source_fact_id));
          box.appendChild(btn);
        }
        pane.appendChild(box);
        const backBtn = el("button", "btn btn-small", "Επιστροφή στις Ανακλήσεις Μνήμης");
        backBtn.type = "button";
        backBtn.addEventListener("click", () => {
          state.selectedTraceId = obsTrace.trace_id;
          setActiveTab("recalls");
        });
        pane.appendChild(backBtn);
        return;
      }
    }

    pane.appendChild(el("div", "empty-state", "Κάντε κλικ σε έναν κόμβο ή μια ακμή του γράφου για να δείτε εισερχόμενες/εξερχόμενες σχέσεις, διαδρομές 1-hop/2-hop και την πηγή."));
  }

  function renderGraph() {
    const snap = state.snapshot;
    if (!snap) {
      clearNode(dom["graph-edges"]);
      clearNode(dom["graph-nodes"]);
      renderGraphInspector(null);
      return;
    }
    const model = buildGraphModel();
    state.graphFilters.predicate = populateSelectOptions(
      dom["graph-predicate"], model.predicates, "Όλες οι σχέσεις", state.graphFilters.predicate
    );
    state.graphFilters.channel = populateSelectOptions(
      dom["graph-channel"], model.channels, "Όλα τα κανάλια", state.graphFilters.channel
    );
    const totalStored = (snap.relations || []).length + (state.graphFilters.showHistorical ? (snap.historical_relations || []).length : 0);
    dom["graph-empty-banner"].hidden = totalStored !== 0;
    dom["graph-try-demo"].hidden = state.demoMode;
    dom["graph-summary"].textContent = `${model.nodes.length} οντότητες • ${model.edges.length} ακμές` + (state.graphFilters.hopMode !== "all" && state.graphSelectedNode ? ` (${state.graphFilters.hopMode}-hop)` : "");
    const rt = snap.recall_telemetry || {};
    const h1 = rt.recalled_1_hop === null || rt.recalled_1_hop === undefined ? "μη καταγεγραμμένο" : String(rt.recalled_1_hop);
    const h2 = rt.recalled_2_hop === null || rt.recalled_2_hop === undefined ? "μη καταγεγραμμένο" : String(rt.recalled_2_hop);
    const traceSnap = snap.recall_traces || {};
    const activeObserved = state.observedTraceId
      ? ((traceSnap.traces || []).find((t) => t.trace_id === state.observedTraceId) || null)
      : null;
    if (state.observedTraceId && !activeObserved) {
      state.observedTraceId = null;
    }
    const observedEdgeMap = new Map();
    const observedStartNodes = new Set();
    const observedTargetNodes = new Set();
    if (activeObserved) {
      for (const te of (activeObserved.traversed_edges || [])) {
        if (!observedEdgeMap.has(te.rel_id) || te.selected) {
          observedEdgeMap.set(te.rel_id, te);
        }
        const sk = edgeNodeKey(te.subject_entity_id, te.subject_name);
        const ok = edgeNodeKey(te.object_entity_id, te.object_name);
        if (te.hop_depth === 1) {
          observedStartNodes.add(sk);
        } else {
          observedTargetNodes.add(sk);
        }
        observedTargetNodes.add(ok);
      }
      const startNames = Array.from(new Set(
        (activeObserved.traversed_edges || []).filter((te) => te.hop_depth === 1).map((te) => te.subject_name || te.subject_entity_id)
      ));
      dom["graph-observed-banner"].hidden = false;
      dom["graph-observed-text"].textContent =
        ` Ίχνος ${activeObserved.trace_id} · Αφετηρία: ${startNames.join(", ") || "—"} · Κατεύθυνση: outgoing · Μέγιστο βάθος: ${activeObserved.max_hop}-hop · ${observedEdgeMap.size} παρατηρημένες ακμές (όχι χειροκίνητη εξερεύνηση).`;
      dom["graph-recall-note"].textContent =
        `Ενεργή παρατηρημένη διαδρομή από τον πίνακα recall_traces (${activeObserved.trace_id}). Υπογραμμίζονται αποκλειστικά οι εξουσιοδοτημένες σχέσεις που διασχίστηκαν σε αυτή την ανάκληση.`;
    } else {
      dom["graph-observed-banner"].hidden = true;
      dom["graph-recall-note"].textContent = traceSnap.status === "ok"
        ? `Πραγματικοί μετρητές: recalled_1_hop=${h1}, recalled_2_hop=${h2}. Επιλέξτε ένα ίχνος στην καρτέλα «Ανακλήσεις Μνήμης» για παρατηρημένη διαδρομή — οι υπόλοιπες επιλογές 1-hop/2-hop είναι χειροκίνητη εξερεύνηση.`
        : `Πραγματικοί μετρητές agent recall: recalled_1_hop=${h1}, recalled_2_hop=${h2}. Ο πίνακας recall_traces είναι απενεργοποιημένος ή μη διαθέσιμος — η προβολή 1-hop/2-hop είναι χειροκίνητη εξερεύνηση αποθηκευμένων σχέσεων.`;
    }

    const layout = computeGraphLayout(model.nodes, model.edges);
    const edgesHost = dom["graph-edges"];
    const nodesHost = dom["graph-nodes"];
    clearNode(edgesHost);
    clearNode(nodesHost);

    const pairCounts = new Map();
    for (const e of model.edges) {
      const sk = e.subject_entity_id || ("name:" + foldGreek(e.subject_name));
      const ok = e.object_entity_id || ("name:" + foldGreek(e.object_name));
      const pairKey = [sk, ok].sort().join("<>");
      pairCounts.set(pairKey, (pairCounts.get(pairKey) || 0) + 1);
    }
    const pairSeen = new Map();

    // Compute layout centroid so edge labels push outward away from triangle/cycle interiors.
    let gCx = 0;
    let gCy = 0;
    let gCnt = 0;
    for (const node of model.nodes) {
      const np = layout.get(node.id);
      if (np && node.connected) {
        gCx += np.x;
        gCy += np.y;
        gCnt += 1;
      }
    }
    if (gCnt > 0) {
      gCx /= gCnt;
      gCy /= gCnt;
    } else {
      gCx = 480;
      gCy = 300;
    }
    const placedLabels = [];

    for (const e of model.edges) {
      const sk = e.subject_entity_id || ("name:" + foldGreek(e.subject_name));
      const ok = e.object_entity_id || ("name:" + foldGreek(e.object_name));
      const p1 = layout.get(sk);
      const p2 = layout.get(ok);
      if (!p1 || !p2) {
        continue;
      }
      const dx = p2.x - p1.x;
      const dy = p2.y - p1.y;
      const dist = Math.max(1, Math.hypot(dx, dy));
      const ux = dx / dist;
      const uy = dy / dist;
      const rPad = 25;
      const sx = p1.x + ux * rPad;
      const sy = p1.y + uy * rPad;
      const ex = p2.x - ux * (rPad + 3);
      const ey = p2.y - uy * (rPad + 3);
      const pairKey = [sk, ok].sort().join("<>");
      const total = pairCounts.get(pairKey) || 1;
      const idx = pairSeen.get(pairKey) || 0;
      pairSeen.set(pairKey, idx + 1);
      const curveOffset = total > 1 ? (idx - (total - 1) / 2) * 34 : 0;
      const cx = (sx + ex) / 2 + (-uy) * curveOffset;
      const cy = (sy + ey) / 2 + ux * curveOffset;
      const dPath = curveOffset === 0 ? `M ${sx.toFixed(1)} ${sy.toFixed(1)} L ${ex.toFixed(1)} ${ey.toFixed(1)}` : `M ${sx.toFixed(1)} ${sy.toFixed(1)} Q ${cx.toFixed(1)} ${cy.toFixed(1)} ${ex.toFixed(1)} ${ey.toFixed(1)}`;
      const isSelected = state.graphSelectedEdgeId === e.id;
      const isHighlighted = !activeObserved && state.graphHighlightedPathEdgeIds.has(e.id);
      const obsEdge = observedEdgeMap.get(e.id) || null;
      const isObsDimmed = Boolean(activeObserved && !obsEdge);
      const isHistorical = Boolean(e._isHistoricalEdge) || Boolean(e.effective_status && e.effective_status !== "active");
      const obsCls = obsEdge
        ? (obsEdge.selected
          ? (obsEdge.hop_depth >= 2 ? " edge-observed-2hop" : " edge-observed-1hop")
          : " edge-observed-rejected")
        : (isObsDimmed ? " edge-dimmed" : "");
      const g = svgEl("g", {
        class: "graph-edge-group " + (e.polarity === "negated" ? "edge-negated" : "edge-positive") + (isHistorical ? " edge-historical" : "") + (isSelected ? " edge-selected" : "") + (isHighlighted ? " edge-highlighted" : "") + obsCls,
        tabindex: "0", role: "button",
        "aria-label": `${e.subject_name} ${e.predicate} ${e.object_name} (${e.polarity}${obsEdge ? ", observed " + obsEdge.hop_depth + "-hop" + (obsEdge.selected ? " selected" : " rejected") : ""}${isHistorical ? ", " + e.effective_status : ""})`,
      });
      const markerRef = obsEdge
        ? (obsEdge.selected ? "url(#arrow-obs)" : "url(#arrow-obs-rej)")
        : ((isSelected || isHighlighted) ? "url(#arrow-sel)" : (e.polarity === "negated" ? "url(#arrow-neg)" : "url(#arrow-pos)"));
      g.appendChild(svgEl("path", { d: dPath, class: "graph-edge-hit" }));
      g.appendChild(svgEl("path", { d: dPath, class: "graph-edge-line", "marker-end": markerRef }));
      const midX = (sx + 2 * cx + ex) / 4;
      const midY = (sy + 2 * cy + ey) / 4;
      let nx = -uy;
      let ny = ux;
      if (gCnt > 1 && (nx * (midX - gCx) + ny * (midY - gCy)) < 0) {
        nx = -nx;
        ny = -ny;
      }
      const off = obsEdge ? 22 : 10;
      let lx = midX + nx * off;
      let ly = midY + ny * off;
      for (const prev of placedLabels) {
        if (Math.abs(lx - prev.x) < 92 && Math.abs(ly - prev.y) < 16) {
          ly += (ly >= gCy ? 18 : -18);
        }
      }
      placedLabels.push({ x: lx, y: ly });
      const edgeText = (e.polarity === "negated" ? "NOT " + e.predicate : e.predicate)
        + (obsEdge ? (obsEdge.selected ? ` [${obsEdge.hop_depth}-hop]` : ` [${obsEdge.hop_depth}-hop · rej]`) : "");
      g.appendChild(svgEl("text", { x: lx.toFixed(1), y: ly.toFixed(1), class: "graph-edge-label" }, edgeText));
      const selectEdge = (ev) => {
        ev.stopPropagation();
        state.graphSelectedEdgeId = e.id;
        state.graphSelectedNode = null;
        renderGraph();
      };
      g.addEventListener("click", selectEdge);
      g.addEventListener("keydown", (ev) => {
        if (ev.key === "Enter" || ev.key === " ") {
          ev.preventDefault();
          selectEdge(ev);
        }
      });
      edgesHost.appendChild(g);
    }

    for (const node of model.nodes) {
      const p = layout.get(node.id);
      if (!p) {
        continue;
      }
      const isSelected = state.graphSelectedNode === node.id;
      const isPathNode = !activeObserved && state.graphHighlightedPathNodeIds.has(node.id);
      const isObsStart = Boolean(activeObserved && observedStartNodes.has(node.id));
      const isObsTarget = Boolean(activeObserved && !isObsStart && observedTargetNodes.has(node.id));
      const isObsNodeDimmed = Boolean(activeObserved && !isObsStart && !isObsTarget);
      const obsNodeCls = isObsStart ? " node-observed-start" : (isObsTarget ? " node-observed-target" : (isObsNodeDimmed ? " node-dimmed" : ""));
      const g = svgEl("g", {
        class: "graph-node " + (node.connected ? "node-connected" : "node-isolated") + (isSelected ? " node-selected" : "") + (isPathNode ? " node-path" : "") + obsNodeCls,
        transform: `translate(${p.x.toFixed(1)}, ${p.y.toFixed(1)})`,
        tabindex: "0", role: "button",
        "aria-label": `Οντότητα ${node.name}, ${node.currentFacts.length} τρέχοντα γεγονότα`,
      });
      g.appendChild(svgEl("circle", { r: node.connected ? 21 : 17, class: "graph-node-circle" }));
      g.appendChild(svgEl("text", { x: 0, y: 0, class: "graph-node-count" }, String(node.currentFacts.length)));
      const label = node.name.length > 22 ? node.name.slice(0, 21) + "…" : node.name;
      const labelEl = svgEl("text", { x: 0, y: node.connected ? 35 : 31, class: "graph-node-label" }, label);
      labelEl.appendChild(svgEl("title", null, node.name));
      g.appendChild(labelEl);
      const selectNode = (ev) => {
        ev.stopPropagation();
        state.graphSelectedNode = node.id;
        state.graphSelectedEdgeId = null;
        state.graphHighlightedPathEdgeIds.clear();
        state.graphHighlightedPathNodeIds.clear();
        renderGraph();
      };
      g.addEventListener("click", selectNode);
      g.addEventListener("keydown", (ev) => {
        if (ev.key === "Enter" || ev.key === " ") {
          ev.preventDefault();
          selectNode(ev);
        }
      });
      nodesHost.appendChild(g);
    }

    applyGraphTransform();
    renderGraphInspector(model);
  }

  // ===== PHASE 2: BRIDGE MONITOR =====

  function computeLifecycleStages(fu, fuEvents, fuAttempts, fuEvidence) {
    const evTypes = new Set(fuEvents.map((e) => e.event_type));
    const hasConfirmed = fuAttempts.some((a) => a.delivery_state === "confirmed");
    const hasUncertain = fuAttempts.some((a) => a.delivery_state === "uncertain_unconfirmed") || fu.status === "uncertain_sent";
    const hasFailed = fuAttempts.some((a) => a.delivery_state === "failed" || a.delivery_state === "refused");
    const hasAttempt = fuAttempts.length > 0 || evTypes.has("CLAIMED") || evTypes.has("SEND_UNCERTAIN");
    const hasReconcile = fuEvents.some((e) => e.category === "reconciliation");
    const hasLateTimeout = fuEvidence.some((e) => e.evidence_kind === "late_timeout_report" || e.evidence_kind === "late_error_report");
    const hasLateConfirmed = fuEvidence.some((e) => e.evidence_kind === "late_confirmed_receipt");

    const memStatus = !fu.source_authorized
      ? { cls: "stage-error", detail: "Μη διαθέσιμη / αποκρ." }
      : (fu.source_state === "bound_current"
        ? { cls: "stage-done", detail: `rev ${fu.bound_revision} (active)` }
        : { cls: "stage-warn", detail: fu.source_state });

    const candStatus = fu.candidate
      ? { cls: "stage-done", detail: `${fu.candidate.decision} (${fu.candidate.reason || "—"})` }
      : { cls: "stage-missing", detail: "Δεν καταγράφηκε" };

    const enrollStatus = (evTypes.has("REVIEW_ENROLLED") || (fu.condition && fu.condition.bridge_m4_review))
      ? { cls: "stage-done", detail: "review_enrolled" }
      : (evTypes.has("CREATED")
        ? { cls: "stage-current", detail: "Χειροκίνητη / μη εγγεγρ." }
        : { cls: "stage-missing", detail: "Δεν καταγράφηκε" });

    const reviewStatus = (fu.is_open && fu.next_eval_at)
      ? { cls: fu.is_due ? "stage-warn" : "stage-current", detail: fu.is_due ? "Εκπρόθεσμο / Due" : "Προγραμματισμένο" }
      : (evTypes.has("OWNER_SCHEDULE_CHANGED") || evTypes.has("LEASE_EXPIRED_RECLAIMED")
        ? { cls: "stage-done", detail: "Καταγράφηκε αλλαγή" }
        : { cls: "stage-missing", detail: "Χωρίς ενεργό recheck" });

    const decisionStatus = hasAttempt
      ? { cls: "stage-done", detail: `Αποφασίστηκε αποστολή (${fuAttempts.length})` }
      : (evTypes.has("SEND_ABORTED_PRE_DISPATCH")
        ? { cls: "stage-warn", detail: "Ακυρώθηκε πριν αποστολή" }
        : { cls: "stage-missing", detail: "Δεν καταγράφηκε" });

    let attemptStatus = { cls: "stage-missing", detail: "Καμία απόπειρα" };
    if (hasAttempt) {
      if (hasUncertain) {
        attemptStatus = { cls: "stage-warn", detail: `uncertain (${fuAttempts.length})` };
      } else if (hasConfirmed) {
        attemptStatus = { cls: "stage-done", detail: `${fuAttempts.length} απόπειρα/ες` };
      } else if (hasFailed) {
        attemptStatus = { cls: "stage-error", detail: "failed / refused" };
      } else {
        attemptStatus = { cls: "stage-current", detail: "claimed (χωρίς receipt)" };
      }
    }

    let receiptStatus = { cls: "stage-missing", detail: "Χωρίς επιβεβαίωση" };
    if (hasConfirmed || hasLateConfirmed) {
      receiptStatus = { cls: "stage-done", detail: hasLateConfirmed ? "late confirmed" : "message_id OK" };
    } else if (hasUncertain || hasLateTimeout) {
      receiptStatus = { cls: "stage-warn", detail: "Μη επιβεβαιωμένη" };
    } else if (hasFailed) {
      receiptStatus = { cls: "stage-error", detail: "Χωρίς receipt (σφάλμα)" };
    }

    const reconcileStatus = hasReconcile
      ? { cls: (fu.status === "needs_rebind_review" || fu.has_restore_hold) ? "stage-warn" : "stage-done", detail: fu.has_restore_hold ? "restore hold" : "Καταγράφηκε" }
      : { cls: "stage-missing", detail: "Δεν καταγράφηκε" };

    let outcomeStatus = { cls: "stage-current", detail: fu.status };
    if (fu.status === "completed") {
      outcomeStatus = { cls: "stage-done", detail: fu.close_reason || "completed" };
    } else if (fu.status === "cancelled" || fu.status === "expired") {
      outcomeStatus = { cls: "stage-warn", detail: fu.close_reason || fu.status };
    } else if (evTypes.has("OWNER_SCHEDULE_CHANGED") || evTypes.has("REBOUND_RESCHEDULED")) {
      outcomeStatus = { cls: "stage-current", detail: "Επαναπρογραμματίστηκε" };
    } else {
      outcomeStatus = { cls: "stage-missing", detail: `Ανοιχτό (${fu.status})` };
    }

    const map = {
      memory: memStatus,
      candidate: candStatus,
      enrollment: enrollStatus,
      review: reviewStatus,
      decision: decisionStatus,
      attempt: attemptStatus,
      receipt: receiptStatus,
      reconciliation: reconcileStatus,
      outcome: outcomeStatus,
    };
    return LIFECYCLE_STAGES.map((spec, idx) => ({
      ...spec,
      step: idx + 1,
      cls: map[spec.key].cls,
      detail: map[spec.key].detail,
    }));
  }

  function filteredBridgeFollowups(br) {
    const f = state.bridgeFilters;
    const q = foldGreek(f.search).trim();
    const bucketFilters = new Set([
      "actionable_scheduled", "awaiting_outcome_exhausted", "uncertain_review",
      "held_or_blocked", "expired_or_archived",
    ]);
    const list = (br.followups || []).filter((fu) => {
      const bucket = operationalBucketOf(fu);
      if (bucketFilters.has(f.status)) {
        if (bucket !== f.status) {
          return false;
        }
      } else if (f.status === "completed_or_cancelled") {
        if (bucket !== "completed" && bucket !== "cancelled") {
          return false;
        }
      } else if (f.status === "open") {
        if (!fu.is_open) return false;
      } else if (f.status === "held") {
        if (!["blocked", "needs_recheck", "needs_rebind_review", "uncertain_sent"].includes(fu.status) && !fu.has_restore_hold) {
          return false;
        }
      } else if (f.status === "terminal") {
        if (fu.is_open) return false;
      } else if (f.status !== "all" && fu.status !== f.status) {
        return false;
      }
      if (f.trigger !== "all" && fu.trigger_kind !== f.trigger) {
        return false;
      }
      if (f.category === "outcome_checkin" && !fu.is_outcome_checkin) {
        return false;
      }
      if (f.category === "standard" && fu.is_outcome_checkin) {
        return false;
      }
      const chVal = (fu.applicable_channel || "").trim() || "channel-neutral";
      if (f.channel !== "all" && chVal !== f.channel) {
        return false;
      }
      if (f.delivery !== "all" && fu.latest_delivery_state !== f.delivery) {
        return false;
      }
      if (f.source === "expired" && !["expired", "archived"].includes(fu.source_state)) {
        return false;
      } else if (f.source !== "all" && f.source !== "expired" && fu.source_state !== f.source) {
        return false;
      }
      if (q) {
        const hay = foldGreek([
          fu.id, fu.title_redacted ? "redacted unauthorized" : (fu.title || ""),
          fu.bound_entity, fu.bound_attribute, fu.bound_slot_key,
          fu.close_reason, fu.trigger_kind, fu.status,
        ].join(" "));
        if (!hay.includes(q)) {
          return false;
        }
      }
      return true;
    });
    return list;
  }

  function renderBridgeDetail(br, fu) {
    const pane = dom["bridge-detail"];
    clearNode(pane);
    if (!fu) {
      pane.appendChild(el("div", "empty-state", "Επιλέξτε μια υπόθεση Bridge για επιθεώρηση κύκλου ζωής, αποστολών και πηγής."));
      return;
    }

    const fuEvents = (br.events || []).filter((e) => e.followup_id === fu.id);
    const fuAttempts = (br.attempts || []).filter((a) => a.followup_id === fu.id);
    const fuEvidence = (br.receipt_evidence || []).filter((e) => e.followup_id === fu.id);

    // Header badges
    const titleRow = el("div", "detail-title-row");
    titleRow.appendChild(operationalBucketBadge(fu));
    titleRow.appendChild(el("span", bridgeStatusBadgeClass(fu.status), fu.status));
    titleRow.appendChild(deliveryBadge(fu.latest_delivery_state));
    titleRow.appendChild(sourceBadge(fu.source_state));
    titleRow.appendChild(el("span", "pill", fu.trigger_kind));
    if (fu.is_outcome_checkin) {
      titleRow.appendChild(el("span", "badge badge-info", "outcome_checkin"));
    }
    if (fu.budget_exhausted && fu.is_open) {
      titleRow.appendChild(el("span", "badge badge-warn", "budget 100%"));
    }
    if (fu.policy_expired && fu.is_open) {
      titleRow.appendChild(el("span", "badge badge-warn", "event_policy_expired"));
    }
    if (fu.deadline_expired && fu.is_open) {
      titleRow.appendChild(el("span", "badge badge-warn", "deadline_expired"));
    }
    if (fu.validity_expired && fu.is_open) {
      titleRow.appendChild(el("span", "badge badge-warn", "validity_expired"));
    }
    if (fu.future_valid && fu.is_open) {
      titleRow.appendChild(el("span", "badge badge-info", "future_valid"));
    }
    if (fu.pending_expiry_reconcile) {
      titleRow.appendChild(el("span", "badge badge-warn", "pending_expiry"));
    }
    if (fu.has_restore_hold) {
      titleRow.appendChild(el("span", "badge badge-warn", "restore_divergence"));
    }
    if (fu.has_active_lease) {
      titleRow.appendChild(el("span", "badge badge-info", "active lease"));
    }
    pane.appendChild(titleRow);

    if (fu.title_redacted) {
      const notice = el("div", "redacted-notice", "Η πηγή μνήμης είναι ελλείπουσα, ξεχασμένη ή εκτός εξουσιοδότησης (fail-closed). Ο τίτλος, η οντότητα και η σύνοψη αποκρύπτονται.");
      pane.appendChild(notice);
    } else {
      pane.appendChild(el("div", "detail-content-box", fu.title || fu.id));
    }

    // Interactive 9-stage lifecycle pipeline
    const stages = computeLifecycleStages(fu, fuEvents, fuAttempts, fuEvidence);
    const lcWrap = el("div", "lifecycle-wrap");
    const lcHead = el("div", "lifecycle-head");
    lcHead.appendChild(el("h3", null, "Κύκλος Ζωής (πραγματικά καταγεγραμμένες καταστάσεις)"));
    if (state.selectedBridgeStage) {
      const clr = el("button", "btn btn-small", "Καθαρισμός φίλτρου σταδίου");
      clr.type = "button";
      clr.addEventListener("click", () => {
        state.selectedBridgeStage = null;
        renderBridgeDetail(br, fu);
      });
      lcHead.appendChild(clr);
    }
    lcWrap.appendChild(lcHead);

    const track = el("div", "lifecycle-track");
    for (const st of stages) {
      const isSel = state.selectedBridgeStage === st.key;
      const btn = el("button", `stage-node ${st.cls}` + (isSel ? " stage-selected" : ""));
      btn.type = "button";
      btn.setAttribute("aria-pressed", isSel ? "true" : "false");
      btn.appendChild(el("span", "stage-step-num", `${st.step}/9`));
      btn.appendChild(el("span", "stage-title", st.label));
      btn.appendChild(el("span", "stage-detail", st.detail));
      btn.addEventListener("click", () => {
        state.selectedBridgeStage = isSel ? null : st.key;
        renderBridgeDetail(br, fu);
      });
      track.appendChild(btn);
    }
    lcWrap.appendChild(track);
    pane.appendChild(lcWrap);

    // Metadata KV grid
    const kv = el("div", "kv-grid");
    const pairs = [
      ["Follow-up ID", fu.id, true],
      ["Κανάλι Scope", fu.applicable_channel || "channel-neutral", false],
      ["Delivery Channel", fu.delivery_channel || "—", false],
      ["Origin Channel", fu.origin_channel || "—", false],
      ["Visibility", fu.visibility, false],
      ["Επόμενη αξιολόγηση", formatDate(fu.next_eval_at) + (fu.is_due ? " (due)" : ""), false],
      ["Deadline", fu.deadline ? formatDate(fu.deadline) : "Χωρίς deadline", false],
      ["Event Policy Expiry", (fu.condition && fu.condition.event_policy_expiry) ? formatDateSec(fu.condition.event_policy_expiry) + (fu.policy_expired ? " (παρήλθε)" : "") : "—", false],
      ["Send Budget", `${fu.sends_count} / ${fu.max_sends}` + (fu.budget_exhausted ? " (εξαντλήθηκε)" : ""), false],
      ["Backoff Step", String(fu.backoff_step), false],
      ["Τελευταία επιβεβ. αποστολή", formatDateSec(fu.last_sent_at), false],
      ["Τελευταίο message_id", fu.last_sent_msg_id || "—", true],
      ["State Version / Lease Gen", `v${fu.state_version} / gen ${fu.lease_generation}`, true],
      ["Κατηγορία", fu.category || "—", true],
      ["Λόγος προγραμματισμού", fu.scheduling_reason || "—", true],
      ["Λόγος αναμονής / Hold", fu.hold_reason || "—", true],
      ["Λόγος λήξης", fu.expiry_reason || "—", true],
      ["Λόγος κλεισίματος", fu.close_reason || "—", false],
      ["Δημιουργήθηκε", formatDate(fu.created_at), false],
      ["Ενημερώθηκε", formatDate(fu.updated_at), false],
    ];
    for (const [k, v, mono] of pairs) {
      const item = el("div", "kv-item");
      item.appendChild(el("div", "kv-label", k));
      item.appendChild(el("div", mono ? "kv-val mono" : "kv-val", v));
      kv.appendChild(item);
    }
    pane.appendChild(kv);

    // Source Memory & Lineage section
    const srcBox = el("div", "sub-list");
    srcBox.appendChild(el("h3", null, "Πηγή Μνήμης & Γενεαλογία (Lineage)"));
    if (fu.source_authorized && fu.bound_fact_id) {
      const fact = currentFactMap().get(fu.bound_fact_id);
      const revNote = fu.source_fact_current_revision !== null && fu.source_fact_current_revision !== fu.bound_revision
        ? ` (bound rev ${fu.bound_revision} → current rev ${fu.source_fact_current_revision})`
        : ` (rev ${fu.bound_revision})`;
      const btn = el("button", "link-btn", `Άνοιγμα πηγής στις Μνήμες${revNote}` + (fact ? ` • ${fact.content.slice(0, 72)}` : ""));
      btn.type = "button";
      btn.addEventListener("click", () => jumpToFact(fu.bound_fact_id));
      srcBox.appendChild(btn);

      if (fu.source_superseded_by) {
        const sbtn = el("button", "link-btn", `Αντικαταστάθηκε από (superseded_by): ${fu.source_superseded_by}`);
        sbtn.type = "button";
        sbtn.addEventListener("click", () => jumpToFact(fu.source_superseded_by));
        srcBox.appendChild(sbtn);
      }
    } else {
      srcBox.appendChild(el("div", "muted-note", "Η δεσμευμένη πηγή μνήμης δεν είναι προσβάσιμη ή δεν υπάρχει."));
    }

    if (fu.dependency_followup_id) {
      const dbtn = el("button", "link-btn", `Εξάρτηση από follow-up: ${fu.dependency_followup_id}`);
      dbtn.type = "button";
      dbtn.addEventListener("click", () => jumpToBridgeCase(fu.dependency_followup_id));
      srcBox.appendChild(dbtn);
    }

    for (const lk of fu.fact_links || []) {
      if (lk.accessible && lk.fact_id) {
        const btn = el("button", "link-btn", `[${lk.role}] rev ${lk.linked_revision}→${lk.current_revision ?? "?"} (${lk.fact_effective_status || "—"}) • ${lk.fact_id}`);
        btn.type = "button";
        btn.addEventListener("click", () => jumpToFact(lk.fact_id));
        srcBox.appendChild(btn);
      } else {
        srcBox.appendChild(el("div", "muted-note", `[${lk.role}] αναφορά μη διαθέσιμη ή μη εξουσιοδοτημένη (rev ${lk.linked_revision ?? "?"})`));
      }
    }
    pane.appendChild(srcBox);

    // Delivery Attempts & Receipt Evidence
    const dlvBox = el("div", "sub-list");
    dlvBox.appendChild(el("h3", null, `Απόπειρες Αποστολής (${fuAttempts.length}) & Αποδείξεις (${fuEvidence.length})`));
    if (!fuAttempts.length && !fuEvidence.length) {
      dlvBox.appendChild(el("div", "muted-note", "Δεν έχουν καταγραφεί απόπειρες αποστολής για αυτή την υπόθεση."));
    } else {
      for (const a of fuAttempts) {
        const row = el("div", "case-event-row" + (a.delivery_state === "failed" || a.delivery_state === "refused" ? " sev-error" : (a.delivery_state === "uncertain_unconfirmed" || a.delivery_state === "attempted_unconfirmed" ? " sev-warning" : "")));
        const head = el("div", "case-event-head");
        head.appendChild(deliveryBadge(a.delivery_state));
        head.appendChild(el("span", "pill mono", a.status));
        head.appendChild(el("span", "muted-note", formatDateSec(a.created_at)));
        if (a.message_id) {
          head.appendChild(el("span", "pill mono", "msg: " + a.message_id));
        }
        if (a.error_code) {
          head.appendChild(el("span", "badge badge-error", a.error_code));
        }
        row.appendChild(head);
        dlvBox.appendChild(row);
      }
      for (const ev of fuEvidence) {
        const row = el("div", "case-event-row " + (ev.evidence_kind === "late_confirmed_receipt" ? "" : "sev-warning"));
        const head = el("div", "case-event-head");
        head.appendChild(el("span", "badge " + (ev.evidence_kind === "late_confirmed_receipt" ? "badge-active" : "badge-warn"), ev.evidence_kind));
        head.appendChild(el("span", "muted-note", formatDateSec(ev.recorded_at)));
        if (ev.error_code) {
          head.appendChild(el("span", "pill mono", ev.error_code));
        }
        row.appendChild(head);
        if (ev.raw_outcome) {
          row.appendChild(el("div", "muted-note", ev.raw_outcome));
        }
        dlvBox.appendChild(row);
      }
    }
    pane.appendChild(dlvBox);

    // Stage-filtered Authorized Event History
    const stageEvents = state.selectedBridgeStage
      ? new Set(STAGE_EVENT_MAP[state.selectedBridgeStage] || [])
      : null;
    const shownEvents = stageEvents
      ? fuEvents.filter((e) => stageEvents.has(e.event_type))
      : fuEvents;

    const evBox = el("div", "sub-list");
    const evHeader = el("div", "lifecycle-head");
    evHeader.appendChild(el("h3", null, `Ιστορικό Συμβάντων (${shownEvents.length}/${fuEvents.length})`));
    const openTlBtn = el("button", "btn btn-small", "Στο Χρονολόγιο Bridge");
    openTlBtn.type = "button";
    openTlBtn.addEventListener("click", () => jumpToBridgeTimelineForCase(fu.id));
    evHeader.appendChild(openTlBtn);
    evBox.appendChild(evHeader);

    if (!shownEvents.length) {
      evBox.appendChild(el("div", "muted-note", stageEvents ? "Δεν καταγράφηκαν συμβάντα για το επιλεγμένο στάδιο." : "Δεν υπάρχουν καταγεγραμμένα συμβάντα."));
    } else {
      const list = el("div", "case-event-list");
      for (const ev of shownEvents.slice(0, 40)) {
        const row = el("div", `case-event-row sev-${ev.severity}`);
        const head = el("div", "case-event-head");
        head.appendChild(el("span", "muted-note", formatDateSec(ev.ts)));
        head.appendChild(el("span", "pill mono", ev.event_type));
        if (ev.old_status || ev.new_status) {
          head.appendChild(el("span", "muted-note", `${ev.old_status || "—"} → ${ev.new_status || "—"}`));
        }
        head.appendChild(el("span", "muted-note", ev.actor));
        row.appendChild(head);
        const detailChips = formatDetailChips(ev.detail, ev.detail_redacted);
        if (detailChips) {
          row.appendChild(detailChips);
        }
        list.appendChild(row);
      }
      evBox.appendChild(list);
    }
    pane.appendChild(evBox);
  }

  function formatDetailChips(detail, redacted) {
    const entries = Object.entries(detail || {}).filter(([, v]) => v !== null && v !== undefined && v !== "");
    if (!entries.length && !redacted) {
      return null;
    }
    const wrap = el("div", "bt-chips");
    for (const [k, v] of entries.slice(0, 6)) {
      wrap.appendChild(el("span", "pill mono", `${k}=${String(v)}`));
    }
    if (redacted) {
      wrap.appendChild(el("span", "badge badge-warn", "redacted"));
    }
    return wrap;
  }

  function renderBridgeMonitor() {
    const br = currentBridge();
    const unavailBanner = dom["bridge-unavailable-banner"];
    const warningsHost = dom["bridge-warnings-host"];
    const shell = dom["bridge-content-shell"];
    clearNode(warningsHost);

    if (!br || br.status !== "ok") {
      unavailBanner.hidden = false;
      dom["bridge-unavailable-reason"].textContent = bridgeReasonLabel(br ? br.reason : "bridge_db_missing");
      dom["bridge-try-demo"].hidden = state.demoMode;
      shell.hidden = true;
      return;
    }
    unavailBanner.hidden = true;
    shell.hidden = false;

    const op = br.operational_mode || {};
    const warnings = (op.available && Array.isArray(op.warnings)) ? op.warnings : [];
    for (const w of warnings) {
      const b = el("div", "banner banner-warn");
      const text = w === "shared_owner_channels_requires_include_unscoped"
        ? "Το Astakos Memory έχει ενεργό shared_owner_channels, αλλά το Bridge έχει automatic_include_unscoped=false."
        : w;
      b.appendChild(el("strong", null, "Προειδοποίηση συμβατότητας:"));
      b.appendChild(el("span", null, text));
      warningsHost.appendChild(b);
    }
    if (br.reservation && br.reservation.status === "quarantined") {
      const b = el("div", "banner banner-warn");
      b.appendChild(el("strong", null, "Κράτηση αποστολής σε καραντίνα (quarantined):"));
      b.appendChild(el("span", null, `Υπάρχει αβέβαιη προηγούμενη αποστολή (${br.reservation.delivery_channel}, ενημέρωση ${formatDateSec(br.reservation.updated_at)}).`));
      warningsHost.appendChild(b);
    }

    // Status & Cron strip
    const strip = dom["bridge-status-strip"];
    clearNode(strip);
    const cron = br.cron || {};
    const metaPairs = [
      ["Λειτουργία", modeDisplayLabel(br)],
      ["Κανάλι", op.available ? op.channel : "—"],
      ["Αυτόματη ροή", op.available ? `${op.automatic_status} (level ${op.automatic_level}/${op.automatic_ceiling})` : "μη διαθέσιμο"],
      ["Cron Schedule", cron.available ? `${cron.schedule_display} (${cron.state || "—"})` : "μη διαθέσιμο"],
      ["Τελευταίο Cron", cron.available ? `${formatDateSec(cron.last_run_at)} • ${cron.last_status || "—"}` : "μη διαθέσιμο"],
      ["Επόμενο Cron", cron.available ? formatDateSec(cron.next_run_at) : "—"],
      ["Snapshot Bridge", formatDateSec(br.as_of) + ` (${br.duration_ms} ms)`],
    ];
    for (const [k, v] of metaPairs) {
      const p = el("div", "meta-pair");
      p.appendChild(el("strong", null, k + ":"));
      p.appendChild(el("span", null, v));
      strip.appendChild(p);
    }

    // KPI grid
    const kpiHost = dom["bridge-kpis"];
    clearNode(kpiHost);
    const st = br.statuses || {};
    const ob = br.operational_buckets || {};
    const dc = br.delivery_counters || {};
    const cand = br.candidate_diagnostics || {};
    const allFus = br.followups || [];
    const actionableCount = ob.actionable_scheduled ?? allFus.filter((f) => operationalBucketOf(f) === "actionable_scheduled").length;
    const awaitingCount = ob.awaiting_outcome_exhausted ?? allFus.filter((f) => operationalBucketOf(f) === "awaiting_outcome_exhausted").length;
    const uncertainCount = ob.uncertain_review ?? (st.uncertain_sent || 0);
    const expiredCount = ob.expired_or_archived ?? (st.expired || 0);
    const completedCount = ob.completed ?? (st.completed || 0);
    const cancelledCount = ob.cancelled ?? (st.cancelled || 0);
    const heldCount = ob.held_or_blocked ?? ((st.blocked || 0) + (st.needs_recheck || 0) + (st.needs_rebind_review || 0));
    const kpis = [
      ["Ενεργά προγρ.", actionableCount, "Διαθέσιμο budget & εντός ορίου", "kpi-active"],
      ["Αναμονή έκβασης", awaitingCount, "sends_count = max_sends (active)", awaitingCount > 0 ? "kpi-expired" : "kpi-archived"],
      ["Σε αναμονή / Hold", heldCount, "blocked / recheck / rebind / policy", heldCount > 0 ? "kpi-expired" : "kpi-archived"],
      ["Αβέβαιη αποστολή", uncertainCount, "Απαιτεί έλεγχο (uncertain_sent)", uncertainCount > 0 ? "kpi-expired" : "kpi-archived"],
      ["Ληγμένα / Αρχειοθ.", expiredCount, "expired (policy / αδράνεια / valid_until)", "kpi-archived"],
      ["Ολοκλ. / Ακυρωμένα", `${completedCount} / ${cancelledCount}`, "completed / cancelled", "kpi-active"],
      ["Επιβεβ. Αποστολές", dc.confirmed ?? 0, "sent με έγκυρο message_id", "kpi-active"],
      ["Υποψήφιοι (Detected)", cand.available ? cand.detected : "—", cand.available ? `Εγγεγραμμένοι: ${(cand.decisions && cand.decisions.enrolled) || 0}` : "Τηλεμετρία μη διαθέσιμη", "kpi-accent"],
    ];
    for (const [label, val, sub, cls] of kpis) {
      const card = el("div", "kpi-card " + cls);
      card.appendChild(el("span", "kpi-label", label));
      card.appendChild(el("span", "kpi-value", String(val)));
      card.appendChild(el("span", "kpi-sub", sub));
      kpiHost.appendChild(card);
    }

    // Upcoming actions strip
    const upHost = dom["bridge-upcoming-list"];
    clearNode(upHost);
    const upcoming = br.upcoming_actions || [];
    if (!upcoming.length) {
      upHost.appendChild(el("div", "muted-note", "Δεν υπάρχουν επερχόμενες προγραμματισμένες ενέργειες."));
    } else {
      for (const act of upcoming.slice(0, 8)) {
        const btn = el("button", "upcoming-item" + (act.is_due ? " is-due" : ""));
        btn.type = "button";
        const top = el("div", "upcoming-item-top");
        top.appendChild(el("span", act.is_due ? "badge badge-warn" : "badge badge-info", act.is_due ? "DUE" : "UPCOMING"));
        top.appendChild(el("span", "muted-note", formatDate(act.next_eval_at)));
        btn.appendChild(top);
        btn.appendChild(el("div", "upcoming-item-title", act.title_redacted ? "[Πηγή μη εξουσιοδοτημένη]" : (act.title || act.followup_id)));
        const meta = el("div", "upcoming-item-meta");
        meta.appendChild(el("span", null, act.is_outcome_checkin ? "outcome_checkin" : act.trigger_kind));
        meta.appendChild(el("span", null, `budget ${act.sends_count}/${act.max_sends}`));
        meta.appendChild(el("span", null, act.delivery_channel));
        btn.appendChild(meta);
        btn.addEventListener("click", () => {
          state.selectedBridgeId = act.followup_id;
          state.selectedBridgeStage = null;
          renderBridgeMonitor();
        });
        upHost.appendChild(btn);
      }
    }

    // Trigger & channel filter options
    const triggers = Array.from(new Set((br.followups || []).map((x) => x.trigger_kind).filter(Boolean))).sort();
    state.bridgeFilters.trigger = populateSelectOptions(dom["bridge-trigger-filter"], triggers, "Όλα τα triggers", state.bridgeFilters.trigger);
    const fuChannels = Array.from(new Set((br.followups || []).map((x) => (x.applicable_channel || "").trim() || "channel-neutral"))).sort();
    state.bridgeFilters.channel = populateSelectOptions(dom["bridge-channel-filter"], fuChannels, "Όλα τα κανάλια", state.bridgeFilters.channel);

    // Filtered list & detail
    const list = filteredBridgeFollowups(br);
    dom["bridge-count"].textContent = `${list.length} από ${(br.followups || []).length} εξουσιοδοτημένες υποθέσεις`;
    if (!state.selectedBridgeId || !list.some((x) => x.id === state.selectedBridgeId)) {
      state.selectedBridgeId = list.length ? list[0].id : null;
      state.selectedBridgeStage = null;
    }

    const listEl = dom["bridge-list"];
    clearNode(listEl);
    if (!list.length) {
      listEl.appendChild(el("div", "empty-state", "Καμία υπόθεση Bridge δεν ταιριάζει με τα φίλτρα."));
      renderBridgeDetail(br, null);
      return;
    }

    for (const fu of list) {
      const btn = el("button", "fact-row" + (fu.id === state.selectedBridgeId ? " selected" : "") + (!fu.is_open ? " historical" : ""));
      btn.type = "button";
      btn.setAttribute("role", "option");
      btn.setAttribute("aria-selected", fu.id === state.selectedBridgeId ? "true" : "false");

      const top = el("div", "fact-row-top");
      top.appendChild(operationalBucketBadge(fu));
      top.appendChild(el("span", bridgeStatusBadgeClass(fu.status), fu.status));
      top.appendChild(deliveryBadge(fu.latest_delivery_state));
      if (fu.applicable_channel) {
        top.appendChild(el("span", "badge badge-info", fu.applicable_channel));
      }
      if (fu.is_outcome_checkin) {
        top.appendChild(el("span", "pill mono", "outcome_checkin"));
      }
      if (!fu.source_authorized) {
        top.appendChild(el("span", "badge badge-error", "redacted"));
      } else if (fu.source_state !== "bound_current") {
        top.appendChild(sourceBadge(fu.source_state));
      }
      btn.appendChild(top);

      btn.appendChild(el("div", "fact-row-content", fu.title_redacted ? "[Πηγή μη διαθέσιμη / μη εξουσιοδοτημένη]" : (fu.title || fu.id)));

      const meta = el("div", "fact-row-meta");
      meta.appendChild(el("span", null, fu.trigger_kind));
      meta.appendChild(el("span", null, `sends ${fu.sends_count}/${fu.max_sends}`));
      if (fu.is_open && fu.next_eval_at) {
        meta.appendChild(el("span", null, (fu.is_due ? "due: " : "eval: ") + formatDate(fu.next_eval_at)));
      }
      meta.appendChild(el("span", null, formatDate(fu.updated_at)));
      btn.appendChild(meta);

      btn.addEventListener("click", () => {
        state.selectedBridgeId = fu.id;
        state.selectedBridgeStage = null;
        renderBridgeMonitor();
      });
      listEl.appendChild(btn);
    }

    renderBridgeDetail(br, list.find((x) => x.id === state.selectedBridgeId) || list[0]);
  }

  // ===== PHASE 2: BRIDGE TIMELINE =====

  function buildBridgeTimelineStream(br) {
    const items = [];
    const fuMap = new Map((br.followups || []).map((f) => [f.id, f]));

    for (const ev of br.events || []) {
      items.push({
        kind: "event",
        ts: ev.ts,
        type: ev.event_type,
        category: ev.category,
        severity: ev.severity,
        followup_id: ev.followup_id,
        actor: ev.actor,
        statusTransition: (ev.old_status || ev.new_status) ? `${ev.old_status || "—"} → ${ev.new_status || "—"}` : "",
        detail: ev.detail,
        redacted: ev.detail_redacted,
        fu: fuMap.get(ev.followup_id) || null,
      });
    }
    for (const att of br.attempts || []) {
      const sev = (att.delivery_state === "failed" || att.delivery_state === "refused") ? "error"
        : (att.delivery_state === "uncertain_unconfirmed" || att.delivery_state === "attempted_unconfirmed" ? "warning" : "info");
      items.push({
        kind: "attempt",
        ts: att.finished_at || att.created_at,
        type: `DELIVERY_${att.delivery_state.toUpperCase()}`,
        category: "delivery",
        severity: sev,
        followup_id: att.followup_id,
        actor: att.target_channel || "delivery",
        statusTransition: att.status,
        detail: {
          attempt_id: att.attempt_id,
          message_id: att.message_id,
          error_code: att.error_code,
        },
        redacted: false,
        fu: fuMap.get(att.followup_id) || null,
      });
    }
    for (const rc of br.receipt_evidence || []) {
      const sev = rc.evidence_kind === "late_confirmed_receipt" ? "info" : "warning";
      items.push({
        kind: "receipt",
        ts: rc.recorded_at || rc.observed_at,
        type: rc.evidence_kind.toUpperCase(),
        category: "delivery",
        severity: sev,
        followup_id: rc.followup_id,
        actor: rc.target_channel || "receipt",
        statusTransition: "",
        detail: {
          attempt_id: rc.attempt_id,
          message_id: rc.message_id,
          error_code: rc.error_code,
        },
        redacted: false,
        fu: fuMap.get(rc.followup_id) || null,
      });
    }
    return items;
  }

  function renderBridgeTimeline() {
    const host = dom["bt-list"];
    clearNode(host);
    const br = currentBridge();
    if (!br || br.status !== "ok") {
      dom["bt-count"].textContent = "0 συμβάντα";
      host.appendChild(el("div", "empty-state", bridgeReasonLabel(br ? br.reason : "bridge_db_missing")));
      return;
    }

    const stream = buildBridgeTimelineStream(br);
    const types = Array.from(new Set(stream.map((x) => x.type))).sort();
    const caseIds = (br.followups || []).map((f) => f.id);
    const caseLabels = new Map((br.followups || []).map((f) => [
      f.id,
      f.title_redacted ? `[redacted] ${f.id.slice(0, 12)}` : `${(f.title || f.id).slice(0, 38)} (${f.id.slice(0, 8)})`,
    ]));

    state.btFilters.type = populateSelectOptions(dom["bt-type"], types, "Όλοι οι τύποι", state.btFilters.type);
    state.btFilters.caseId = populateSelectOptions(dom["bt-case"], caseIds, "Όλες οι υποθέσεις", state.btFilters.caseId, caseLabels);

    const f = state.btFilters;
    const q = foldGreek(f.search).trim();
    const filtered = stream.filter((item) => {
      if (f.category !== "all" && item.category !== f.category) {
        return false;
      }
      if (f.type !== "all" && item.type !== f.type) {
        return false;
      }
      if (f.caseId !== "all" && item.followup_id !== f.caseId) {
        return false;
      }
      if (f.severity !== "all" && item.severity !== f.severity) {
        return false;
      }
      if (q) {
        const hay = foldGreek([
          item.type, item.category, item.actor, item.followup_id, item.statusTransition,
          item.fu && !item.fu.title_redacted ? item.fu.title : "",
          JSON.stringify(item.detail || {}),
        ].join(" "));
        if (!hay.includes(q)) {
          return false;
        }
      }
      return true;
    });

    filtered.sort((a, b) => {
      const ta = Date.parse(a.ts || "") || 0;
      const tb = Date.parse(b.ts || "") || 0;
      return f.sort === "asc" ? ta - tb : tb - ta;
    });

    dom["bt-count"].textContent = `${filtered.length} από ${stream.length} εξουσιοδοτημένα συμβάντα`;
    if (!filtered.length) {
      host.appendChild(el("div", "empty-state", "Κανένα συμβάν Bridge δεν ταιριάζει με τα φίλτρα."));
      return;
    }

    for (const item of filtered.slice(0, 300)) {
      const row = el("div", `bt-row sev-${item.severity}`);
      row.appendChild(el("span", "muted-note", formatDateSec(item.ts)));

      const sevCls = item.severity === "error" ? "badge-error" : (item.severity === "warning" ? "badge-warn" : "badge-info");
      row.appendChild(el("span", "badge " + sevCls, item.severity + " • " + item.category));

      const typeCol = el("div", "bt-detail-block");
      typeCol.appendChild(el("span", "pill mono", item.type));
      if (item.statusTransition) {
        typeCol.appendChild(el("span", "muted-note", item.statusTransition));
      }
      row.appendChild(typeCol);

      const mid = el("div", "bt-detail-block");
      const fuTitle = item.fu ? (item.fu.title_redacted ? "[Πηγή μη εξουσιοδοτημένη]" : item.fu.title) : item.followup_id;
      mid.appendChild(el("div", null, fuTitle || item.followup_id));
      const chips = formatDetailChips(item.detail, item.redacted);
      if (chips) {
        mid.appendChild(chips);
      }
      row.appendChild(mid);

      const actions = el("div", "bt-actions");
      const caseBtn = el("button", "btn btn-small", "Υπόθεση");
      caseBtn.type = "button";
      caseBtn.addEventListener("click", () => jumpToBridgeCase(item.followup_id));
      actions.appendChild(caseBtn);
      if (item.fu && item.fu.source_authorized && item.fu.bound_fact_id) {
        const memBtn = el("button", "btn btn-small", "Μνήμη");
        memBtn.type = "button";
        memBtn.addEventListener("click", () => jumpToFact(item.fu.bound_fact_id));
        actions.appendChild(memBtn);
      }
      row.appendChild(actions);
      host.appendChild(row);
    }
  }

  // ===== PHASE 3: LIVE ACTIVITY & RECALL INSPECTOR =====

  function buildActivityRow(item, isNew) {
    const row = el("div", `act-row sev-${item.severity || "info"}` + (isNew ? " is-new" : ""));
    row.dataset.uid = item.uid;
    row.appendChild(el("span", "muted-note", formatDateSec(item.ts)));
    row.appendChild(el("span", isNew ? "badge badge-new" : "badge badge-hist", isNew ? "ΝΕΟ" : "Ιστορικό"));

    const chBadge = el("span", "pill", item.channel || "—");
    row.appendChild(chBadge);

    const typeCol = el("div", "bt-detail-block");
    typeCol.appendChild(el("span", "pill mono", item.event_type));
    typeCol.appendChild(el("span", "muted-note", item.source_group + " • " + item.actor));
    row.appendChild(typeCol);

    const mid = el("div", "bt-detail-block");
    mid.appendChild(el("div", null, item.summary || "—"));
    const chips = formatDetailChips(item.detail, false);
    if (chips) {
      mid.appendChild(chips);
    }
    row.appendChild(mid);

    const actions = el("div", "bt-actions");
    if (item.followup_id) {
      const fBtn = el("button", "btn btn-small", "Υπόθεση");
      fBtn.type = "button";
      fBtn.addEventListener("click", () => jumpToBridgeCase(item.followup_id));
      actions.appendChild(fBtn);
    }
    if (item.fact_id) {
      const mBtn = el("button", "btn btn-small", "Μνήμη");
      mBtn.type = "button";
      mBtn.addEventListener("click", () => jumpToFact(item.fact_id));
      actions.appendChild(mBtn);
    }
    row.appendChild(actions);
    return row;
  }

  function activityItemMatchesFilters(item, f, q) {
    if (f.source !== "all" && item.source_group !== f.source) return false;
    if (f.category !== "all" && item.category !== f.category) return false;
    if (f.channel !== "all" && (item.channel || "") !== f.channel) return false;
    if (f.severity !== "all" && (item.severity || "info") !== f.severity) return false;
    const isNew = !state.demoMode && state.newActivityUids.has(item.uid);
    if (f.recency === "new" && !isNew) return false;
    if (f.recency === "historical" && isNew) return false;
    if (q) {
      const hay = foldGreek([
        item.event_type, item.source_group, item.category, item.channel,
        item.actor, item.summary, item.fact_id || "", item.followup_id || "",
      ].join(" "));
      if (!hay.includes(q)) return false;
    }
    return true;
  }

  function renderActivityFeed() {
    const host = dom["act-list"];
    clearNode(host);
    const snap = state.snapshot;
    const items = (snap && snap.live_activity) || [];
    if (!snap) {
      dom["act-count"].textContent = "0 συμβάντα";
      return;
    }
    const channels = Array.from(new Set(items.map((x) => x.channel).filter(Boolean))).sort();
    state.actFilters.channel = populateSelectOptions(dom["act-channel"], channels, "Όλα τα κανάλια", state.actFilters.channel);

    const f = state.actFilters;
    const q = foldGreek(f.search).trim();
    const filtered = items.filter((it) => activityItemMatchesFilters(it, f, q));
    dom["act-count"].textContent = `${filtered.length} από ${items.length} παρατηρήσιμα συμβάντα`;
    if (!filtered.length) {
      host.appendChild(el("div", "empty-state", "Κανένα συμβάν δεν ταιριάζει με τα φίλτρα."));
      return;
    }
    for (const item of filtered) {
      const isNew = !state.demoMode && state.newActivityUids.has(item.uid);
      host.appendChild(buildActivityRow(item, isNew));
    }
  }

  function renderRecallInspector() {
    const kpiHost = dom["recall-kpis"];
    const availHost = dom["recall-availability-body"];
    const recentHost = dom["recall-recent-host"];
    const topHost = dom["recall-top-host"];
    for (const h of [kpiHost, availHost, recentHost, topHost]) {
      clearNode(h);
    }
    const rt = state.snapshot && state.snapshot.recall_telemetry;
    if (!rt) {
      availHost.appendChild(el("div", "empty-state", "Μη διαθέσιμη τηλεμετρία ανάκλησης."));
      return;
    }

    const kpis = [
      ["Μνήμες που ανακλήθηκαν", rt.facts_recalled_count, "facts με recall_count > 0", "kpi-accent"],
      ["Σύνολο hits ανάκλησης", rt.total_recall_hits, "SUM(recall_count)", "kpi-active"],
      ["Τελευταία ανάκληση", rt.last_recalled_at ? formatDate(rt.last_recalled_at) : "—", "Europe/Athens", "kpi-accent"],
      ["Agent 1-hop recall", rt.recalled_1_hop === null || rt.recalled_1_hop === undefined ? "Δεν καταγράφηκε" : rt.recalled_1_hop, "relationship:recalled_1_hop", rt.recalled_1_hop ? "kpi-active" : "kpi-archived"],
      ["Agent 2-hop recall", rt.recalled_2_hop === null || rt.recalled_2_hop === undefined ? "Δεν καταγράφηκε" : rt.recalled_2_hop, "relationship:recalled_2_hop", rt.recalled_2_hop ? "kpi-active" : "kpi-archived"],
    ];
    for (const [label, val, sub, cls] of kpis) {
      const card = el("div", "kpi-card " + cls);
      card.appendChild(el("span", "kpi-label", label));
      card.appendChild(el("span", "kpi-value", String(val)));
      card.appendChild(el("span", "kpi-sub", sub));
      kpiHost.appendChild(card);
    }

    const split = el("div", "recall-split");
    const avBox = el("div", "sub-list");
    avBox.appendChild(el("h3", null, "Διαθέσιμα πεδία (υπάρχουσα βάση v3)"));
    for (const f of rt.available_fields || []) {
      avBox.appendChild(el("span", "pill mono", f));
    }
    split.appendChild(avBox);

    const unBox = el("div", "sub-list");
    unBox.appendChild(el("h3", null, "Μη διαθέσιμα πεδία (δεν αποθηκεύονται ακόμα)"));
    for (const f of rt.unavailable_fields || []) {
      unBox.appendChild(el("span", "badge badge-warn mono", f));
    }
    unBox.appendChild(el("div", "muted-note", "Για πλήρη επιθεώρηση per-turn ανάκλησης απαιτείται ελάχιστο Phase 4 instrumentation (bounded read-only ring table recall_events στο astakos-memory, χωρίς prompts)."));
    split.appendChild(unBox);
    availHost.appendChild(split);

    function renderRecallList(host, rows) {
      if (!rows.length) {
        host.appendChild(el("div", "empty-state", "Δεν υπάρχουν καταγεγραμμένες ανακλήσεις."));
        return;
      }
      const list = el("div", "recall-list");
      for (const r of rows) {
        const btn = el("button", "recall-item");
        btn.type = "button";
        const top = el("div", "fact-row-top");
        top.appendChild(el("span", "badge badge-active", `×${r.recall_count}`));
        top.appendChild(el("span", "pill", r.applicable_channel || "channel-neutral"));
        if (r.entity) {
          top.appendChild(el("span", "pill", r.entity));
        }
        top.appendChild(el("span", "muted-note", formatDate(r.last_recalled_at)));
        btn.appendChild(top);
        btn.appendChild(el("div", null, r.content_preview || r.id));
        btn.addEventListener("click", () => jumpToFact(r.id));
        list.appendChild(btn);
      }
      host.appendChild(list);
    }

    renderRecallList(recentHost, rt.recent_recalled || []);
    renderRecallList(topHost, rt.top_recalled || []);
  }

  function renderActivitySection() {
    const isFeed = state.activitySubTab === "feed";
    dom["act-feed-view"].hidden = !isFeed;
    dom["act-recall-view"].hidden = isFeed;
    dom["act-sub-feed"].setAttribute("aria-pressed", isFeed ? "true" : "false");
    dom["act-sub-feed"].className = isFeed ? "btn btn-primary" : "btn btn-secondary";
    dom["act-sub-recall"].setAttribute("aria-pressed", isFeed ? "false" : "true");
    dom["act-sub-recall"].className = isFeed ? "btn btn-secondary" : "btn btn-primary";
    updateConnectionPill();
    if (isFeed) {
      renderActivityFeed();
    } else {
      renderRecallInspector();
    }
  }

  // ===== PHASE 1: MEMORY TIMELINE =====

  function renderTimeline() {
    const snap = state.snapshot;
    const host = dom["timeline-list"];
    clearNode(host);
    if (!snap) {
      dom["timeline-count"].textContent = "0 συμβάντα";
      return;
    }

    const actions = Array.from(new Set(snap.events.map((e) => e.action).filter(Boolean))).sort();
    const sources = Array.from(new Set(snap.events.map((e) => e.source).filter(Boolean))).sort();
    state.timelineFilters.action = populateSelectOptions(dom["timeline-action"], actions, "Όλες οι ενέργειες", state.timelineFilters.action);
    state.timelineFilters.source = populateSelectOptions(dom["timeline-source"], sources, "Όλες οι πηγές", state.timelineFilters.source);

    const f = state.timelineFilters;
    const q = foldGreek(f.search).trim();
    const byId = currentFactMap();

    const filtered = snap.events.filter((ev) => {
      if (f.action !== "all" && ev.action !== f.action) {
        return false;
      }
      if (f.source !== "all" && ev.source !== f.source) {
        return false;
      }
      const target = byId.get(ev.target_id);
      if (q) {
        const hay = foldGreek([
          ev.action, ev.source, ev.target_id,
          target ? target.entity : "", target ? target.content : "",
        ].join(" "));
        if (!hay.includes(q)) {
          return false;
        }
      }
      return true;
    });

    dom["timeline-count"].textContent = `${filtered.length} από ${snap.events.length} εξουσιοδοτημένα συμβάντα`;
    if (!filtered.length) {
      host.appendChild(el("div", "empty-state", "Κανένα συμβάν δεν ταιριάζει με τα φίλτρα."));
      return;
    }

    for (const ev of filtered) {
      const row = el("div", "timeline-row");
      row.appendChild(el("span", "muted-note", formatDateSec(ev.ts)));
      row.appendChild(el("span", "pill", ev.action));
      row.appendChild(el("span", "muted-note", "source: " + (ev.source || "—")));

      const target = byId.get(ev.target_id);
      const summary = target
        ? `${target.entity ? "[" + target.entity + "] " : ""}${target.content.slice(0, 120)}${target.content.length > 120 ? "…" : ""}`
        : ev.target_id;
      row.appendChild(el("span", null, summary));

      if (target) {
        const btn = el("button", "btn btn-small", "Προβολή μνήμης");
        btn.type = "button";
        btn.addEventListener("click", () => jumpToFact(target.id));
        row.appendChild(btn);
      } else {
        row.appendChild(el("span", "muted-note", "—"));
      }
      host.appendChild(row);
    }
  }

  // ===== DIAGNOSTICS (MEMORY + BRIDGE) =====

  function renderKvChips(host, entries) {
    const grid = el("div", "rel-chip-grid");
    for (const [k, v, mono] of entries) {
      const item = el("div", "kv-item");
      item.appendChild(el("div", mono ? "kv-label mono" : "kv-label", k));
      item.appendChild(el("div", "kv-val", v === null || v === undefined ? "μη διαθέσιμο" : String(v)));
      grid.appendChild(item);
    }
    host.appendChild(grid);
  }

  function renderDiagnostics() {
    const snap = state.snapshot;
    const curatorHost = dom["diag-curator-host"];
    const relHost = dom["diag-rel-host"];
    const relQualityHost = dom["diag-rel-quality-host"];
    const relStatusHost = dom["diag-rel-status-host"];
    const fbHost = dom["diag-feedback-host"];
    const brCandHost = dom["diag-bridge-candidates"];
    const brHoldHost = dom["diag-bridge-holds"];
    const brRecHost = dom["diag-bridge-reconcile"];
    const brDlvHost = dom["diag-bridge-delivery"];
    const brCheckinsHost = dom["diag-bridge-checkins"];
    const brHealthHost = dom["diag-bridge-health"];

    for (const h of [curatorHost, relHost, relQualityHost, relStatusHost, fbHost, brCandHost, brHoldHost, brRecHost, brDlvHost, brCheckinsHost, brHealthHost]) {
      clearNode(h);
    }
    if (!snap) {
      return;
    }

    // Memory Curator metrics
    const ordinary = snap.metrics || [];
    if (!ordinary.length) {
      curatorHost.appendChild(el("div", "empty-state", "Δεν έχει καταγραφεί τηλεμετρία curator για αυτό το προφίλ."));
    } else {
      const totalRuns = ordinary.reduce((acc, m) => acc + Number(m.count || 0), 0);
      const chartBox = el("div", "svg-chart-host");
      renderSvgBarChart(
        chartBox,
        ordinary.slice(0, 8).map((m) => ({
          label: m.outcome,
          count: Number(m.count || 0),
          barClass: m.outcome === "ok" ? "bar-active" : (m.outcome === "noop" ? "bar-archived" : "bar-expired"),
        })),
        totalRuns, "Χωρίς δεδομένα."
      );
      curatorHost.appendChild(chartBox);

      const table = el("table", "diag-table");
      const thead = el("thead");
      const htr = el("tr");
      for (const h of ["Outcome", "Πλήθος (count)", "Εγγραφές (ops_applied)", "Μ.Ο. (ms)"]) {
        htr.appendChild(el("th", null, h));
      }
      thead.appendChild(htr);
      table.appendChild(thead);
      const tbody = el("tbody");
      for (const m of ordinary) {
        const tr = el("tr");
        tr.appendChild(el("td", "mono", m.outcome));
        tr.appendChild(el("td", null, String(m.count)));
        tr.appendChild(el("td", null, String(m.ops)));
        tr.appendChild(el("td", null, m.avg_ms === null || m.avg_ms === undefined ? "—" : String(m.avg_ms)));
        tbody.appendChild(tr);
      }
      table.appendChild(tbody);
      curatorHost.appendChild(table);
    }

    // Memory relationship outcomes
    const relOut = snap.relationship_outcomes || {};
    const relKeys = Object.keys(relOut).sort();
    if (!relKeys.length) {
      relHost.appendChild(el("div", "empty-state", "Δεν έχει καταγραφεί τηλεμετρία σχέσεων (relationship:*) ακόμα."));
    } else {
      const wrap = el("div", "rel-sections");
      const pipelineKeys = ["proposed", "validated", "evidence_validated", "persisted", "unchanged"];
      const rejectedKeys = relKeys.filter((k) => k.startsWith("rejected_"));
      const lifecycleKeys = ["superseded", "forgotten", "archived", "recalled_1_hop", "recalled_2_hop"];
      const accounted = new Set([...pipelineKeys, ...rejectedKeys, ...lifecycleKeys]);
      const otherKeys = relKeys.filter((k) => !accounted.has(k));

      function renderGroup(title, keys) {
        const present = keys.filter((k) => Object.prototype.hasOwnProperty.call(relOut, k));
        if (!present.length) {
          return;
        }
        const section = el("div", "sub-list");
        section.appendChild(el("h3", null, title));
        renderKvChips(section, present.map((k) => [k, relOut[k], true]));
        wrap.appendChild(section);
      }
      renderGroup("Ροή Επικύρωσης & Αποθήκευσης", pipelineKeys);
      renderGroup("Απορρίψεις ανά Αιτία", rejectedKeys);
      renderGroup("Κύκλος Ζωής & Ανάκληση (1/2-hop)", lifecycleKeys);
      renderGroup("Λοιποί Μετρητές", otherKeys);
      relHost.appendChild(wrap);
    }

    // Relationship Quality Monitor & Daily Trends (compatible denominators only)
    const rq = snap.relationship_quality;
    if (!rq || (!Object.keys(rq.counts || {}).length && !Object.keys(rq.other_counts || {}).length)) {
      relQualityHost.appendChild(el("div", "empty-state", "Δεν υπάρχουν ακόμα μετρήσεις ποιότητας σχέσεων (relationship:*) στο curator_metrics."));
    } else {
      const rateGrid = el("div", "quality-rates-grid");
      const fmtPct = (r) => (r === null || r === undefined) ? "μη διαθέσιμο (proposed=0)" : `${(r * 100).toFixed(1)}%`;
      for (const [k, v, sub] of [
        ["Δείγμα (proposed)", rq.sample_size, rq.small_sample ? "Μικρό δείγμα (<20) — ενδεικτικό μόνο" : "Επαρκές δείγμα"],
        ["Απόρριψη Τεκμηρίωσης", fmtPct(rq.evidence_rejection_rate), "rejected_evidence / proposed"],
        ["Επικύρωση Τεκμηρίωσης", fmtPct(rq.evidence_validation_rate), "evidence_validated / proposed"],
      ]) {
        const card = el("div", "kpi-card " + (rq.small_sample && k.startsWith("Δείγμα") ? "kpi-expired" : "kpi-accent"));
        card.appendChild(el("span", "kpi-label", k));
        card.appendChild(el("span", "kpi-value", String(v)));
        card.appendChild(el("span", "kpi-sub", sub));
        rateGrid.appendChild(card);
      }
      relQualityHost.appendChild(rateGrid);
      relQualityHost.appendChild(el("div", "muted-note", rq.rate_note || ""));

      const trends = snap.relationship_daily_trends || [];
      const trendBox = el("div", "sub-list");
      trendBox.appendChild(el("h3", null, `Ιστορική Τάση ανά Ημέρα (Europe/Athens · ${trends.length} ημέρες)`));
      if (!trends.length) {
        trendBox.appendChild(el("div", "muted-note", "Δεν υπάρχουν χρονοσημασμένες εγγραφές τάσης."));
      } else {
        const cols = Array.from(new Set(trends.flatMap((d) => Object.keys(d.counts || {})))).sort();
        const tbl = el("table", "diag-table");
        const thead = el("thead");
        const htr = el("tr");
        htr.appendChild(el("th", null, "Ημέρα"));
        for (const c of cols) {
          htr.appendChild(el("th", "mono", c));
        }
        thead.appendChild(htr);
        tbl.appendChild(thead);
        const tbody = el("tbody");
        for (const d of trends) {
          const tr = el("tr");
          tr.appendChild(el("td", "mono", d.day));
          for (const c of cols) {
            tr.appendChild(el("td", null, String((d.counts && d.counts[c]) || 0)));
          }
          tbody.appendChild(tr);
        }
        tbl.appendChild(tbody);
        trendBox.appendChild(tbl);
      }
      relQualityHost.appendChild(trendBox);
    }

    // Memory relationship statuses
    const relStEntries = Object.entries(snap.relationship_statuses || {});
    if (!relStEntries.length) {
      relStatusHost.appendChild(el("div", "empty-state", "Δεν υπάρχουν εξουσιοδοτημένες γραμμές στον πίνακα entity_relationships."));
    } else {
      renderKvChips(relStatusHost, relStEntries.map(([k, v]) => [k === "forgotten" ? "forgotten (πλήθος μόνο)" : k, v, false]));
    }

    // Memory Feedback summary (distinguishes unavailable vs no_observations vs observed incl. zero counts)
    const fbs = snap.feedback_summary;
    if (!fbs || fbs.status === "unavailable") {
      fbHost.appendChild(el("div", "empty-state", (fbs && fbs.note) || "Ο πίνακας fact_feedback δεν είναι διαθέσιμος σε αυτή τη βάση."));
    } else if (fbs.status === "no_observations") {
      fbHost.appendChild(el("div", "empty-state", "Ο πίνακας fact_feedback υπάρχει, αλλά δεν υπάρχουν ακόμα παρατηρήσεις για τις εξουσιοδοτημένες μνήμες (0 παρατηρήσεις ≠ μη διαθέσιμο)."));
      if (fbs.note) fbHost.appendChild(el("div", "muted-note", fbs.note));
    } else {
      const chips = [
        ["facts_with_feedback", fbs.facts_with_feedback ?? 0, true],
        ["facts_zero_counts", fbs.facts_zero_counts ?? 0, true],
        ["total_helpful", fbs.total_helpful ?? 0, true],
        ["total_irrelevant", fbs.total_irrelevant ?? 0, true],
        ["last_feedback_at", fbs.last_feedback_at ? formatDateSec(fbs.last_feedback_at) : "—", false],
      ];
      for (const [k, v] of Object.entries(fbs.by_kind || {})) {
        chips.push([`kind:${k}`, v, true]);
      }
      renderKvChips(fbHost, chips);
      if (fbs.note) fbHost.appendChild(el("div", "muted-note", fbs.note));
    }

    // Bridge Diagnostics
    const br = currentBridge();
    if (!br || br.status !== "ok") {
      const msg = bridgeReasonLabel(br ? br.reason : "bridge_db_missing");
      for (const h of [brCandHost, brHoldHost, brRecHost, brDlvHost, brCheckinsHost]) {
        h.appendChild(el("div", "empty-state", msg));
      }
      renderKvChips(brHealthHost, [
        ["Memory DB Schema", `v${snap.schema}`, false],
        ["Memory Snapshot", formatDateSec(snap.as_of), false],
        ["Memory Query Time", `${snap.duration_ms} ms`, false],
        ["Bridge Status", "unavailable", true],
        ["Bridge Reason", br ? br.reason : "bridge_db_missing", true],
      ]);
      return;
    }

    // Candidates
    const cand = br.candidate_diagnostics || {};
    if (!cand.available) {
      brCandHost.appendChild(el("div", "empty-state", "Τηλεμετρία υποψηφίων μη διαθέσιμη (λείπει έγκυρο Bridge config). Αυτό διακρίνεται από μηδενικές τιμές."));
    } else {
      const decEntries = Object.entries(cand.decisions || {}).sort((a, b) => b[1] - a[1]);
      if (decEntries.length) {
        const total = decEntries.reduce((acc, [, n]) => acc + n, 0);
        const chartBox = el("div", "svg-chart-host");
        renderSvgBarChart(chartBox, decEntries.map(([label, count]) => ({
          label, count,
          barClass: label === "enrolled" ? "bar-active" : (label === "rejected" ? "bar-forgotten" : "bar-expired"),
        })), total, "Χωρίς υποψηφίους.");
        brCandHost.appendChild(chartBox);
      } else {
        brCandHost.appendChild(el("div", "empty-state", "0 καταγεγραμμένοι υποψήφιοι στο candidate_cases."));
      }
      renderKvChips(brCandHost, [
        ["automatic_status", cand.automatic_status, true],
        ["level / ceiling", `${cand.automatic_level}/${cand.automatic_ceiling}`, true],
        ["processing_failures", cand.processing_failures, true],
        ["last_page_size", cand.last_page_size, true],
        ["sweep_pending", cand.sweep_pending === null ? null : String(cand.sweep_pending), true],
      ]);
    }

    // Holds & Rejections
    const holds = br.hold_reasons || {};
    const rejEntries = (cand.available && cand.rejections) ? Object.entries(cand.rejections).sort((a, b) => b[1] - a[1]) : [];
    const holdWrap = el("div", "rel-sections");
    const curSec = el("div", "sub-list");
    curSec.appendChild(el("h3", null, "Τρέχουσες Καταστάσεις Αναμονής / Ελέγχου"));
    renderKvChips(curSec, [
      ["blocked", holds.blocked ?? 0, true],
      ["needs_recheck", holds.needs_recheck ?? 0, true],
      ["needs_rebind_review", holds.needs_rebind_review ?? 0, true],
      ["uncertain_sent", holds.uncertain_sent ?? 0, true],
      ["restore_divergence", holds.restore_divergence ?? 0, true],
      ["reservation_quarantined", holds.reservation_quarantined ?? 0, true],
      ["source_redacted", holds.source_redacted ?? 0, true],
    ]);
    holdWrap.appendChild(curSec);
    if (rejEntries.length) {
      const rejSec = el("div", "sub-list");
      rejSec.appendChild(el("h3", null, "Λόγοι Απόρριψης Υποψηφίων (candidate_cases)"));
      renderKvChips(rejSec, rejEntries.map(([k, v]) => [k, v, true]));
      holdWrap.appendChild(rejSec);
    }
    const evHolds = Object.entries(holds.events || {}).sort((a, b) => b[1] - a[1]);
    if (evHolds.length) {
      const evSec = el("div", "sub-list");
      evSec.appendChild(el("h3", null, "Συμβάντα Hold / Προειδοποιήσεων"));
      renderKvChips(evSec, evHolds.map(([k, v]) => [k, v, true]));
      holdWrap.appendChild(evSec);
    }
    brHoldHost.appendChild(holdWrap);

    // Reconciliation
    const recEntries = Object.entries(br.reconciliation_outcomes || {}).sort((a, b) => b[1] - a[1]);
    if (!recEntries.length) {
      brRecHost.appendChild(el("div", "empty-state", "0 καταγεγραμμένα συμβάντα συμφιλίωσης στις εξουσιοδοτημένες υποθέσεις."));
    } else {
      renderKvChips(brRecHost, recEntries.map(([k, v]) => [k, v, true]));
    }

    // Delivery counters + Review telemetry
    const dlvWrap = el("div", "rel-sections");
    const dc = br.delivery_counters || {};
    const dSec = el("div", "sub-list");
    dSec.appendChild(el("h3", null, "Αποστολές & Αποδείξεις"));
    renderKvChips(dSec, [
      ["confirmed (receipt)", dc.confirmed ?? 0, true],
      ["scheduled_open", dc.scheduled_open ?? 0, true],
      ["attempted_unconfirmed", dc.attempted_unconfirmed ?? 0, true],
      ["uncertain_unconfirmed", dc.uncertain_unconfirmed ?? 0, true],
      ["refused", dc.refused ?? 0, true],
      ["failed", dc.failed ?? 0, true],
      ["late_confirmed_receipt", dc.late_confirmed_receipt ?? 0, true],
      ["late_timeout_report", dc.late_timeout_report ?? 0, true],
      ["late_error_report", dc.late_error_report ?? 0, true],
    ]);
    dlvWrap.appendChild(dSec);

    const rev = br.review_telemetry || {};
    const rSec = el("div", "sub-list");
    rSec.appendChild(el("h3", null, "Review Telemetry (m4_review)"));
    if (!rev.available) {
      rSec.appendChild(el("div", "muted-note", "Μη διαθέσιμη τηλεμετρία review (απουσία kv/config)."));
    } else {
      renderKvChips(rSec, [
        ["wakeups", rev.wakeups, true],
        ["review_claims", rev.review_claims, true],
        ["evaluations", rev.evaluations, true],
        ["measured_calls", rev.measured_calls, true],
        ["total_tokens", rev.total_tokens, true],
        ["batch_in_flight", String(rev.batch_in_flight), true],
      ]);
    }
    dlvWrap.appendChild(rSec);
    brDlvHost.appendChild(dlvWrap);

    // Outcome Check-ins & recorded decision reasons
    const oc = br.outcome_checkin_summary || {};
    const ocWrap = el("div", "rel-sections");
    const ocMeta = [
      ["outcome_checkin follow-ups", oc.followup_count ?? 0, true],
      ["policy_recheck_hours", oc.policy_recheck_hours === null || oc.policy_recheck_hours === undefined ? "μη διαθέσιμο" : String(oc.policy_recheck_hours), true],
    ];
    for (const [k, v] of Object.entries(oc.delivery_states || {})) {
      ocMeta.push([`delivery:${k}`, v, true]);
    }
    for (const [k, v] of Object.entries(oc.operational_buckets || {})) {
      ocMeta.push([`bucket:${k}`, v, true]);
    }
    const ocSec = el("div", "sub-list");
    ocSec.appendChild(el("h3", null, "Κατάσταση & Αποστολές outcome_checkin"));
    renderKvChips(ocSec, ocMeta);
    ocWrap.appendChild(ocSec);

    if (oc.candidate_decisions === null || oc.candidate_decisions === undefined) {
      ocWrap.appendChild(el("div", "muted-note", "Τηλεμετρία υποψηφίων outcome_checkin μη διαθέσιμη (απουσία έγκυρου Bridge config)."));
    } else if (Object.keys(oc.candidate_decisions).length) {
      const ocCandSec = el("div", "sub-list");
      ocCandSec.appendChild(el("h3", null, "Αποφάσεις & Λόγοι Υποψηφίων (outcome_checkin)"));
      const entries = [];
      for (const [dec, rMap] of Object.entries(oc.candidate_reasons_by_decision || {})) {
        for (const [rsn, cnt] of Object.entries(rMap || {})) {
          entries.push([`${dec}: ${rsn}`, cnt, true]);
        }
      }
      renderKvChips(ocCandSec, entries);
      ocWrap.appendChild(ocCandSec);
    }
    if (cand.available && cand.reasons_by_decision && Object.keys(cand.reasons_by_decision).length) {
      const allRSec = el("div", "sub-list");
      allRSec.appendChild(el("h3", null, "Όλοι οι καταγεγραμμένοι λόγοι υποψηφίων ανά απόφαση"));
      const entries = [];
      for (const [dec, rMap] of Object.entries(cand.reasons_by_decision)) {
        for (const [rsn, cnt] of Object.entries(rMap || {})) {
          entries.push([`${dec}: ${rsn}`, cnt, true]);
        }
      }
      renderKvChips(allRSec, entries);
      ocWrap.appendChild(allRSec);
    }
    if (oc.note) ocWrap.appendChild(el("div", "muted-note", oc.note));
    brCheckinsHost.appendChild(ocWrap);

    // Health & freshness
    const h = br.db_health || {};
    const healthEntries = [
      ["Memory Schema / Time", `v${snap.schema} / ${snap.duration_ms} ms`, false],
      ["Memory as_of", formatDateSec(snap.as_of), false],
      ["Bridge Schema / Time", `v${br.schema} / ${br.duration_ms} ms`, false],
      ["Bridge as_of", formatDateSec(br.as_of), false],
      ["Λειτουργία Bridge", modeDisplayLabel(br), false],
      ["Bridge quick_check", h.quick_check || "—", true],
      ["Bridge DB Size", formatBytes(h.size_bytes), false],
      ["WAL Present", h.wal_present ? "Ναι" : "Όχι", false],
      ["Reservation Status", br.reservation ? br.reservation.status : "none", true],
    ];
    for (const c of br.cursors || []) {
      healthEntries.push([`cursor: ${c.key}`, `${c.value} (${formatDate(c.updated_at)})`, true]);
    }
    renderKvChips(brHealthHost, healthEntries);
  }

  // ===== PHASE 4: RECALL TRACE INSPECTOR & QUALITY DASHBOARD =====

  function renderDistBars(host, title, mapping, barClass) {
    const card = el("div", "panel-card");
    card.appendChild(el("h3", "rec-sub-heading", title));
    const entries = Object.entries(mapping || {});
    if (!entries.length) {
      card.appendChild(el("div", "muted-note", "Δεν υπάρχουν καταγεγραμμένα δεδομένα."));
      host.appendChild(card);
      return;
    }
    const maxVal = Math.max(1, ...entries.map(([, v]) => Number(v) || 0));
    for (const [k, v] of entries) {
      const num = Number(v) || 0;
      const row = el("div", "rec-dist-row");
      row.appendChild(el("span", null, k));
      const track = el("div", "rec-dist-track");
      const fill = el("div", "rec-dist-fill " + (barClass || ""));
      fill.style.width = `${Math.max(4, Math.round((num / maxVal) * 100))}%`;
      track.appendChild(fill);
      row.appendChild(track);
      row.appendChild(el("span", "rec-score-cell", String(num)));
      card.appendChild(row);
    }
    host.appendChild(card);
  }

  function contextInclusionBadge(val) {
    if (val === "prefetch_injected") return ["prefetch_injected", "badge badge-active rec-ctx-badge"];
    if (val === "tool_returned") return ["tool_returned", "badge badge-info rec-ctx-badge"];
    if (val === "empty") return ["empty", "badge badge-neutral rec-ctx-badge"];
    return ["unavailable", "badge badge-neutral rec-ctx-badge"];
  }

  function openObservedTraceInGraph(traceId) {
    const snap = state.snapshot;
    const rt = (snap && snap.recall_traces) || {};
    const trace = (rt.traces || []).find((t) => t.trace_id === traceId) || null;
    const activeRelIds = new Set(((snap && snap.relations) || []).map((r) => r.id));
    const histRelIds = new Set(((snap && snap.historical_relations) || []).map((r) => r.id));
    const needsHistorical = Boolean(
      trace && (trace.traversed_edges || []).some((e) => !activeRelIds.has(e.rel_id) && histRelIds.has(e.rel_id))
    );
    state.observedTraceId = traceId;
    state.graphSelectedNode = null;
    state.graphSelectedEdgeId = null;
    state.graphHighlightedPathEdgeIds.clear();
    state.graphHighlightedPathNodeIds.clear();
    state.graphFilters.search = "";
    state.graphFilters.polarity = "all";
    state.graphFilters.predicate = "all";
    state.graphFilters.channel = "all";
    state.graphFilters.hopMode = "all";
    state.graphFilters.status = needsHistorical ? "all" : "current";
    state.graphFilters.showHistorical = needsHistorical;
    dom["graph-search"].value = "";
    dom["graph-polarity"].value = "all";
    dom["graph-predicate"].value = "all";
    dom["graph-channel"].value = "all";
    dom["graph-hop-mode"].value = "all";
    dom["graph-status"].value = state.graphFilters.status;
    dom["graph-show-historical"].checked = needsHistorical;
    setActiveTab("graph");
  }

  function filteredRecallTraces(allTraces) {
    const f = state.recFilters;
    return allTraces.filter((t) => {
      if (f.channel !== "all" && t.authorized_channel !== f.channel) return false;
      if (f.method !== "all" && !(t.strategies || []).includes(f.method)) return false;
      if (f.date && t.date_athens !== f.date) return false;
      if (f.hops !== "all" && String(t.max_hop ?? 0) !== f.hops) return false;
      const lat = Number(t.total_latency_ms ?? 0);
      if (f.latency === "lt25" && !(lat < 25)) return false;
      if (f.latency === "25to100" && !(lat >= 25 && lat <= 100)) return false;
      if (f.latency === "gt100" && !(lat > 100)) return false;
      const sel = Number(t.selected_count ?? 0);
      const isRedacted = Boolean(t.selection_redacted) || (sel === 0 && !t.context_inclusion);
      if (f.result === "with_selected" && sel <= 0) return false;
      if (f.result === "redacted_selection" && !isRedacted) return false;
      return true;
    });
  }

  function renderRecallDetail(trace, rtSnap) {
    const pane = dom["rec-detail"];
    clearNode(pane);
    if (!trace) {
      pane.appendChild(el("div", "empty-state", "Επιλέξτε ένα ίχνος ανάκλησης για να επιθεωρήσετε τα στάδια, τις πραγματικές βαθμολογίες, τους λόγους απόρριψης και τις διασχισμένες σχέσεις."));
      return;
    }

    const headRow = el("div", "detail-title-row");
    headRow.appendChild(el("span", "pill mono", trace.trace_id));
    headRow.appendChild(el("span", "badge badge-info", trace.entry_point));
    headRow.appendChild(el("span", "pill", trace.authorized_channel));
    const [ctxLabel, ctxCls] = contextInclusionBadge(trace.context_inclusion);
    headRow.appendChild(el("span", ctxCls, `context: ${ctxLabel}`));
    if (trace.redacted_items_count > 0) {
      headRow.appendChild(el("span", "badge badge-warn", `Αποκρύφθηκαν: ${trace.redacted_items_count}`));
    }
    pane.appendChild(headRow);

    if (trace.redacted_only) {
      pane.appendChild(el("div", "redacted-notice", "Αυτό το ίχνος αφορά session-scoped ή διαγραμμένες μνήμες. Δεν εκτίθενται αναγνωριστικά, περιεχόμενο ή διαδρομές."));
    } else if (trace.selection_redacted) {
      pane.appendChild(el("div", "redacted-notice", "Η επιλεγμένη μνήμη έχει διαγραφεί ή δεν είναι πλέον εξουσιοδοτημένη. Το ίχνος δεν μετράται ως γνήσιο μηδενικό αποτέλεσμα."));
    }

    const kv = el("div", "kv-grid");
    for (const [k, v] of [
      ["Χρονική σήμανση (Αθήνα)", formatDateSec(trace.ts_athens)],
      ["Συνολική καθυστέρηση", `${trace.total_latency_ms} ms`],
      ["Μέθοδοι", (trace.strategies || []).join(", ") || "—"],
      ["Αλματα (authorized)", `1-hop: ${trace.hop_1_count} · 2-hop: ${trace.hop_2_count}`],
      ["Σύσταση scoring", trace.scoring_version || "hybrid_v1"],
      ["Μέγεθος payload", `${trace.payload_bytes} B`],
    ]) {
      const item = el("div", "kv-item");
      item.appendChild(el("div", "kv-label", k));
      item.appendChild(el("div", "kv-val", v));
      kv.appendChild(item);
    }
    pane.appendChild(kv);

    pane.appendChild(el("div", "muted-note", "Σημείωση: Το prefetch_injected δείχνει ότι το μπλοκ επιστράφηκε στο context. Το tool_returned δείχνει επιστροφή από εργαλείο. Δεν παρατηρείται εσωτερική χρήση από το LLM."));

    // Expandable Retrieval Pipeline
    pane.appendChild(el("h3", "rec-sub-heading", "Διαδικασία Ανάκτησης (Pipeline Stages)"));
    const stageMeta = [
      ["query_prep_ms", "1. Προετοιμασία & Embedding", "Φιλτράρισμα ενεργών, Greeklish normalization, MPNet query embedding."],
      ["dense_fts_ms", "2. Dense + FTS5 + Hybrid", "Cosine similarity, BM25 FTS5 (top 40), exact ID & RRF σύνθεση."],
      ["structured_expand_ms", "3. Structured 1-hop Expansion", "Εξερχόμενες ενεργές θετικές σχέσεις από top anchors."],
      ["gate_select_ms", "4. Authorization, Gates & Dedup", "Έλεγχοι πρόσβασης, καναλιού, precision, Jaccard dedup & limit."],
      ["bounded_expand_ms", "5. Bounded 1-hop / 2-hop Fallback", "Ενιαίο snapshot traversal με αποχή σε ασάφεια ή υπερχείλιση."],
      ["format_ms", "6. Μορφοποίηση Context", "Κατασκευή ## Astakos Memory block & ενημέρωση recall_count."],
    ];
    const timings = trace.stage_timings_ms || {};
    const maxStage = Math.max(0.1, ...Object.values(timings).filter((v) => typeof v === "number"));
    const pipeList = el("div", "pipeline-list");
    for (const [key, label, desc] of stageMeta) {
      const val = timings[key];
      const executed = typeof val === "number";
      const det = document.createElement("details");
      det.className = "pipeline-stage " + (executed ? "stage-executed" : "stage-skipped");
      if (executed) det.open = true;
      const sum = document.createElement("summary");
      sum.appendChild(el("span", null, label));
      sum.appendChild(el("span", "rec-score-cell", executed ? `${val} ms` : "Δεν εκτελέστηκε"));
      det.appendChild(sum);
      if (executed) {
        const track = el("div", "pipeline-bar-track");
        const fill = el("div", "pipeline-bar-fill");
        fill.style.width = `${Math.max(3, Math.round((val / maxStage) * 100))}%`;
        track.appendChild(fill);
        det.appendChild(track);
      }
      det.appendChild(el("div", "pipeline-stage-body", desc));
      pipeList.appendChild(det);
    }
    pane.appendChild(pipeList);

    // Traversed Relationships & Observed Graph Action
    const edges = trace.traversed_edges || [];
    const edgeHead = el("div", "card-header");
    edgeHead.appendChild(el("h3", "rec-sub-heading", `Διασχισμένες Σχέσεις (${edges.length})`));
    if (edges.length > 0) {
      const gBtn = el("button", "btn btn-small btn-primary", "Προβολή στον Γράφο (Παρατηρημένη Διαδρομή)");
      gBtn.type = "button";
      gBtn.addEventListener("click", () => openObservedTraceInGraph(trace.trace_id));
      edgeHead.appendChild(gBtn);
    }
    pane.appendChild(edgeHead);
    if (!edges.length) {
      pane.appendChild(el("div", "muted-note", "Δεν διασχίστηκαν εξουσιοδοτημένες ακμές σχέσεων σε αυτό το ίχνος."));
    } else {
      for (const e of edges) {
        const ec = el("div", "rec-edge-card" + (e.selected ? " is-selected" : ""));
        const top = el("div", "detail-title-row");
        top.appendChild(el("span", e.selected ? "badge badge-observed" : "badge badge-neutral", `${e.hop_depth}-hop · ${e.direction}`));
        const stageList = Array.isArray(e.stages) && e.stages.length ? e.stages : [e.stage];
        top.appendChild(el("span", "pill", stageList.join(" → ")));
        top.appendChild(el("span", e.selected ? "badge badge-active" : "badge badge-warn", e.selected ? "επιλεγμένη διαδρομή" : "εξερευνήθηκε · απορρίφθηκε"));
        ec.appendChild(top);
        ec.appendChild(el("div", null, `${e.subject_name} —${e.predicate}→ ${e.object_name}`));
        if (e.source_preview) ec.appendChild(el("div", "muted-note", e.source_preview));
        const srcBtn = el("button", "link-btn", `Άνοιγμα υποστηρικτικής μνήμης (${e.source_fact_id})`);
        srcBtn.type = "button";
        srcBtn.addEventListener("click", () => jumpToFact(e.source_fact_id));
        ec.appendChild(srcBtn);
        if (e.anchor_fact_id && e.anchor_fact_id !== e.source_fact_id) {
          const ancBtn = el("button", "link-btn", `Αφετηρία (anchor): ${e.anchor_preview || e.anchor_fact_id}`);
          ancBtn.type = "button";
          ancBtn.addEventListener("click", () => jumpToFact(e.anchor_fact_id));
          ec.appendChild(ancBtn);
        }
        if (e.target_fact_id && e.target_fact_id !== e.source_fact_id && e.target_fact_id !== e.anchor_fact_id) {
          const tgtBtn = el("button", "link-btn", `Στόχος (target): ${e.target_preview || e.target_fact_id}`);
          tgtBtn.type = "button";
          tgtBtn.addEventListener("click", () => jumpToFact(e.target_fact_id));
          ec.appendChild(tgtBtn);
        }
        pane.appendChild(ec);
      }
    }

    // Candidates & Real Scores
    const cands = trace.candidates || [];
    pane.appendChild(el("h3", "rec-sub-heading", `Υποψήφιοι & Πραγματικές Βαθμολογίες (${cands.length})`));
    if (!cands.length) {
      pane.appendChild(el("div", "muted-note", "Κανένας εξουσιοδοτημένος υποψήφιος."));
    } else {
      const wrap = el("div", "rec-table-wrap");
      const tbl = el("table", "rec-table");
      const thead = document.createElement("thead");
      const hr = document.createElement("tr");
      for (const h of ["#", "Μνήμη", "score", "dense", "fts_rank", "exact_id", "Κατάσταση"]) {
        hr.appendChild(el("th", null, h));
      }
      thead.appendChild(hr);
      tbl.appendChild(thead);
      const tbody = document.createElement("tbody");
      for (const c of cands) {
        const tr = document.createElement("tr");
        tr.appendChild(el("td", "rec-score-cell", c.is_bridge ? `B${c.hop}` : String(c.rank ?? "—")));
        const tdFact = document.createElement("td");
        const fBtn = el("button", "link-btn", `${c.entity ? `[${c.entity}] ` : ""}${c.content_preview}`);
        fBtn.type = "button";
        fBtn.addEventListener("click", () => jumpToFact(c.fact_id));
        tdFact.appendChild(fBtn);
        tr.appendChild(tdFact);
        tr.appendChild(el("td", "rec-score-cell", c.score === null || c.score === undefined ? "—" : String(c.score)));
        tr.appendChild(el("td", "rec-score-cell", c.dense_score === null || c.dense_score === undefined ? "—" : String(c.dense_score)));
        tr.appendChild(el("td", "rec-score-cell", c.fts_rank === null || c.fts_rank === undefined ? "null" : String(c.fts_rank)));
        tr.appendChild(el("td", "rec-score-cell", String(c.exact_id_hits ?? 0)));
        const tdSt = document.createElement("td");
        tdSt.appendChild(el("span", c.selected ? "badge badge-active" : "badge badge-neutral", c.selected ? "επιλέχθηκε" : "υποψήφιο"));
        tr.appendChild(tdSt);
        tbody.appendChild(tr);
      }
      tbl.appendChild(tbody);
      wrap.appendChild(tbl);
      pane.appendChild(wrap);

      const defs = (rtSnap && rtSnap.score_definitions) || {};
      const defList = el("div", "sub-list");
      for (const [k, d] of Object.entries(defs)) {
        defList.appendChild(el("div", "muted-note", `${k}: ${d}`));
      }
      pane.appendChild(defList);
    }

    // Rejections
    const rejs = trace.rejections || [];
    pane.appendChild(el("h3", "rec-sub-heading", `Λόγοι Απόρριψης / Φιλτραρίσματος (${rejs.length})`));
    if (!rejs.length) {
      pane.appendChild(el("div", "muted-note", "Καμία καταγεγραμμένη απόρριψη."));
    } else {
      const rWrap = el("div", "rec-table-wrap");
      const rTbl = el("table", "rec-table");
      const rh = document.createElement("thead");
      const rhr = document.createElement("tr");
      for (const h of ["Στάδιο", "Κωδικός αιτίας", "Σχετική μνήμη"]) {
        rhr.appendChild(el("th", null, h));
      }
      rh.appendChild(rhr);
      rTbl.appendChild(rh);
      const rb = document.createElement("tbody");
      for (const r of rejs) {
        const tr = document.createElement("tr");
        tr.appendChild(el("td", "rec-score-cell", r.stage));
        const tdCode = document.createElement("td");
        tdCode.appendChild(el("span", "rec-score-cell", r.reason_code));
        if (r.rescued) {
          tdCode.appendChild(el("span", "badge badge-info", " διασώθηκε (bridge)"));
        }
        tr.appendChild(tdCode);
        const tdM = document.createElement("td");
        if (r.fact_id) {
          const btn = el("button", "link-btn", r.content_preview || r.fact_id);
          btn.type = "button";
          btn.addEventListener("click", () => jumpToFact(r.fact_id));
          tdM.appendChild(btn);
        } else {
          tdM.appendChild(el("span", "muted-note", "Επίπεδο pipeline"));
        }
        tr.appendChild(tdM);
        rb.appendChild(tr);
      }
      rTbl.appendChild(rb);
      rWrap.appendChild(rTbl);
      pane.appendChild(rWrap);
    }
  }

  function renderRecalls() {
    const snap = state.snapshot;
    const rt = (snap && snap.recall_traces) || null;
    const unavailCard = dom["recalls-unavailable-card"];
    const qualityCard = dom["recalls-quality-card"];
    const kpisHost = dom["recalls-quality-kpis"];
    const bdHost = dom["recalls-quality-breakdown"];
    const listHost = dom["rec-list"];
    clearNode(kpisHost);
    clearNode(bdHost);
    clearNode(listHost);

    if (!rt || rt.status !== "ok") {
      unavailCard.hidden = false;
      qualityCard.hidden = true;
      dom["recalls-try-demo"].hidden = state.demoMode;
      const reason = rt ? rt.reason : "recall_traces_table_missing";
      const isAwaiting = reason === "awaiting_first_trace" || (rt && rt.tracing_state === "enabled_awaiting_first_trace");
      if (dom["recalls-unavailable-title"]) {
        dom["recalls-unavailable-title"].textContent = isAwaiting
          ? "Η καταγραφή ιχνών ανάκλησης είναι ενεργή — αναμονή πρώτου ίχνους"
          : "Η καταγραφή ιχνών ανάκλησης (Recall Tracing) δεν είναι διαθέσιμη";
      }
      const reasonMap = {
        awaiting_first_trace: "Η εξουσιοδότηση καταγραφής ιχνών είναι ενεργή στη βάση astakos_memory.db, αλλά δεν έχει καταγραφεί ακόμη η πρώτη μη κενή ανάκληση. Για απενεργοποίηση τρέξτε: python scripts/install_plugin.py --disable-recall-tracing --hermes-home \"$HERMES_HOME\".",
        recall_traces_table_missing: "Η καταγραφή ιχνών ανάκλησης είναι απενεργοποιημένη και ο πίνακας recall_traces δεν υπάρχει στην astakos_memory.db αυτού του προφίλ. Για ρητή ενεργοποίηση τρέξτε: python scripts/install_plugin.py --enable-recall-tracing --hermes-home \"$HERMES_HOME\".",
        recall_traces_db_unreadable: "Η βάση astakos_memory.db δεν μπόρεσε να διαβαστεί για recall_traces σε read-only λειτουργία.",
        unsupported_trace_schema: "Μη υποστηριζόμενη έκδοση πίνακα recall_traces (αναμένεται schema v2).",
        unsafe_trace_db_path: "Η διαδρομή της βάσης απορρίφθηκε (symlink / reparse point).",
        missing_owner_or_profile: "Λείπει η ταυτοποίηση τοπικού ιδιοκτήτη ή προφίλ.",
      };
      dom["recalls-unavailable-text"].textContent = reasonMap[reason] || "Μη διαθέσιμη τηλεμετρία.";
      dom["rec-count"].textContent = "0 ίχνη ανάκλησης";
      renderRecallDetail(null, rt);
      return;
    }

    unavailCard.hidden = true;
    qualityCard.hidden = false;
    dom["rec-retention-meta"].textContent = `Όριο διατήρησης: ${rt.retention_cap || 500} ίχνη/προφίλ · Ίχνη: ${formatBytes(rt.trace_storage_bytes)} (DB: ${formatBytes(rt.db_size_bytes)}) · Αποκρύφθηκαν: ${rt.redacted_items_total || 0}`;

    const qd = rt.quality_dashboard || {};
    const obs = qd.observation_period;
    const obsStr = obs
      ? `${formatDate(obs.first_ts)} → ${formatDate(obs.last_ts)} (${obs.span_hours} ώρες)`
      : "Χωρίς παρατηρήσεις";
    dom["recalls-quality-meta"].textContent = `Δείγμα: ${qd.sample_size || 0} · Περίοδος: ${obsStr}`;
    dom["recalls-accuracy-disclaimer"].textContent = qd.accuracy_disclaimer || "";

    const lat = qd.latency_ms || {};
    const c2s = qd.candidate_to_selection || {};
    const hops = qd.hop_usage || {};
    const redSel = qd.redacted_selection_count ?? 0;
    const zLabel = `Μη καταγ. · ${redSel} αποκρ.`;
    const kpiItems = [
      ["Σύνολο Ιχνών", String(qd.sample_size ?? 0) + (rt.truncated ? "+" : ""), "kpi-accent"],
      ["Συχνότητα / ημέρα", qd.recall_frequency_per_day !== null && qd.recall_frequency_per_day !== undefined ? String(qd.recall_frequency_per_day) : "—", "kpi-accent"],
      ["0-αποτ. / Αποκρυμμένα", zLabel, redSel > 0 ? "kpi-expired" : "kpi-archived"],
      ["Λόγος επιλογής", `${c2s.total_selected ?? 0}/${c2s.total_candidates ?? 0}${c2s.ratio !== null && c2s.ratio !== undefined ? ` (${c2s.ratio})` : ""}`, "kpi-future"],
      ["Διάμεσος / p95 ms", `${lat.median ?? "—"} / ${lat.p95 ?? "—"}`, "kpi-future"],
      ["Χρήση 1-hop / 2-hop", `${hops.traces_with_1hop ?? 0} / ${hops.traces_with_2hop ?? 0}`, "kpi-active"],
    ];
    for (const [label, val, cls] of kpiItems) {
      const card = el("div", "kpi-card " + cls);
      card.appendChild(el("span", "kpi-label", label));
      card.appendChild(el("span", "kpi-value", val));
      kpisHost.appendChild(card);
    }

    renderDistBars(bdHost, "Κατανομή Στρατηγικών Ανάκτησης", qd.strategy_distribution, "fill-green");
    renderDistBars(bdHost, "Κυριότεροι Λόγοι Τελικού Φιλτραρίσματος", qd.filtering_reasons, "fill-warn");
    const relOut = qd.relationship_outcomes || {};
    renderDistBars(bdHost, "Αποτελέσματα Σχέσεων σε Ανακλήσεις", {
      "traces_with_traversal": relOut.traces_with_traversal || 0,
      "traces_with_selected_edges": relOut.traces_with_selected_edges || 0,
      "traces_with_aborted_overflow": relOut.traces_with_aborted_overflow || 0,
      "total_traversed_edges": relOut.total_traversed_edges || 0,
      "total_selected_edges": relOut.total_selected_edges || 0,
      "total_unselected_edges": relOut.total_unselected_edges || 0,
      "rescued_bridge_anchors": qd.rescued_count || 0,
    }, "");

    const allTraces = rt.traces || [];
    const chVals = Array.from(new Set(allTraces.map((t) => t.authorized_channel).filter(Boolean))).sort();
    const mVals = Array.from(new Set(allTraces.flatMap((t) => t.strategies || []))).sort();
    state.recFilters.channel = populateSelectOptions(dom["rec-channel"], chVals, "Όλα τα κανάλια", state.recFilters.channel);
    state.recFilters.method = populateSelectOptions(dom["rec-method"], mVals, "Όλες οι μέθοδοι", state.recFilters.method);

    const rows = filteredRecallTraces(allTraces);
    dom["rec-count"].textContent = `${rows.length} / ${allTraces.length} ίχνη ανάκλησης`;
    if (!rows.length) {
      listHost.appendChild(el("div", "empty-state", "Δεν βρέθηκαν ίχνη που να ταιριάζουν στα επιλεγμένα φίλτρα."));
      renderRecallDetail(null, rt);
      return;
    }

    if (!state.selectedTraceId || !rows.some((r) => r.trace_id === state.selectedTraceId)) {
      state.selectedTraceId = rows[0].trace_id;
    }
    for (const t of rows) {
      const btn = el("button", "fact-row" + (t.trace_id === state.selectedTraceId ? " selected" : ""));
      btn.type = "button";
      btn.setAttribute("role", "option");
      btn.setAttribute("aria-selected", t.trace_id === state.selectedTraceId ? "true" : "false");
      const top = el("div", "fact-row-top");
      top.appendChild(el("span", "pill mono", t.trace_id));
      top.appendChild(el("span", "pill", t.authorized_channel));
      if (t.max_hop > 0) top.appendChild(el("span", "badge badge-observed", `${t.max_hop}-hop`));
      if (t.selected_count === 0) top.appendChild(el("span", "badge badge-warn", "0 επιλ."));
      top.appendChild(el("span", "muted-note rec-score-cell", `${t.total_latency_ms} ms`));
      btn.appendChild(top);
      btn.appendChild(el("div", "fact-row-meta", `${formatDateSec(t.ts_athens)} · ${t.entry_point} · ${(t.strategies || []).join(", ")}`));
      btn.appendChild(el("div", "fact-row-meta", `Υποψήφιοι: ${(t.candidates || []).length} · Επιλεγμένες: ${t.selected_count} · context: ${t.context_inclusion || "unavailable"}`));
      btn.addEventListener("click", () => {
        state.selectedTraceId = t.trace_id;
        renderRecalls();
      });
      listHost.appendChild(btn);
    }

    const active = rows.find((r) => r.trace_id === state.selectedTraceId) || null;
    renderRecallDetail(active, rt);
  }

  function renderAll() {
    updateBannersAndHeader();
    renderOverview();
    renderActivitySection();
    renderRecalls();
    renderBrowser();
    renderGraph();
    renderBridgeMonitor();
    renderBridgeTimeline();
    renderTimeline();
    renderDiagnostics();
  }

  async function fetchLiveSnapshot() {
    if (state.refreshInFlight || state.demoMode) {
      return;
    }
    if (!state.token) {
      state.authFailed = true;
      updateBannersAndHeader();
      return;
    }
    state.refreshInFlight = true;
    dom["refresh-btn"].disabled = true;
    updateConnectionPill();
    try {
      const resp = await fetch("/api/state", {
        method: "GET",
        headers: { Authorization: "Bearer " + state.token },
        cache: "no-store",
      });
      if (resp.status === 401) {
        state.authFailed = true;
        state.staleError = "";
        updateBannersAndHeader();
        return;
      }
      if (!resp.ok) {
        let detail = "HTTP " + resp.status;
        try {
          const payload = await resp.json();
          if (payload && payload.error) {
            detail = String(payload.error);
          }
        } catch (_) {
          // Ignore non-JSON error body
        }
        state.staleError = detail;
        updateBannersAndHeader();
        return;
      }
      const data = await resp.json();
      const isInitial = !state.baselineLoaded;
      const incoming = data.live_activity || [];
      const currentUids = new Set(incoming.map(item => item.uid).filter(Boolean));
      // Badges describe only the currently authorized and bounded snapshot.
      for (const uid of state.newActivityUids) {
        if (!currentUids.has(uid)) state.newActivityUids.delete(uid);
      }
      for (const item of incoming) {
        if (!item.uid) continue;
        if (!state.seenActivityUids.has(item.uid)) {
          state.seenActivityUids.add(item.uid);
          if (!isInitial) {
            state.newActivityUids.add(item.uid);
          }
        }
      }
      state.baselineLoaded = true;
      state.authFailed = false;
      state.staleError = "";
      state.liveSnapshot = data;
      state.lastRefreshedAt = new Date();
      if (!state.demoMode) {
        state.snapshot = data;
        // Reconcile every rendered view with the fresh authorized snapshot, even
        // when there are no new UIDs. Keep filters and selection state, but never
        // leave revoked/forgotten or edited row content in the old DOM.
        renderAll();
      }
    } catch (_) {
      state.staleError = "Αποτυχία σύνδεσης με τον τοπικό εξυπηρετητή Explorer.";
      updateBannersAndHeader();
    } finally {
      state.refreshInFlight = false;
      dom["refresh-btn"].disabled = false;
      updateConnectionPill();
    }
  }

  function schedulePolling() {
    if (pollTimer) {
      clearInterval(pollTimer);
      pollTimer = null;
    }
    if (state.autoRefresh && !document.hidden && !state.demoMode) {
      pollTimer = setInterval(fetchLiveSnapshot, POLL_MS);
    }
  }

  function zoomAroundCenter(factor) {
    const svg = dom["graph-svg"];
    const rect = svg.getBoundingClientRect();
    const vbX = rect.width ? (960 / 2) : 480;
    const vbY = rect.height ? (600 / 2) : 300;
    const nextK = Math.max(0.4, Math.min(3.2, state.graphTransform.k * factor));
    const ratio = nextK / state.graphTransform.k;
    state.graphTransform.x = vbX - ratio * (vbX - state.graphTransform.x);
    state.graphTransform.y = vbY - ratio * (vbY - state.graphTransform.y);
    state.graphTransform.k = nextK;
    applyGraphTransform();
  }

  function resetGraphView() {
    state.graphTransform = { x: 0, y: 0, k: 1 };
    applyGraphTransform();
  }

  function bindEvents() {
    for (const btn of dom.tabButtons) {
      btn.addEventListener("click", () => setActiveTab(btn.dataset.tab));
    }

    dom["overview-open-bridge"].addEventListener("click", () => setActiveTab("bridge"));

    dom["refresh-btn"].addEventListener("click", () => {
      if (state.demoMode) {
        renderAll();
      } else {
        fetchLiveSnapshot();
      }
    });

    dom["auto-refresh-toggle"].addEventListener("change", () => {
      state.autoRefresh = dom["auto-refresh-toggle"].checked;
      schedulePolling();
    });

    function toggleDemo(forceMode) {
      const next = typeof forceMode === "boolean" ? forceMode : !state.demoMode;
      state.demoMode = next;
      state.selectedFactId = null;
      state.selectedBridgeId = null;
      state.selectedBridgeStage = null;
      state.graphSelectedNode = null;
      state.graphSelectedEdgeId = null;
      state.graphHighlightedPathEdgeIds.clear();
      state.graphHighlightedPathNodeIds.clear();
      state.observedTraceId = null;
      state.selectedTraceId = null;
      state.browserPage = 1;
      resetGraphView();
      if (next) {
        state.snapshot = buildSyntheticDemoSnapshot();
      } else {
        state.snapshot = state.liveSnapshot;
        if (!state.liveSnapshot) {
          fetchLiveSnapshot();
        }
      }
      schedulePolling();
      renderAll();
    }

    dom["demo-btn"].addEventListener("click", () => toggleDemo());
    dom["exit-demo-btn"].addEventListener("click", () => toggleDemo(false));
    dom["graph-try-demo"].addEventListener("click", () => toggleDemo(true));
    dom["bridge-try-demo"].addEventListener("click", () => toggleDemo(true));
    dom["recalls-try-demo"].addEventListener("click", () => toggleDemo(true));
    dom["graph-clear-observed"].addEventListener("click", () => {
      state.observedTraceId = null;
      renderGraph();
    });

    // Recall Traces filters
    for (const [id, key] of [
      ["rec-channel", "channel"], ["rec-method", "method"], ["rec-date", "date"],
      ["rec-hops", "hops"], ["rec-latency", "latency"], ["rec-result", "result"],
    ]) {
      dom[id].addEventListener("change", () => {
        state.recFilters[key] = dom[id].value;
        renderRecalls();
      });
    }
    dom["rec-reset"].addEventListener("click", () => {
      state.recFilters = { channel: "all", method: "all", date: "", hops: "all", latency: "all", result: "all" };
      dom["rec-date"].value = "";
      dom["rec-hops"].value = "all";
      dom["rec-latency"].value = "all";
      dom["rec-result"].value = "all";
      renderRecalls();
    });

    // Browser filters
    dom["browser-search"].addEventListener("input", () => {
      state.browserFilters.search = dom["browser-search"].value;
      state.browserPage = 1;
      renderBrowser();
    });
    for (const [id, key] of [
      ["browser-status", "status"], ["browser-feedback", "feedback"], ["browser-type", "type"], ["browser-entity", "entity"],
      ["browser-domain", "domain"], ["browser-origin", "origin"], ["browser-channel", "channel"],
      ["browser-verification", "verification"], ["browser-sort", "sort"],
    ]) {
      dom[id].addEventListener("change", () => {
        state.browserFilters[key] = dom[id].value;
        state.browserPage = 1;
        renderBrowser();
      });
    }
    dom["browser-reset"].addEventListener("click", () => {
      state.browserFilters = {
        search: "", status: "all", feedback: "all", type: "all", entity: "all",
        domain: "all", origin: "all", channel: "all", verification: "all", sort: "updated_desc",
      };
      dom["browser-search"].value = "";
      dom["browser-status"].value = "all";
      dom["browser-feedback"].value = "all";
      dom["browser-sort"].value = "updated_desc";
      state.browserPage = 1;
      renderBrowser();
    });

    // Live Activity & Recall Inspector controls
    dom["act-sub-feed"].addEventListener("click", () => {
      state.activitySubTab = "feed";
      renderActivitySection();
    });
    dom["act-sub-recall"].addEventListener("click", () => {
      state.activitySubTab = "recall";
      renderActivitySection();
    });
    dom["act-search"].addEventListener("input", () => {
      state.actFilters.search = dom["act-search"].value;
      renderActivityFeed();
    });
    for (const [id, key] of [
      ["act-source", "source"], ["act-category", "category"],
      ["act-channel", "channel"], ["act-recency", "recency"], ["act-severity", "severity"],
    ]) {
      dom[id].addEventListener("change", () => {
        state.actFilters[key] = dom[id].value;
        renderActivityFeed();
      });
    }
    dom["act-clear-new"].addEventListener("click", () => {
      state.newActivityUids.clear();
      updateConnectionPill();
      renderActivityFeed();
    });
    dom["act-reset"].addEventListener("click", () => {
      state.actFilters = { search: "", source: "all", category: "all", channel: "all", recency: "all", severity: "all" };
      dom["act-search"].value = "";
      dom["act-source"].value = "all";
      dom["act-category"].value = "all";
      dom["act-recency"].value = "all";
      dom["act-severity"].value = "all";
      renderActivityFeed();
    });
    dom["browser-prev"].addEventListener("click", () => {
      if (state.browserPage > 1) {
        state.browserPage -= 1;
        renderBrowser();
      }
    });
    dom["browser-next"].addEventListener("click", () => {
      state.browserPage += 1;
      renderBrowser();
    });

    // Bridge Monitor filters
    dom["bridge-search"].addEventListener("input", () => {
      state.bridgeFilters.search = dom["bridge-search"].value;
      renderBridgeMonitor();
    });
    for (const [id, key] of [
      ["bridge-status-filter", "status"], ["bridge-trigger-filter", "trigger"],
      ["bridge-category-filter", "category"],
      ["bridge-channel-filter", "channel"],
      ["bridge-delivery-filter", "delivery"], ["bridge-source-filter", "source"],
    ]) {
      dom[id].addEventListener("change", () => {
        state.bridgeFilters[key] = dom[id].value;
        renderBridgeMonitor();
      });
    }
    dom["bridge-reset"].addEventListener("click", () => {
      state.bridgeFilters = { search: "", status: "all", trigger: "all", category: "all", channel: "all", delivery: "all", source: "all" };
      dom["bridge-search"].value = "";
      dom["bridge-status-filter"].value = "all";
      dom["bridge-category-filter"].value = "all";
      dom["bridge-delivery-filter"].value = "all";
      dom["bridge-source-filter"].value = "all";
      renderBridgeMonitor();
    });

    // Bridge Timeline filters
    dom["bt-search"].addEventListener("input", () => {
      state.btFilters.search = dom["bt-search"].value;
      renderBridgeTimeline();
    });
    for (const [id, key] of [
      ["bt-category", "category"], ["bt-type", "type"], ["bt-case", "caseId"],
      ["bt-severity", "severity"], ["bt-sort", "sort"],
    ]) {
      dom[id].addEventListener("change", () => {
        state.btFilters[key] = dom[id].value;
        renderBridgeTimeline();
      });
    }
    dom["bt-reset"].addEventListener("click", () => {
      state.btFilters = { search: "", category: "all", type: "all", caseId: "all", severity: "all", sort: "desc" };
      dom["bt-search"].value = "";
      dom["bt-category"].value = "all";
      dom["bt-severity"].value = "all";
      dom["bt-sort"].value = "desc";
      renderBridgeTimeline();
    });

    // Graph controls
    dom["graph-search"].addEventListener("input", () => {
      state.graphFilters.search = dom["graph-search"].value;
      renderGraph();
    });
    dom["graph-polarity"].addEventListener("change", () => {
      state.graphFilters.polarity = dom["graph-polarity"].value;
      renderGraph();
    });
    dom["graph-predicate"].addEventListener("change", () => {
      state.graphFilters.predicate = dom["graph-predicate"].value;
      renderGraph();
    });
    dom["graph-channel"].addEventListener("change", () => {
      state.graphFilters.channel = dom["graph-channel"].value;
      renderGraph();
    });
    dom["graph-hop-mode"].addEventListener("change", () => {
      if (dom["graph-hop-mode"].value !== "all") {
        state.observedTraceId = null;
      }
      state.graphFilters.hopMode = dom["graph-hop-mode"].value;
      renderGraph();
    });
    dom["graph-status"].addEventListener("change", () => {
      state.graphFilters.status = dom["graph-status"].value;
      state.graphFilters.showHistorical = state.graphFilters.status !== "current";
      dom["graph-show-historical"].checked = state.graphFilters.showHistorical;
      renderGraph();
    });
    dom["graph-show-historical"].addEventListener("change", () => {
      state.graphFilters.showHistorical = dom["graph-show-historical"].checked;
      state.graphFilters.status = state.graphFilters.showHistorical ? "all" : "current";
      dom["graph-status"].value = state.graphFilters.status;
      renderGraph();
    });
    dom["graph-show-isolated"].addEventListener("change", () => {
      state.graphFilters.showIsolated = dom["graph-show-isolated"].checked;
      renderGraph();
    });
    dom["graph-zoom-in"].addEventListener("click", () => zoomAroundCenter(1.2));
    dom["graph-zoom-out"].addEventListener("click", () => zoomAroundCenter(1 / 1.2));
    dom["graph-zoom-reset"].addEventListener("click", resetGraphView);

    const svg = dom["graph-svg"];
    svg.addEventListener("wheel", (ev) => {
      ev.preventDefault();
      zoomAroundCenter(ev.deltaY < 0 ? 1.12 : 1 / 1.12);
    }, { passive: false });

    svg.addEventListener("pointerdown", (ev) => {
      if (ev.target.closest(".graph-node") || ev.target.closest(".graph-edge-group")) {
        return;
      }
      state.graphPanActive = true;
      state.graphPanMoved = false;
      state.graphPanOrigin = { x: ev.clientX, y: ev.clientY, tx: state.graphTransform.x, ty: state.graphTransform.y };
      if (typeof svg.setPointerCapture === "function") {
        svg.setPointerCapture(ev.pointerId);
      }
    });
    svg.addEventListener("pointermove", (ev) => {
      if (!state.graphPanActive) {
        return;
      }
      const rect = svg.getBoundingClientRect();
      const scaleX = rect.width ? 960 / rect.width : 1;
      const scaleY = rect.height ? 600 / rect.height : 1;
      const dx = ev.clientX - state.graphPanOrigin.x;
      const dy = ev.clientY - state.graphPanOrigin.y;
      if (Math.abs(dx) > 3 || Math.abs(dy) > 3) {
        state.graphPanMoved = true;
      }
      state.graphTransform.x = state.graphPanOrigin.tx + dx * scaleX;
      state.graphTransform.y = state.graphPanOrigin.ty + dy * scaleY;
      applyGraphTransform();
    });
    function endPan(ev) {
      if (state.graphPanActive && !state.graphPanMoved) {
        state.graphSelectedNode = null;
        state.graphSelectedEdgeId = null;
        renderGraph();
      }
      state.graphPanActive = false;
      if (ev && typeof svg.releasePointerCapture === "function") {
        try {
          svg.releasePointerCapture(ev.pointerId);
        } catch (_) {
          // Ignore if not captured
        }
      }
    }
    svg.addEventListener("pointerup", endPan);
    svg.addEventListener("pointercancel", () => { state.graphPanActive = false; });
    svg.addEventListener("keydown", (ev) => {
      if (ev.target !== svg) {
        return;
      }
      if (ev.key === "+" || ev.key === "=") {
        ev.preventDefault(); zoomAroundCenter(1.2);
      } else if (ev.key === "-") {
        ev.preventDefault(); zoomAroundCenter(1 / 1.2);
      } else if (ev.key === "0") {
        ev.preventDefault(); resetGraphView();
      } else if (ev.key === "ArrowLeft") {
        ev.preventDefault(); state.graphTransform.x += 30; applyGraphTransform();
      } else if (ev.key === "ArrowRight") {
        ev.preventDefault(); state.graphTransform.x -= 30; applyGraphTransform();
      } else if (ev.key === "ArrowUp") {
        ev.preventDefault(); state.graphTransform.y += 30; applyGraphTransform();
      } else if (ev.key === "ArrowDown") {
        ev.preventDefault(); state.graphTransform.y -= 30; applyGraphTransform();
      }
    });

    // Memory Timeline filters
    dom["timeline-search"].addEventListener("input", () => {
      state.timelineFilters.search = dom["timeline-search"].value;
      renderTimeline();
    });
    dom["timeline-action"].addEventListener("change", () => {
      state.timelineFilters.action = dom["timeline-action"].value;
      renderTimeline();
    });
    dom["timeline-source"].addEventListener("change", () => {
      state.timelineFilters.source = dom["timeline-source"].value;
      renderTimeline();
    });
    dom["timeline-reset"].addEventListener("click", () => {
      state.timelineFilters = { search: "", action: "all", source: "all" };
      dom["timeline-search"].value = "";
      renderTimeline();
    });

    document.addEventListener("visibilitychange", () => {
      schedulePolling();
      updateConnectionPill();
      if (!document.hidden && state.autoRefresh && !state.demoMode && state.token) {
        fetchLiveSnapshot();
      }
    });
  }

  function init() {
    extractTokenFromFragment();
    cacheDom();
    bindEvents();
    if (state.token) {
      fetchLiveSnapshot();
      schedulePolling();
    } else {
      state.authFailed = true;
      renderAll();
    }
  }

  document.addEventListener("DOMContentLoaded", init);
})();
