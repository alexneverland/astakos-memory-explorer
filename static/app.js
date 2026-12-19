(function () {
  "use strict";

  const PAGE_SIZE = 50;
  const POLL_MS = 15000;
  const SVG_NS = "http://www.w3.org/2000/svg";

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
      type: "all",
      entity: "all",
      domain: "all",
      origin: "all",
      verification: "all",
      sort: "updated_desc",
    },
    graphFilters: {
      search: "",
      polarity: "all",
      predicate: "all",
      showIsolated: true,
    },
    graphSelectedNode: null,
    graphSelectedEdgeId: null,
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

  function clearNode(el) {
    while (el.firstChild) {
      el.removeChild(el.firstChild);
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
    return d.toLocaleString("el-GR", {
      year: "numeric",
      month: "2-digit",
      day: "2-digit",
      hour: "2-digit",
      minute: "2-digit",
    });
  }

  function statusBadgeClass(status) {
    const allowed = new Set(["active", "expired", "superseded", "archived", "future", "forgotten"]);
    return "badge " + (allowed.has(status) ? "badge-" + status : "badge-archived");
  }

  function buildSyntheticDemoSnapshot() {
    const nowIso = "2026-12-18T15:00:00+02:00";
    return {
      schema: 3,
      scope: "Συνθετική επίδειξη • φανταστικά δεδομένα",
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
          id: "demo-r1",
          subject_entity_id: "ent-vortex",
          subject_name: "Vortex",
          predicate: "hosted_on",
          object_entity_id: "ent-atlas",
          object_name: "Atlas",
          polarity: "positive",
          confidence: 0.96,
          source_fact_id: "demo-f1",
          valid_from: "2026-12-15T11:30:00+02:00",
          valid_until: null,
        },
        {
          id: "demo-r2",
          subject_entity_id: "ent-atlas",
          subject_name: "Atlas",
          predicate: "uses",
          object_entity_id: "ent-cedar",
          object_name: "Cedar",
          polarity: "positive",
          confidence: 0.93,
          source_fact_id: "demo-f2",
          valid_from: "2026-12-14T16:10:00+02:00",
          valid_until: null,
        },
        {
          id: "demo-r3",
          subject_entity_id: "ent-juniper",
          subject_name: "Juniper",
          predicate: "runs_on",
          object_entity_id: "ent-elm",
          object_name: "Elm",
          polarity: "negated",
          confidence: 0.91,
          source_fact_id: "demo-f4",
          valid_from: "2026-12-10T08:00:00+02:00",
          valid_until: null,
        },
        {
          id: "demo-r4",
          subject_entity_id: "ent-nimbus",
          subject_name: "Nimbus",
          predicate: "depends_on",
          object_entity_id: "ent-vega",
          object_name: "Vega",
          polarity: "positive",
          confidence: 0.89,
          source_fact_id: "demo-f5",
          valid_from: "2026-12-11T10:00:00+02:00",
          valid_until: null,
        },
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
        proposed: 8,
        validated: 5,
        evidence_validated: 5,
        persisted: 4,
        unchanged: 1,
        rejected_evidence: 2,
        rejected_conflict: 1,
        superseded: 1,
        recalled_1_hop: 3,
        recalled_2_hop: 1,
      },
      relationship_statuses: {
        active: 4,
        superseded: 1,
        forgotten: 1,
      },
      truncated: false,
      relationships_truncated: false,
      duration_ms: 0.4,
    };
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
      "mode-badge", "scope-pill", "schema-pill", "refresh-meta",
      "auto-refresh-toggle", "refresh-btn", "demo-btn",
      "demo-banner", "exit-demo-btn", "error-banner", "error-title", "error-message",
      "truncation-banner", "truncation-message",
      "overview-kpis", "overview-meta-bar", "chart-statuses", "chart-types", "chart-domains",
      "chart-status-denom", "chart-type-denom", "chart-domain-denom",
      "browser-search", "browser-status", "browser-type", "browser-entity", "browser-domain",
      "browser-origin", "browser-verification", "browser-sort", "browser-reset",
      "browser-count", "browser-prev", "browser-page-info", "browser-next",
      "browser-list", "browser-detail",
      "graph-search", "graph-polarity", "graph-predicate", "graph-show-isolated",
      "graph-zoom-in", "graph-zoom-out", "graph-zoom-reset", "graph-summary",
      "graph-empty-banner", "graph-try-demo", "graph-svg", "graph-viewport",
      "graph-edges", "graph-nodes", "graph-inspector",
      "timeline-search", "timeline-action", "timeline-source", "timeline-reset",
      "timeline-count", "timeline-list",
      "diag-curator-host", "diag-rel-host", "diag-rel-status-host",
    ];
    for (const id of ids) {
      dom[id] = document.getElementById(id);
    }
    dom.tabButtons = Array.from(document.querySelectorAll(".tab-btn"));
    dom.tabPanels = {
      overview: document.getElementById("panel-overview"),
      browser: document.getElementById("panel-browser"),
      graph: document.getElementById("panel-graph"),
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

  function updateBannersAndHeader() {
    const snap = state.snapshot;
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

    if (snap && (snap.truncated || snap.relationships_truncated)) {
      const parts = [];
      if (snap.truncated) {
        parts.push("Η λίστα μνημών περικόπηκε στο ανώτατο όριο εγγραφών στιγμιότυπου.");
      }
      if (snap.relationships_truncated) {
        parts.push("Η λίστα ακμών γράφου περικόπηκε στο ανώτατο όριο στιγμιότυπου.");
      }
      dom["truncation-message"].textContent = parts.join(" ");
      dom["truncation-banner"].hidden = false;
    } else {
      dom["truncation-banner"].hidden = true;
    }

    if (snap) {
      dom["scope-pill"].textContent = snap.scope || "—";
      dom["schema-pill"].textContent = "Σχήμα v" + (snap.schema ?? "?");
      const refreshedStr = state.lastRefreshedAt ? formatDate(state.lastRefreshedAt.toISOString()) : formatDate(snap.as_of);
      const staleTag = (!state.demoMode && state.staleError) ? " • ανεπίκαιρο" : "";
      dom["refresh-meta"].textContent =
        "Τελευταία ανανέωση: " + refreshedStr + " (" + snap.duration_ms + " ms)" + staleTag;
    } else {
      dom["scope-pill"].textContent = "Χωρίς ενεργή σύνδεση";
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
        x: labelW,
        y: y + 4,
        width: barMaxW,
        height: 14,
        rx: 4,
        class: "chart-track",
      }));

      if (width > 0) {
        svg.appendChild(svgEl("rect", {
          x: labelW,
          y: y + 4,
          width,
          height: 14,
          rx: 4,
          class: row.barClass || "bar-default",
        }));
      }

      svg.appendChild(svgEl("text", {
        x: labelW + barMaxW + 8,
        y: y + 15,
        class: "chart-val",
      }, `${row.count} (${pct}%)`));
    });

    host.appendChild(svg);
  }

  function renderOverview() {
    const snap = state.snapshot;
    clearNode(dom["overview-kpis"]);
    clearNode(dom["overview-meta-bar"]);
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
      { key: "events", label: "Συμβάντα Ιστορικού", val: snap.events.length, sub: "Εξουσιοδοτημένο curator_log", cls: "kpi-accent" },
    ];
    if ((st.future || 0) > 0) {
      kpiSpecs.splice(4, 0, {
        key: "future",
        label: "Μελλοντικές (future)",
        val: st.future,
        sub: "valid_from στο μέλλον",
        cls: "kpi-accent",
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
      ["Σχήμα DB", "v" + snap.schema],
      ["Scope", snap.scope],
      ["Στιγμιότυπο (as_of)", formatDate(snap.as_of)],
      ["Διάρκεια ερωτήματος", snap.duration_ms + " ms"],
      ["Σύνολο καταστάσεων", String(totalAllStatuses)],
    ];
    for (const [label, value] of metaItems) {
      const pair = el("div", "meta-pair");
      pair.appendChild(el("strong", null, label + ":"));
      pair.appendChild(el("span", null, value));
      dom["overview-meta-bar"].appendChild(pair);
    }

    const statusOrder = ["active", "expired", "superseded", "archived", "future", "forgotten"];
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

  function populateSelectOptions(selectEl, values, allLabel, currentValue) {
    clearNode(selectEl);
    const optAll = el("option", null, allLabel);
    optAll.value = "all";
    selectEl.appendChild(optAll);
    for (const v of values) {
      const opt = el("option", null, v);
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
    const verifications = Array.from(new Set(facts.map((f) => f.verification_state).filter(Boolean))).sort();

    state.browserFilters.type = populateSelectOptions(dom["browser-type"], types, "Όλοι οι τύποι", state.browserFilters.type);
    state.browserFilters.entity = populateSelectOptions(dom["browser-entity"], entities, "Όλες οι οντότητες", state.browserFilters.entity);
    state.browserFilters.domain = populateSelectOptions(dom["browser-domain"], domains, "Όλα τα domains", state.browserFilters.domain);
    state.browserFilters.origin = populateSelectOptions(dom["browser-origin"], origins, "Όλες οι προελεύσεις", state.browserFilters.origin);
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
      if (f.status === "historical_only" && item.effective_status === "active") {
        return false;
      }
      if (!["all", "current_only", "historical_only"].includes(f.status) && item.effective_status !== f.status) {
        return false;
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
      search: "",
      status: "all",
      type: "all",
      entity: "all",
      domain: "all",
      origin: "all",
      verification: "all",
      sort: "updated_desc",
    };
    dom["browser-search"].value = "";
    dom["browser-status"].value = "all";
    dom["browser-sort"].value = "updated_desc";
    syncBrowserSelects();
    const list = filteredFacts();
    const idx = list.findIndex((x) => x.id === factId);
    state.browserPage = idx >= 0 ? Math.floor(idx / PAGE_SIZE) + 1 : 1;
    setActiveTab("browser");
    renderBrowser();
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
      ["Ισχύει από", formatDate(fact.valid_from), false],
      ["Ισχύει έως", fact.valid_until ? formatDate(fact.valid_until) : "Αόριστο", false],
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

    const facts = (state.snapshot && state.snapshot.facts) || [];
    const byId = currentFactMap();
    const predecessors = facts.filter((x) => x.superseded_by === fact.id);
    if (fact.superseded_by || predecessors.length) {
      const lineageBox = el("div", "sub-list");
      lineageBox.appendChild(el("h3", null, "Γενεαλογία Αντικατάστασης (Εξουσιοδοτημένη)"));
      if (fact.superseded_by && byId.has(fact.superseded_by)) {
        const nextFact = byId.get(fact.superseded_by);
        const btn = el("button", "link-btn", "Αντικαταστάθηκε από: rev " + nextFact.revision + " • " + nextFact.content.slice(0, 80));
        btn.type = "button";
        btn.addEventListener("click", () => jumpToFact(nextFact.id));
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

    if (!state.selectedFactId || !state.snapshot.facts.some((f) => f.id === state.selectedFactId)) {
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

  function buildGraphModel() {
    const snap = state.snapshot;
    if (!snap) {
      return { nodes: [], edges: [], predicates: [] };
    }
    const f = state.graphFilters;
    const q = foldGreek(f.search).trim();
    const activeFacts = snap.facts.filter((item) => item.effective_status === "active");
    const activeById = new Map(activeFacts.map((item) => [item.id, item]));

    const allPredicates = Array.from(new Set(snap.relations.map((r) => r.predicate).filter(Boolean))).sort();
    const filteredEdges = snap.relations.filter((edge) => {
      if (!activeById.has(edge.source_fact_id)) {
        return false;
      }
      if (f.polarity !== "all" && edge.polarity !== f.polarity) {
        return false;
      }
      if (f.predicate !== "all" && edge.predicate !== f.predicate) {
        return false;
      }
      if (q) {
        const hay = foldGreek([edge.subject_name, edge.predicate, edge.object_name].join(" "));
        if (!hay.includes(q)) {
          return false;
        }
      }
      return true;
    });

    const nodeMap = new Map();
    function ensureNode(id, name, connected) {
      const key = id || ("name:" + foldGreek(name));
      if (!nodeMap.has(key)) {
        nodeMap.set(key, {
          id: key,
          entityId: id || "",
          name: name || key,
          connected: Boolean(connected),
          currentFacts: [],
          edgeCount: 0,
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
      const entName = (fact.entity || "").trim();
      if (!entName) {
        continue;
      }
      const key = fact.entity_id || ("name:" + foldGreek(entName));
      if (!factsByEntityKey.has(key)) {
        factsByEntityKey.set(key, []);
      }
      factsByEntityKey.get(key).push(fact);
      if (f.showIsolated) {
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

    return { nodes, edges: filteredEdges, predicates: allPredicates, activeById };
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
        pos.set(n.id, {
          x: cx + rad * Math.cos(angle),
          y: cy + rad * Math.sin(angle),
        });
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
            let dx = pi.x - pj.x;
            let dy = pi.y - pj.y;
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
        pos.set(n.id, {
          x: x0 + col * colStep,
          y: startY + row * rowStep,
        });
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
        const pairs = [
          ["Υποκείμενο", edge.subject_name],
          ["Αντικείμενο", edge.object_name],
          ["Πολικότητα", edge.polarity],
          ["Ισχύς ακμής από", formatDate(edge.valid_from)],
          ["Ισχύς ακμής έως", edge.valid_until ? formatDate(edge.valid_until) : "Αόριστο"],
        ];
        for (const [k, v] of pairs) {
          const item = el("div", "kv-item");
          item.appendChild(el("div", "kv-label", k));
          item.appendChild(el("div", "kv-val", v));
          kv.appendChild(item);
        }
        pane.appendChild(kv);

        const sourceFact = model.activeById.get(edge.source_fact_id);
        const srcBox = el("div", "sub-list");
        srcBox.appendChild(el("h3", null, "Εξουσιοδοτημένη Τρέχουσα Πηγή"));
        if (sourceFact) {
          srcBox.appendChild(el("div", "detail-content-box", sourceFact.content));
          const btn = el("button", "link-btn", "Άνοιγμα στις Μνήμες (rev " + sourceFact.revision + ")");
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
        pane.appendChild(titleRow);

        pane.appendChild(el("div", "detail-content-box", node.name));

        const rels = model.edges.filter((e) => {
          const sk = e.subject_entity_id || ("name:" + foldGreek(e.subject_name));
          const ok = e.object_entity_id || ("name:" + foldGreek(e.object_name));
          return sk === node.id || ok === node.id;
        });
        if (rels.length) {
          const relBox = el("div", "sub-list");
          relBox.appendChild(el("h3", null, "Συνδέσεις (" + rels.length + ")"));
          for (const r of rels) {
            const btn = el("button", "link-btn", `${r.subject_name} —${r.predicate}→ ${r.object_name}` + (r.polarity === "negated" ? " [negated]" : ""));
            btn.type = "button";
            btn.addEventListener("click", () => {
              state.graphSelectedEdgeId = r.id;
              state.graphSelectedNode = null;
              renderGraph();
            });
            relBox.appendChild(btn);
          }
          pane.appendChild(relBox);
        }

        const factsBox = el("div", "sub-list");
        factsBox.appendChild(el("h3", null, "Εξουσιοδοτημένες Τρέχουσες Μνήμες"));
        if (!node.currentFacts.length) {
          factsBox.appendChild(el("div", "muted-note", "Δεν υπάρχουν άμεσα τρέχουσες μνήμες με αυτή την οντότητα ως κύριο entity (εμφανίζεται ως στόχος ακμής)."));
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

    pane.appendChild(el("div", "empty-state", "Κάντε κλικ σε έναν κόμβο ή μια ακμή του γράφου για να δείτε την εξουσιοδοτημένη τρέχουσα πηγή του."));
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
      dom["graph-predicate"],
      model.predicates,
      "Όλες οι σχέσεις",
      state.graphFilters.predicate
    );

    const hasZeroSnapshotEdges = snap.relations.length === 0;
    dom["graph-empty-banner"].hidden = !hasZeroSnapshotEdges;
    dom["graph-try-demo"].hidden = state.demoMode;
    dom["graph-summary"].textContent = `${model.nodes.length} οντότητες • ${model.edges.length} ρητές ακμές`;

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
      const nx = -uy;
      const ny = ux;
      const cx = (sx + ex) / 2 + nx * curveOffset;
      const cy = (sy + ey) / 2 + ny * curveOffset;
      const dPath = curveOffset === 0 ? `M ${sx.toFixed(1)} ${sy.toFixed(1)} L ${ex.toFixed(1)} ${ey.toFixed(1)}` : `M ${sx.toFixed(1)} ${sy.toFixed(1)} Q ${cx.toFixed(1)} ${cy.toFixed(1)} ${ex.toFixed(1)} ${ey.toFixed(1)}`;

      const isSelected = state.graphSelectedEdgeId === e.id;
      const g = svgEl("g", {
        class: "graph-edge-group " + (e.polarity === "negated" ? "edge-negated" : "edge-positive") + (isSelected ? " edge-selected" : ""),
        tabindex: "0",
        role: "button",
        "aria-label": `${e.subject_name} ${e.predicate} ${e.object_name} (${e.polarity})`,
      });

      const markerRef = isSelected ? "url(#arrow-sel)" : (e.polarity === "negated" ? "url(#arrow-neg)" : "url(#arrow-pos)");
      g.appendChild(svgEl("path", { d: dPath, class: "graph-edge-hit" }));
      g.appendChild(svgEl("path", { d: dPath, class: "graph-edge-line", "marker-end": markerRef }));

      const lx = (sx + 2 * cx + ex) / 4;
      const ly = (sy + 2 * cy + ey) / 4 - 4;
      const labelText = e.polarity === "negated" ? "NOT " + e.predicate : e.predicate;
      g.appendChild(svgEl("text", { x: lx.toFixed(1), y: ly.toFixed(1), class: "graph-edge-label" }, labelText));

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
      const g = svgEl("g", {
        class: "graph-node " + (node.connected ? "node-connected" : "node-isolated") + (isSelected ? " node-selected" : ""),
        transform: `translate(${p.x.toFixed(1)}, ${p.y.toFixed(1)})`,
        tabindex: "0",
        role: "button",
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
      row.appendChild(el("span", "muted-note", formatDate(ev.ts)));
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

  function renderDiagnostics() {
    const snap = state.snapshot;
    const curatorHost = dom["diag-curator-host"];
    const relHost = dom["diag-rel-host"];
    const relStatusHost = dom["diag-rel-status-host"];
    clearNode(curatorHost);
    clearNode(relHost);
    clearNode(relStatusHost);

    if (!snap) {
      return;
    }

    // 1. Ordinary curator metrics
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
        totalRuns,
        "Χωρίς δεδομένα."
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

    // 2. Relationship outcomes (explicit actual keys, no fabricated acceptance rate)
    const relOut = snap.relationship_outcomes || {};
    const relKeys = Object.keys(relOut).sort();
    if (!relKeys.length) {
      relHost.appendChild(el("div", "empty-state", "Δεν έχει καταγραφεί τηλεμετρία σχέσεων (relationship:*) ακόμα. Αυτό διακρίνεται από μηδενικές τιμές."));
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
        const grid = el("div", "rel-chip-grid");
        for (const k of present) {
          const item = el("div", "kv-item");
          item.appendChild(el("div", "kv-label mono", k));
          item.appendChild(el("div", "kv-val", String(relOut[k])));
          grid.appendChild(item);
        }
        section.appendChild(grid);
        wrap.appendChild(section);
      }

      renderGroup("Ροή Επικύρωσης & Αποθήκευσης", pipelineKeys);
      renderGroup("Απορρίψεις ανά Αιτία", rejectedKeys);
      renderGroup("Κύκλος Ζωής & Ανάκληση (1/2-hop)", lifecycleKeys);
      renderGroup("Λοιποί Μετρητές", otherKeys);

      const note = el("div", "muted-note", "Σημείωση: Το validated περιλαμβάνει και διατηρημένες ακμές split ή αξιόπιστες δομημένες εγγραφές· δεν ισοδυναμεί αναγκαστικά με persisted.");
      wrap.appendChild(note);
      relHost.appendChild(wrap);
    }

    // 3. Scoped relationship statuses
    const relSt = snap.relationship_statuses || {};
    const stEntries = Object.entries(relSt);
    if (!stEntries.length) {
      relStatusHost.appendChild(el("div", "empty-state", "Δεν υπάρχουν εξουσιοδοτημένες γραμμές στον πίνακα entity_relationships για αυτό το scope."));
    } else {
      const grid = el("div", "rel-chip-grid");
      for (const [k, v] of stEntries) {
        const item = el("div", "kv-item");
        item.appendChild(el("div", "kv-label", k === "forgotten" ? "forgotten (πλήθος μόνο)" : k));
        item.appendChild(el("div", "kv-val", String(v)));
        grid.appendChild(item);
      }
      relStatusHost.appendChild(grid);
    }
  }

  function renderAll() {
    updateBannersAndHeader();
    renderOverview();
    renderBrowser();
    renderGraph();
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
      state.authFailed = false;
      state.staleError = "";
      state.liveSnapshot = data;
      state.lastRefreshedAt = new Date();
      if (!state.demoMode) {
        state.snapshot = data;
        renderAll();
      }
    } catch (_) {
      state.staleError = "Αποτυχία σύνδεσης με τον τοπικό εξυπηρετητή Explorer.";
      updateBannersAndHeader();
    } finally {
      state.refreshInFlight = false;
      dom["refresh-btn"].disabled = false;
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
      state.graphSelectedNode = null;
      state.graphSelectedEdgeId = null;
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

    // Browser filters
    dom["browser-search"].addEventListener("input", () => {
      state.browserFilters.search = dom["browser-search"].value;
      state.browserPage = 1;
      renderBrowser();
    });
    for (const [id, key] of [
      ["browser-status", "status"],
      ["browser-type", "type"],
      ["browser-entity", "entity"],
      ["browser-domain", "domain"],
      ["browser-origin", "origin"],
      ["browser-verification", "verification"],
      ["browser-sort", "sort"],
    ]) {
      dom[id].addEventListener("change", () => {
        state.browserFilters[key] = dom[id].value;
        state.browserPage = 1;
        renderBrowser();
      });
    }
    dom["browser-reset"].addEventListener("click", () => {
      state.browserFilters = {
        search: "", status: "all", type: "all", entity: "all",
        domain: "all", origin: "all", verification: "all", sort: "updated_desc",
      };
      dom["browser-search"].value = "";
      dom["browser-status"].value = "all";
      dom["browser-sort"].value = "updated_desc";
      state.browserPage = 1;
      renderBrowser();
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
      state.graphPanOrigin = {
        x: ev.clientX,
        y: ev.clientY,
        tx: state.graphTransform.x,
        ty: state.graphTransform.y,
      };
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
    svg.addEventListener("pointercancel", () => {
      state.graphPanActive = false;
    });

    svg.addEventListener("keydown", (ev) => {
      if (ev.target !== svg) {
        return;
      }
      if (ev.key === "+" || ev.key === "=") {
        ev.preventDefault();
        zoomAroundCenter(1.2);
      } else if (ev.key === "-") {
        ev.preventDefault();
        zoomAroundCenter(1 / 1.2);
      } else if (ev.key === "0") {
        ev.preventDefault();
        resetGraphView();
      } else if (ev.key === "ArrowLeft") {
        ev.preventDefault();
        state.graphTransform.x += 30;
        applyGraphTransform();
      } else if (ev.key === "ArrowRight") {
        ev.preventDefault();
        state.graphTransform.x -= 30;
        applyGraphTransform();
      } else if (ev.key === "ArrowUp") {
        ev.preventDefault();
        state.graphTransform.y += 30;
        applyGraphTransform();
      } else if (ev.key === "ArrowDown") {
        ev.preventDefault();
        state.graphTransform.y -= 30;
        applyGraphTransform();
      }
    });

    // Timeline filters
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
