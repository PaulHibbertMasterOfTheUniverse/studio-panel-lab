'use strict';
// Exercise the full voice handler without sending network requests or changing devices.
const assert = require('node:assert/strict');
const {createHash} = require('node:crypto');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const ctx = vm.createContext({
  exports: {}, require, process: {env: {}}, URL, Buffer, setTimeout, clearTimeout,
  console: {...console, warn() {}}
});
vm.runInContext(fs.readFileSync(path.join(__dirname, '../lambda/index.js'), 'utf8'), ctx);
vm.runInContext(`
  Object.assign(config, {owner: 'test-user', base: 'https://example.org', token: 'test-key',
    bridge: true, spotify: 'media_player.test_spotify'});
  ha = (...args) => bridge(...args);
`, ctx);

const cases = [
  {
    kind: 'smart_home', name: 'TurnPanelDeviceOnIntent', slot: 'desk lamp',
    path: '/api/services/light/turn_on', body: {entity_id: 'light.test'},
    touch: ['light', 0, 50]
  },
  {
    kind: 'music', name: 'ResumePanelMusicIntent',
    path: '/api/services/spotifyplus/player_transfer_playback',
    body: {entity_id: 'media_player.test_spotify', device_id: 'Test speaker', play: true},
    touch: ['transport', 'media_play_pause', false]
  }
];

async function run(test, {enabled = true, result = {}, fail = false, touch = false} = {}) {
  const deviceId = 'show-' + test.kind;
  const query = '?device=' + createHash('sha256').update(deviceId).digest('hex');
  const layout = {pages:[1, 2, 3], controls:[{entity_id:'light.test', label:'Desk lamp'}],
    quick_actions:[], scripts:[]};
  const playbackTargets = {spotify:'Test speaker'};
  const calls = [];
  ctx.bridge = async (route, data) => {
    if (route === '/api/voice/smart_home' + query) {
      // A disabled relay falls back to the exact dashboard device.
      throw Object.assign(Error('Relay disabled'), {status:403});
    }
    if (route === '/api/display/lab' + query) {
      return {layout, playback_targets:playbackTargets,
        voice_device_chime:enabled, voice_music_chime:enabled};
    }
    if (route.startsWith('/api/services/')) {
      calls.push({route, body: JSON.parse(JSON.stringify(data))});
      if (fail) throw Object.assign(Error('Action failed'), {status:502});
    }
    return result;
  };
  const request = touch
    ? {type:'Alexa.Presentation.APL.UserEvent', token:'studio-panel-lab', arguments:test.touch}
    : {type:'IntentRequest', intent:{name:test.name,
        slots:test.slot ? {DeviceQuery:{value:test.slot}} : {}}};
  const panel = {page:0, startedAt:1, levels:[20], layout, playbackTargets, library:[]};
  const reply = await ctx.exports.handler({request, session:{attributes:{panel}},
    context:{System:{user:{userId:'test-user'}, device:{deviceId,
      supportedInterfaces:{'Alexa.Presentation.APL':{}}}}}});
  assert.equal(calls.length, 1, 'A command must never be retried for an acknowledgement');
  assert.equal(calls[0].route, test.path + query + (touch ? '' : '&voice_chime=' + test.kind));
  if (!touch) assert.deepEqual(calls[0].body, test.body);
  assert.equal(reply.sessionAttributes.panel.page, 0);
  assert.notEqual(reply.response.shouldEndSession, true);
  assert.equal(reply.response.directives[0].token, 'studio-panel-lab');
  return reply.response.outputSpeech;
}

(async () => {
  for (const test of cases) {
    assert.equal(await run(test, {result:{chime:false}}), undefined, 'HA sent the tone');
    assert.equal(await run(test, {enabled:false, result:{chime:false}}), undefined);
    for (const result of [{chime:true}, {}]) {
      const speech = await run(test, {result});
      assert.equal(speech.type, 'SSML');
      assert.equal(speech.ssml.match(/<audio /g).length, 1);
      assert.equal(await run(test, {enabled:false, result}), undefined);
    }
    assert.equal((await run(test, {fail:true})).type, 'PlainText');
    assert.equal(await run(test, {touch:true}), undefined);
  }
  console.log('Passed voice-only chime handoff, legacy fallback, errors and touch isolation.');
})().catch(error => {console.error(error); process.exitCode = 1;});
