const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");

const source = fs.readFileSync(path.join(__dirname, "../static/app.js"), "utf8");
const extract = (start, end) => source.slice(source.indexOf(start), source.indexOf(end, source.indexOf(start)));

test("refresh reconciles existing activity even with no new UIDs", async () => {
  const state = {
    token: "synthetic", baselineLoaded: false, demoMode: false,
    activeTab: "activity", activitySubTab: "feed", seenActivityUids: new Set(),
    newActivityUids: new Set(), actFilters: {channel:"all", search:""},
  };
  const host = {rows: [], appendChild(row) {this.rows.push(row);}};
  const dom = {"refresh-btn": {}, "act-list": host, "act-count": {}, "act-channel": {}};
  let incoming;
  const context = vm.createContext({
    state, dom, Date, Set,
    fetch: async () => ({status:200, ok:true, json:async () => ({live_activity:incoming})}),
    updateConnectionPill() {}, updateBannersAndHeader() {},
    clearNode(h) {h.rows=[];}, populateSelectOptions(_el,_opts,_label,value) {return value;},
    foldGreek(s) {return s;}, activityItemMatchesFilters() {return true;},
    buildActivityRow(item, isNew) {return {uid:item.uid, summary:item.summary, isNew};},
    el(_tag,_cls,text) {return {text};},
  });
  vm.runInContext(
    extract("  function renderActivityFeed()", "  function renderRecallInspector()") +
    "\nfunction renderAll() { renderActivityFeed(); }\n" +
    extract("  async function fetchLiveSnapshot()", "  function schedulePolling()"), context);
  incoming = [{uid:"a",summary:"old secret"},{uid:"b",summary:"original"}];
  await context.fetchLiveSnapshot();
  assert.equal(host.rows.length,2);
  incoming = [{uid:"b",summary:"edited"}];
  await context.fetchLiveSnapshot();
  assert.equal(host.rows.length,1);
  assert.equal(host.rows[0].uid,"b");
  assert.equal(host.rows[0].summary,"edited");
  incoming = [{uid:"c",summary:"new"},{uid:"b",summary:"edited"}];
  await context.fetchLiveSnapshot();
  assert.equal(host.rows.length,2);
  assert.equal(host.rows[0].isNew,true);
  incoming = [{uid:"b",summary:"edited"}];
  await context.fetchLiveSnapshot();
  assert.equal(host.rows.length,1);
  assert.equal(state.newActivityUids.size,0);
});

