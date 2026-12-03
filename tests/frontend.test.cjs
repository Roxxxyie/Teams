// Dependency-free contract tests using a minimal DOM. No browser/build tool required.
const { test } = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const path = require('node:path');
const root = path.join(__dirname, '../internal/webapp/static');
const html = fs.readFileSync(path.join(root, 'index.html'), 'utf8');
const code = fs.readFileSync(path.join(root, 'app.js'), 'utf8');

class Element {
  constructor(tag = 'div') { this.tag = tag; this.children = []; this.value = ''; this.checked = false; this.hidden = false; this.files = []; }
  append(...items) { this.children.push(...items); }
  replaceChildren(...items) { this.children = items; }
  setAttribute(name, value) { this[name] = value; }
  reportValidity() { return true; }
  click() { if (this.onclick) return this.onclick(); }
  remove() {}
  set innerHTML(_) { throw Error('Unsafe HTML rendering'); }
}
function app(fetch = async () => { throw Error('Unexpected request'); }) {
  const elements = new Map([...html.matchAll(/\bid="([^"]+)"/g)].map(m => [m[1], new Element()]));
  const context = vm.createContext({
    document: { getElementById(id) { assert.ok(elements.has(id), `Missing HTML element ${id}`); return elements.get(id); }, createElement: tag => new Element(tag), body: new Element('body') },
    structuredClone, confirm: () => true, fetch, console, Blob,
    navigator: { clipboard: { writeText: async () => {} } },
    URL: { createObjectURL: () => 'blob:test', revokeObjectURL() {} }, setTimeout: fn => fn()
  });
  vm.runInContext(code, context);
  const run = script => vm.runInContext(script, context);
  run('setConfig(defaults)');
  return { run, elements, plain: script => JSON.parse(JSON.stringify(run(script))) };
}
function sampleResult() {
  return { status: 'OPTIMAL', message: 'done', elapsed_seconds: .01, seed: 0,
    teams: [{ id: 1, total: 100, experts: 1, novices: 1, members: [{ id: 'a', name: '=Evil', points: 75 }, { id: 'b', name: 'Bob', points: 25 }] }],
    metrics: { spread: 0, soft_violations: 0 }, rules_report: [{ id: 'private', type: 'apart', severity: 'soft', detail: 'secret', satisfied: false, penalty: 5 }] };
}

test('all fixed element references resolve; controls render example and rules', () => {
  const a = app();
  for (const match of code.matchAll(/\$\("([^"]+)"\)/g)) assert.ok(a.elements.has(match[1]), match[1]);
  a.elements.get('demo').click();
  assert.equal(a.run('state.participants.length'), 12);
  assert.equal(a.run('state.rules.length'), 1);
  a.elements.get('add-person').click();
  assert.equal(a.run('state.participants.length'), 13);
  assert.equal(a.run('new Set(state.participants.map(p=>p.id)).size'), 13);
  a.elements.get('add-rule').click();
  assert.equal(a.run('state.rules.length'), 2);
});

test('scenario round trip preserves selection, settings and rules', () => {
  const a = app(); a.elements.get('demo').click();
  a.run('state.participants[0].selected = false');
  const raw = a.plain('({schema_version:1,participants:state.participants,config:config(),rules:state.rules})');
  const parsed = a.plain(`validateScenario(${JSON.stringify(raw)})`);
  assert.equal(parsed.people[0].selected, false);
  assert.equal(parsed.c.mentorship, 'hard');
  assert.equal(parsed.rules[0].type, 'apart');
  assert.equal(a.run('requestSnapshot().participants.length'), 11);
  raw.participants[0].points = 101;
  assert.throws(() => a.run(`validateScenario(${JSON.stringify(raw)})`));
  assert.throws(() => a.run('validateScenario({schema_version:2})'));
});

test('default exports omit evaluations and private rules; CSV neutralizes formulas', () => {
  const a = app(); a.run(`state.result = ${JSON.stringify(sampleResult())}`);
  const exported = a.plain('publicJSON()');
  assert.equal(exported.teams[0].members[0].points, undefined);
  assert.equal(exported.teams[0].total, undefined);
  assert.equal(exported.rules_report, undefined);
  assert.equal(exported.metrics, undefined);
  assert.ok(!a.run('textResult()').includes('баллов'));
  assert.match(a.run('csvResult()'), /"'=Evil"/);
  for (const value of ['=X', '+X', '-X', '@X', '  =X', '\t=1']) assert.ok(a.run(`csvCell(${JSON.stringify(value)})`).startsWith('"\''));
  a.elements.get('include-points').checked = true;
  assert.equal(a.plain('publicJSON()').teams[0].members[0].points, 75);
  assert.match(a.run('textResult()'), /100 баллов/);
});

test('successful solve sends only selected people; changes and failure preserve stale result', async () => {
  let payload;
  const a = app(async (_path, request) => {
    payload = JSON.parse(request.body);
    return { ok: true, json: async () => sampleResult() };
  });
  a.run('state.participants = [{id:"a",name:"A",points:75,selected:true},{id:"b",name:"B",points:25,selected:false}]; setConfig({...defaults,team_count:1})');
  await a.run('solve()');
  assert.equal(payload.participants.length, 1);
  assert.equal('selected' in payload.participants[0], false);
  assert.equal(a.elements.get('stale').hidden, true);
  a.run('changed()');
  assert.equal(a.elements.get('stale').hidden, false);
  a.run('fetch = async () => ({ok:true,json:async()=>({status:"INFEASIBLE",message:"conflict",conflicts:["rule-1"]})})');
  await a.run('solve()');
  assert.equal(a.run('state.result.status'), 'OPTIMAL');
  assert.match(a.elements.get('notice').textContent, /INFEASIBLE/);
});

test('changes during in-flight calculation mark the arriving result stale', async () => {
  let finish;
  const a = app(() => new Promise(resolve => { finish = resolve; }));
  a.run('state.participants = [{id:"a",name:"A",points:75,selected:true}];setConfig({...defaults,team_count:1})');
  const pending = a.run('solve()');
  a.run('changed()');
  finish({ ok: true, json: async () => sampleResult() });
  await pending;
  assert.equal(a.elements.get('stale').hidden, false);
  assert.equal(a.run('state.busy'), false);
});

test('timezones default to MSK+4 and survive scenarios, requests and exports', () => {
  const a = app(); a.elements.get('demo').click();
  assert.equal(a.run('state.participants[0].timezone'), 4);
  assert.equal(a.plain('validatePeople([{id:"old",name:"Old",points:50}])')[0].timezone, 4);
  a.run('state.participants[0].timezone = 0; setConfig({...defaults,timezone_mode:"same",timezone_severity:"soft",timezone_weight:11})');
  const raw = a.plain('({schema_version:1,participants:state.participants,config:config(),rules:state.rules})');
  const parsed = a.plain(`validateScenario(${JSON.stringify(raw)})`);
  assert.equal(parsed.people[0].timezone, 0);
  assert.equal(parsed.c.timezone_mode, 'same');
  assert.equal(parsed.c.timezone_weight, 11);
  assert.equal(a.plain('requestSnapshot()').participants[0].timezone, 0);
  assert.equal(a.elements.get('timezone-weight-field').hidden, false);
  const r = sampleResult(); r.teams[0].members[0].timezone = 0;
  a.run(`state.result = ${JSON.stringify(r)}`);
  assert.equal(a.plain('publicJSON()').teams[0].members[0].timezone, 0);
  assert.match(a.run('textResult()'), /МСК\+0/);
  assert.match(a.run('csvResult()'), /"timezone"/);
  assert.throws(() => a.run('validatePeople([{id:"bad",name:"Bad",points:50,timezone:null}])'));
  raw.config.timezone_weight = 0;
  assert.throws(() => a.run(`validateScenario(${JSON.stringify(raw)})`));
});
