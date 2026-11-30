import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import vm from 'node:vm';

function harness(script) {
  const elements = [];
  function element() {
    const el = {innerHTML: '', textContent: '', value: '', style: {}, dataset: {},
      classList: {add() {}, remove() {}, toggle() {}}, addEventListener() {},
      appendChild(child) {this.children.push(child);}, children: []};
    elements.push(el);
    return el;
  }
  const ids = new Map();
  const context = vm.createContext({document: {
    getElementById(id) {if (!ids.has(id)) ids.set(id, element()); return ids.get(id);},
    createElement: element, querySelectorAll: () => [], addEventListener() {},
  }, AbortController, clearTimeout() {}, setInterval() {}, setTimeout() {}, fetch: () => new Promise(() => {})});
  vm.runInContext(fs.readFileSync('static/js/safe-html.js', 'utf8'), context);
  vm.runInContext(fs.readFileSync('static/js/' + script, 'utf8'), context);
  return {context, elements};
}

for (const script of ['app_retro.js']) {
  test(`${script}: unavailable service is labelled UNKNOWN`, () => {
    const {context, elements} = harness(script);
    vm.runInContext(`renderServices({services: [{name: 'Example', active: null, active_text: 'unknown'}]})`, context);
    const html = elements.map(el => el.innerHTML).join('\n');
    assert.match(html, /UNKNOWN/);
    assert.doesNotMatch(html, /OFFLINE|FAILED/);
  });
  test(`${script}: hostile telemetry is escaped at every rendered HTML sink`, () => {
    const {context, elements} = harness(script);
    context.evil = '<img src=x onerror="attack()">';
    vm.runInContext(`
      renderServices({services: [{name: evil, description: evil, active: false, active_text: evil, port: evil, since: evil, since_short: evil}]});
      renderCooling({fans: [{label: evil, rpm: evil}], led: {}});
      renderStorage({root: {}, btrfs: {}, devices: [{name: evil, model: evil, size: evil, smart_health: evil, temperature_c: evil}]});
      renderAlerts({alerts: [{source: evil, message: evil, level: evil}], history: [{timestamp: evil, message: evil}]});
      renderDiagnostics({kind: 'preflight', checks: [{id: 'test', label: evil, status: evil, message: evil, next_step: evil}]});
      renderReadIssues([{_diagnostics: [{id: 'test', label: evil, status: evil, message: evil, next_step: evil}]}]);
    `, context);
    const html = elements.map(el => el.innerHTML).join('\n');
    assert.ok(html.includes('&lt;'));
    assert.doesNotMatch(html, /<img/i);
  });
}

test('diagnostics distinguish prerequisites from read outcomes and deduplicate reports', () => {
  const {context} = harness('app_retro.js');
  vm.runInContext(`
    renderDiagnostics({kind:'preflight', checks:[]});
    const issue = {id:'smart', label:'SMART', status:'missing_tool', message:'Unavailable', next_step:'Check dependency'};
    renderReadIssues([{_diagnostics:[issue]}, {_diagnostics:[issue]}]);
  `, context);
  assert.match(vm.runInContext("document.getElementById('diagnosticsStatus').textContent", context), /do not prove/);
  assert.match(vm.runInContext("document.getElementById('readIssuesStatus').textContent", context), /1 distinct/);
  assert.match(vm.runInContext("document.getElementById('readIssues').children[0].innerHTML", context), /MISSING TOOL/);
  vm.runInContext('renderDiagnostics(null); renderReadIssues([{}]);', context);
  assert.match(vm.runInContext("document.getElementById('diagnosticsStatus').textContent", context), /unavailable/);
  assert.match(vm.runInContext("document.getElementById('readIssuesStatus').textContent", context), /not a hardware health assessment/);
});

for (const script of ['app_retro.js']) {
  test(`${script}: RAID membership is independent of a successful BTRFS scrub`, () => {
    const {context} = harness(script);
    for (const [mdraid, expected] of [
      [undefined, 'UNKNOWN'], [{available: false, arrays: []}, 'UNKNOWN'],
      [{available: true, arrays: []}, 'UNKNOWN'],
      [{available: true, arrays: [{status: 'degraded', healthy: false}]}, 'DEGRADED'],
      [{available: true, arrays: [{status: 'busy', healthy: null}]}, 'BUSY'],
      [{available: true, arrays: [{status: 'ok', healthy: true}]}, 'MEMBERS PRESENT'],
      [{available: true, arrays: [{status: 'ok', healthy: true}, {status: 'unknown', healthy: null}]}, 'UNKNOWN'],
    ]) {
      context.storage = {root: {}, devices: [], btrfs: {healthy: true}, mdraid};
      vm.runInContext('renderStorage(storage)', context);
      assert.equal(vm.runInContext("document.getElementById('raidStatus').textContent", context), expected);
    }
  });
}

 test('malformed optional diagnostics do not throw or prevent telemetry rendering', () => {
  const {context} = harness('app_retro.js');
  vm.runInContext(`
    renderDiagnostics({kind:'preflight', checks:[null]});
    renderReadIssues([{_diagnostics: 'wrong'}, {_diagnostics:[null, {}]}]);
    renderServices({services:[]});
  `, context);
  assert.match(vm.runInContext("document.getElementById('diagnosticsStatus').textContent", context), /checks unavailable/);
  assert.match(vm.runInContext("document.getElementById('readIssuesStatus').textContent", context), /Some read explanations are unavailable/);
});


test('slow sections do not block others; requests do not overlap and failures preserve timestamps', async () => {
  const {context} = harness('app_retro.js');
  const requests = [];
  context.fetch = url => new Promise((resolve, reject) => requests.push({url, resolve, reject}));
  const slow = vm.runInContext("refreshSection('overview', renderOverview)", context);
  const fast = vm.runInContext("refreshSection('services', renderServices)", context);
  await vm.runInContext("refreshSection('overview', renderOverview)", context);
  assert.equal(requests.filter(r => r.url === '/api/overview').length, 1);
  requests[1].resolve({ok:true, json:async()=>({services:[]})});
  await fast;
  assert.equal(vm.runInContext('sectionReads.overview.pending', context), true);
  const timestamp = vm.runInContext('sectionReads.services.lastSuccess', context);
  assert.ok(timestamp);
  const failed = vm.runInContext("refreshSection('services', renderServices)", context);
  requests[2].reject(new Error('Synthetic unavailable'));
  await failed;
  assert.equal(vm.runInContext('sectionReads.services.lastSuccess', context), timestamp);
  assert.match(vm.runInContext("document.getElementById('freshness-services').textContent", context), /STALE/);
  assert.equal(vm.runInContext('sectionReads.services.payload.services.length', context), 0);
  requests[0].reject(new Error('Synthetic timeout'));
  await slow;
  assert.equal(vm.runInContext('sectionReads.overview.pending', context), false);
  const recovery = vm.runInContext("refreshSection('services', renderServices)", context);
  requests[3].resolve({ok:true,json:async()=>({services:[]})});
  await recovery;
  assert.equal(vm.runInContext('sectionReads.services.failed', context), false);
  assert.doesNotMatch(vm.runInContext("document.getElementById('freshness-services').textContent", context), /STALE/);
});
