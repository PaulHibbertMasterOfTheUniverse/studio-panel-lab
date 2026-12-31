'use strict';
const assert = require('node:assert/strict');
const vm = require('node:vm');
const fs = require('node:fs');
const { createHash } = require('node:crypto');
const path = require('node:path');
const source = fs.readFileSync(path.join(__dirname, '../lambda/index.js'), 'utf8');
const hash = s => createHash('sha256').update(s).digest('hex');
const ctx = vm.createContext({require, process:{env:{}}, exports:{}, console, URL, Buffer, setTimeout, clearTimeout});
vm.runInContext(source, ctx);
vm.runInContext(`
  Object.assign(config, {ownerFingerprint:'${hash('owner')}',base:'https://example.org',token:'fixture',bridge:true});
  ha=async (...args)=>bridge(...args);
  syncSpeaker=async()=>{};
`, ctx);
let sequence = 0, calls = [], outcome, timed = 'none', timerCalls = 0;
ctx.bridge = async (url, data) => {
  calls.push([url,data]);
  if (url.startsWith('/api/voice/alert?')) {
    if (outcome instanceof Error) throw outcome;
    return outcome;
  }
  if (url.startsWith('/api/display/lab')) return {layout:{pages:[1,2], controls:[], scripts:[]}};
  if (url.startsWith('/api/voice/music?')) return {queued:true,chime:false};
  if (url.startsWith('/api/voice/smart_home?')) return {queued:true,chime:false};
  return {};
};
ctx.timer = async () => {timerCalls++; return timed;};
vm.runInContext('stopRingingPanelTimer=async()=>timer()', ctx);
function envelope(name='AMAZON.StopIntent', value, deviceId='one') {
  return {request:{type:'IntentRequest', requestId:'request-' + (++sequence),
    intent:{name, slots:value ? {DeviceQuery:{value}} : {}}},
    context:{System:{user:{userId:'owner'}, device:{deviceId,supportedInterfaces:{'Alexa.Presentation.APL':{}}}}},
    session:{attributes:{panel:{page:0, levels:[], deviceQuery:'?device=stale', layout:{pages:[1,2],controls:[],scripts:[]}}}}};
}
const quietExit = reply => assert.deepEqual(JSON.parse(JSON.stringify(reply)), {version:'1.0', response:{shouldEndSession:true}});
const send = e => {calls=[];timerCalls=0;return ctx.exports.handler(e);};
(async () => {
  for(const device of ['one','two']){
    for(const [value, type] of [[null,'auto'], ['the alarm','alarm'], ['My   ringing alarm please','alarm'], ['timer','timer']]){
      const e=envelope(value ? 'StopPanelDeviceIntent' : 'AMAZON.StopIntent',value,device);
      e.session={attributes:{}};
      outcome={handled:true};
      quietExit(await send(e));
      assert.equal(timerCalls, type==='alarm' ? 0 : 1);
      assert.deepEqual(JSON.parse(JSON.stringify(calls)),[['/api/voice/alert?device='+hash(device),{stop:type}]]);
      quietExit(await send(e));
      assert.equal(calls.length,0);
    }
  }
  const camera=envelope();
  Object.assign(camera.session.attributes.panel,{cameraPlay:true,page:4});
  quietExit(await send(camera));
  assert.equal(calls.length,1);
  outcome={handled:false};
  camera.request.requestId='close';
  const closed=await send(camera);
  assert.equal(closed.sessionAttributes.panel.cameraPlay,false);
  assert.equal(closed.sessionAttributes.panel.page,0);
  assert.ok(!calls.some(([url])=>url.startsWith('/api/voice/music')));
  await send(envelope());
  assert.equal(calls.filter(([url])=>url.startsWith('/api/voice/music')).length,1);
  const missing=await send(envelope('StopPanelDeviceIntent','alarm'));
  assert.match(missing.response.outputSpeech.text,/could not confirm/i);
  assert.equal(calls.length,1);
  for(const result of [null,{},new Error('timeout'),Object.assign(new Error(),{status:403})]){
    outcome=result;
    quietExit(await send(envelope()));
    assert.equal(calls.length,1,'uncertain response cannot affect music');
  }
  for(const result of ['dismissed','uncertain']){
    timed=result;
    const e=envelope();
    quietExit(await send(e));
    assert.equal(calls.length,0);
    timed='none';
    quietExit(await send(e));
    assert.equal(timerCalls,0);
    assert.equal(calls.length,0);
  }
  for(const e of [envelope(),envelope('AMAZON.StopIntent',null,'')]){
    if(e.context.System.device.deviceId)e.context.System.user.userId='someone-else';
    quietExit(await send(e));
    assert.equal(calls.length+timerCalls,0);
  }
  for(const e of [envelope('StopPanelMusicIntent'),envelope('StopPanelDeviceIntent','blinds'),
    envelope('StopPanelDeviceIntent','security alarm'),envelope('AMAZON.CancelIntent')]){
    await send(e);
    assert.equal(timerCalls,0);
    assert.ok(!calls.some(([url])=>url.startsWith('/api/voice/alert')));
  }
  console.log('Passed same-Show alert priority, voice routing, no duplicate commands, camera exit and music fallback.');
})().catch(error=>{console.error(error);process.exitCode=1;});
