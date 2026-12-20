'use strict';
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
let Manager;
vm.runInNewContext(fs.readFileSync('frontend/manager.js', 'utf8'), {
  HTMLElement: class {}, customElements: {get: () => false, define: (_, cls) => { Manager = cls; }}
});
const sensor = 'sensor.studio_panel_lab_display';
const first = 'a'.repeat(64), second = 'b'.repeat(64);
const echo = 'media_player.first_show', other = 'media_player.second_show';
const report = (fingerprint, registered_echo = null) => ({state:'foreground', attributes:{device_fingerprint:fingerprint, registered_echo, page:0}});
function card(states) {
  const view = Object.create(Manager.prototype);
  Object.assign(view, {home:{states}, defaultEcho:echo, recovery:{}, selection:{}, pending:false,
    shadowRoot:{querySelector:()=>null, activeElement:null, innerHTML:''}});
  view.render();
  return view;
}
function options(view) {
  const select = view.shadowRoot.innerHTML.match(/<select name="fingerprint"[^>]*>([\s\S]*?)<\/select>/)[1];
  return [...select.matchAll(/<option value="([a-f0-9]{64})"/g)].map(m=>m[1]);
}
(async () => {
  // Exact reported failure: main and discovery sensors share an unbound ID.
  const states = {[sensor]:report(first), [sensor+'_'+first]:report(first)};
  const view = card(states);
  assert.deepEqual(options(view), [first]);
  assert.doesNotMatch(view.shadowRoot.innerHTML, /data-action="register" disabled/);
  let calls = [];
  view.home.callService = async (...args) => calls.push(args);
  view.selection = {echo, fingerprint:first};
  await view.perform('register');
  assert.deepEqual(JSON.parse(JSON.stringify(calls)), [['studio_panel_lab','register_display',{echo_show:echo,fingerprint:first}]]);
  assert.equal(view.selection.fingerprint, '');
  // A fresh bound report hides stale discovery for the registered first Show.
  states[sensor] = report(first, echo); view.render();
  assert.deepEqual(options(view), []);
  // Further Shows remain discoverable without reoffering registered IDs.
  states[sensor+'_'+second] = report(second); view.render();
  assert.deepEqual(options(view), [second]);
  states[sensor+'_second_show'] = report(second, other); view.render();
  assert.deepEqual(options(view), []);
  assert.deepEqual(options(card({})), []);
  assert.deepEqual(options(card({[sensor]:report(null),[sensor+'_'+first]:report(first)})), [first]);
  // Older sensors without a binding marker must not silently suppress enrolment.
  const old = report(first); delete old.attributes.registered_echo;
  assert.deepEqual(options(card({[sensor]:old,[sensor+'_'+first]:report(first)})), [first]);
  const failed = card({[sensor+'_'+first]:report(first)});
  failed.selection = {echo, fingerprint:first};
  failed.home.callService = async () => {throw new Error('Register default Echo first');};
  await failed.perform('register');
  assert.equal(failed.selection.fingerprint, first);
  assert.match(failed.message, /default Echo/);
  assert.equal(failed.pending, false);
  console.log('First-Echo enrolment, service submission, stale discovery, multiple Shows and errors PASS');
})().catch(error => {console.error(error); process.exitCode=1;});
