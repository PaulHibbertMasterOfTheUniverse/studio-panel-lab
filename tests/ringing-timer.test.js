'use strict';
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const {EventEmitter} = require('node:events');
const source = fs.readFileSync(require('node:path').join(__dirname, '../lambda/index.js'), 'utf8');
const origin = 'https://api.eu.amazonalexa.com';
const show = {user:{userId:'owner'}, device:{deviceId:'show'}, apiEndpoint:origin, apiAccessToken:'fixture'};
const now = Date.parse('2026-03-03T12:00:00Z');
const ringing = {id:'timer.id.1', status:'ON', triggerTime:'2026-03-03T11:59:58.128Z'};
const later = {...ringing, triggerTime:'2026-03-03T12:05:00Z'};
const path = origin + '/v1/alerts/timers/' + ringing.id;

function fixture(...replies) {
  const calls = [];
  class Clock extends Date { static now() { return now; } }
  const https = {request(url, options, callback) {
    calls.push([options.method, url, options.headers.Authorization]);
    const req = new EventEmitter();
    req.destroy = error => { req.emit('error', error); req.emit('close'); };
    req.setTimeout = () => {};
    req.end = () => queueMicrotask(() => {
      const next = replies.shift();
      if (next === 'timeout') return;
      if (next === 'error') return req.destroy(new Error('offline'));
      const [statusCode, body] = next || [500];
      const response = Object.assign(new EventEmitter(), {statusCode, setEncoding() {}});
      callback(response);
      if (body !== undefined) response.emit('data', typeof body === 'string' ? body : JSON.stringify(body));
      response.emit('end');
      req.emit('close');
    });
    return req;
  }};
  const ctx = vm.createContext({require:name => name === 'https' ? https : require(name),
    process:{env:{}}, exports:{}, console, URL, Buffer, Date:Clock, clearTimeout,
    setTimeout:fn => setTimeout(fn, 10)});
  vm.runInContext(source, ctx);
  return {calls, remember:ctx.rememberPanelTimer, stop:ctx.stopRingingPanelTimer, create:ctx.panelTimer};
}

(async () => {
  const api = fixture([200, ringing], [200, ringing], [200]);
  await api.create({intent:{slots:{Duration:{value:'PT10S'}}}}, show);
  for (const other of [{user:{userId:'guest'}}, {device:{deviceId:'other'}}, {device:{}}, {user:{}}]) {
    assert.equal(await api.stop({...show, ...other}), 'none');
  }
  for (const blocked of [{apiAccessToken:''}, {apiEndpoint:origin+'.invalid'}, {apiEndpoint:'https://api.amazonalexa.com'}]) {
    assert.equal(await api.stop({...show, ...blocked}), 'uncertain');
  }
  // A later skill session provides a fresh token. Concurrent Stops share one cancellation.
  const session = {...show, apiAccessToken:'new-token'};
  assert.deepEqual(await Promise.all([api.stop(session), api.stop(session)]), ['dismissed','dismissed']);
  assert.equal(await api.stop(session), 'none');
  assert.deepEqual(api.calls, [
    ['POST', origin+'/v1/alerts/timers', 'Bearer fixture'],
    ['GET', path, 'Bearer new-token'], ['DELETE', path, 'Bearer new-token']
  ]);

  const noTimer = fixture([403, ringing]);
  await noTimer.create({intent:{slots:{Duration:{value:'PT10S'}}}}, show);
  noTimer.remember(show, later);
  noTimer.remember(show, {...ringing, id:'old', triggerTime:'2026-03-03T11:00:00Z'});
  noTimer.remember({...show, apiEndpoint:origin+'.invalid'}, {...ringing, id:'other'});
  for (const id of ['', '.', '..', '../timers', 'a/b', '%2e%2e', '?all', '#', 'a\\b', null, 7]) {
    noTimer.remember(show, {...ringing, id});
  }
  assert.equal(await noTimer.stop(show), 'none');
  assert.equal(noTimer.calls.length, 1, 'No timer lookup for rejected, future, stale or invalid records');
  const second = {...ringing, id:'timer.id.2'};
  const secondPath = origin + '/v1/alerts/timers/' + second.id;
  for (const prior of [[404], [200, {...ringing, status:'OFF'}], [200, {...ringing, status:'PAUSED'}], [200, later]]) {
    const overlap = fixture(prior, [200, second], [200]);
    overlap.remember(show, ringing);
    overlap.remember(show, second);
    assert.deepEqual(await Promise.all([overlap.stop(show), overlap.stop(show)]), ['dismissed', 'dismissed']);
    assert.equal(await overlap.stop(show), 'none');
    assert.deepEqual(overlap.calls.map(call => call.slice(0, 2)), [
      ['GET', path], ['GET', secondPath], ['DELETE', secondPath]
    ]);
  }
  for (const first of [[200, ringing], [500], 'timeout']) {
    const ambiguous = fixture(first, [200, second]);
    ambiguous.remember(show, ringing);
    ambiguous.remember(show, second);
    assert.equal(await ambiguous.stop(show), 'uncertain');
    assert.deepEqual(ambiguous.calls.map(call => call[0]), ['GET', 'GET']);
  }
  const three = fixture([404], [200, second], [404], [200]);
  for (const timer of [ringing, second, {...ringing, id:'third'}]) three.remember(show, timer);
  assert.equal(await three.stop(show), 'dismissed');
  assert.deepEqual(three.calls.map(call => call[0]), ['GET', 'GET', 'GET', 'DELETE']);
  assert.equal(three.calls[3][1], secondPath);
  const many = fixture();
  for (const id of ['one','two','three','four']) many.remember(show, {...ringing, id});
  assert.equal(await many.stop(show), 'uncertain');
  assert.equal(many.calls.length, 0);

  for (const [response, expected] of [
    [[200, later], 'none'], [[404], 'none'], [[200, {...ringing, status:'PAUSED'}], 'none'],
    [[200, {...ringing, status:'OFF'}], 'none'], [[200, {...ringing, id:'other'}], 'uncertain'],
    [[200, {...ringing, status:'UNKNOWN'}], 'uncertain'], [[200, '{'], 'uncertain'],
    [[401], 'uncertain'], [[500], 'uncertain'], ['error','uncertain'], ['timeout','uncertain'],
    ...['2026-03-03T11:59:58', '2026-02-31T11:59:58Z', '2026-03-03T10:00:00Z', null]
      .map(triggerTime => [[200, {...ringing, triggerTime}], 'uncertain'])
  ]) {
    const f = fixture(response);
    f.remember(show, ringing);
    assert.equal(await f.stop(show), expected);
    assert.deepEqual(f.calls, [['GET', path, 'Bearer fixture']]);
  }
  for (const failure of [[403], [204], 'error', 'timeout']) {
    const f = fixture([200, ringing], failure);
    f.remember(show, ringing);
    assert.equal(await f.stop(show), 'uncertain');
    assert.deepEqual(f.calls.map(call => call[0]), ['GET','DELETE']);
  }
  console.log('Passed skill timer ownership, due-time validation, single-ID cancellation and failure checks.');
})().catch(error => { console.error(error); process.exitCode = 1; });
