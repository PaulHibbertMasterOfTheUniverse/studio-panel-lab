'use strict';
const assert = require('node:assert/strict');
const {createHash} = require('node:crypto');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const read = file => fs.readFileSync(path.join(__dirname, '..', file), 'utf8');
const source = read('lambda/index.js');
const model = JSON.parse(read('skill-package/interactionModels/custom/en-GB.json')).interactionModel.languageModel;
const name = 'PanelLightPercentIntent';
const intent = model.intents.find(item => item.name === name);
assert(intent, 'The UK model must route short brightness phrases');
assert.deepEqual(Object.fromEntries(intent.slots.map(slot => [slot.name, slot.type])),
  {LightName:'PANEL_LIGHT_NAME', Level:'AMAZON.NUMBER'});
assert(model.types.find(type => type.name === 'PANEL_LIGHT_NAME')?.values.some(item => item.name.value === 'desk lamp'));
for (const phrase of ['{LightName} {Level} percent', '{LightName} to {Level} percent', '{LightName} at {Level} percent']) {
  assert(intent.samples.includes(phrase), phrase);
}

function short(light, level) {
  // Alexa may offer an unrelated sample name. Keep the literal spoken label.
  const resolutions = {resolutionsPerAuthority:[{status:{code:'ER_SUCCESS_MATCH'},
    values:[{value:{name:'another lamp'}}]}]};
  return {name, slots:{LightName:{value:light, resolutions}, Level:{value:level}}};
}
const query = id => '?device=' + createHash('sha256').update(id).digest('hex');
async function run(request, {id='first-show', user='owner', failRender=false, page=0, cold=false}={}) {
  const calls = [];
  const layout = {controls:[], scripts:[], quick_actions:[], pages:[1,2,3]};
  const ctx = vm.createContext({require, process:{env:{}}, exports:{}, console, URL, Buffer, setTimeout, clearTimeout,
    bridge:async (route, data) => {
      if (data === undefined && route === '/api/display/lab' + query(id)) return {layout};
      if (data === undefined && route.startsWith('/api/camera/')) return {};
      calls.push([route, data && JSON.parse(JSON.stringify(data))]);
      return {queued:true, provider:'home_assistant', chime:false};
    }});
  vm.runInContext(source, ctx);
  vm.runInContext(`loadConnection=async()=>{};
    Object.assign(config,{owner:'owner', base:'https://example.org', token:'test-key', bridge:true});
    ha=bridge;`, ctx);
  if (failRender) vm.runInContext("view=()=>{throw Error('Render failed')}", ctx);
  const panel = cold ? undefined : {page, startedAt:Date.now(), levels:[], library:[], deviceQuery:query('old-show'), layout};
  const result = await ctx.exports.handler({
    request:{type:'IntentRequest', intent:request},
    session:{attributes:{panel}},
    context:{System:{user:{userId:user}, device:{deviceId:id, supportedInterfaces:{'Alexa.Presentation.APL':{}}}}}
  });
  return {calls, result};
}

(async () => {
  for (const [level, percent] of [['20',20], ['twenty',20], ['twenty-one',21], ['ninety nine',99],
    ['0',0], ['zero',0], ['100',100], ['one hundred',100]]) {
    const page = level === 'twenty' ? 1 : 0;
    const id = page ? 'second-show' : 'first-show';
    const {calls, result} = await run(short('desk lamp', level), {id, page, cold:level === 'ninety nine'});
    assert.deepEqual(calls, [['/api/voice/smart_home' + query(id), {verb:'dim', target:'desk lamp to ' + percent + ' percent'}]], level);
    assert.equal(result.sessionAttributes.panel.page, page);
    assert.equal(result.sessionAttributes.panel.deviceQuery, query(id));
    assert.notEqual(result.response.shouldEndSession, true);
    const [render] = result.response.directives;
    assert.equal(render.type, 'Alexa.Presentation.APL.RenderDocument');
    assert.equal(render.token, 'studio-panel-lab');
    assert(render.document.handleTick.some(tick => tick.minimumDelay === 3000));
  }
  for (const level of [undefined, null, '', '  ', '20.5', 'twenty point five', '-1', '101', 'one hundred one',
    '20 trailing', '1e1', 'twenty ten', {}, ['20']]) {
    assert.deepEqual((await run(short('desk lamp', level))).calls, [], String(level));
  }
  for (const light of [undefined, null, '', '   ', 'x'.repeat(161), {}, ['desk lamp'], '20',
    'desk lamp\n', 'desk lamp and then unlock', 'volume', 'turn on desk lamp', 'desk lamp; play music']) {
    assert.deepEqual((await run(short(light, '20'))).calls, [], String(light));
  }
  for (const slots of [undefined, {}, {LightName:{value:'desk lamp'}}, {Level:{value:'20'}}]) {
    assert.deepEqual((await run({name, slots})).calls, []);
  }
  const valid = short('desk lamp', '20');
  assert.deepEqual((await run(valid, {user:'guest'})).calls, []);
  assert.deepEqual((await run(valid, {id:''})).calls, []);
  const failed = await run(valid, {failRender:true});
  assert.deepEqual(failed.calls, [['/api/voice/smart_home' + query('first-show'), {verb:'dim', target:'desk lamp to 20 percent'}]]);
  assert.notEqual(failed.result.response.shouldEndSession, true);
  assert.equal(failed.result.sessionAttributes.panel.page, 0);
  for (const [original, value, verb, target] of [
    ['SetPanelBrightnessIntent', 'desk lamp to 20 percent', 'set', 'desk lamp to 20 percent'],
    ['DimPanelDeviceIntent', 'desk lamp', 'dim', 'desk lamp'],
    ['TurnPanelDeviceOnIntent', 'desk lamp', 'turn on', 'desk lamp']
  ]) {
    assert(model.intents.some(item => item.name === original));
    const {calls} = await run({name:original, slots:{DeviceQuery:{value}}});
    assert.deepEqual(calls, [['/api/voice/smart_home' + query('first-show'), {verb, target}]]);
  }
  console.log('Passed short brightness routing, input safety, display retention and existing light commands.');
})().catch(error => { console.error(error); process.exitCode = 1; });
