'use strict';
const assert=require('node:assert/strict'),fs=require('node:fs'),vm=require('node:vm'),path=require('node:path');
const source=fs.readFileSync(path.join(__dirname,'../lambda/index.js'),'utf8');
async function run(intent,volume,speaker='media_player.test_speaker',device='test-show',fail=false){
 const calls=[],reads=[];
 const ctx={require,process:{env:{}},exports:{},console,URL,Buffer,setTimeout,clearTimeout};
 vm.createContext(ctx);vm.runInContext(source,ctx);
 ctx.read=async (route,data)=>{
  if(data!==undefined){const url=new URL(route,'https://example.org');const parts=url.pathname.split('/');calls.push([parts[3],parts[4],JSON.parse(JSON.stringify(data)),url.search]);if(fail)throw Object.assign(Error('Unavailable'),{status:404});return {};}
  reads.push(route);return {attributes:{volume_level:volume}};
 };
 vm.runInContext("loadConnection=async()=>{};Object.assign(config,{owner:'test-owner',base:'https://example.org',token:'test-key',bridge:true});ha=read;",ctx);
 const panel={page:0,layout:{controls:[],scripts:[],quick_actions:[],pages:[1]},playbackTargets:{media:speaker}};
 const result=await ctx.exports.handler({request:{type:'IntentRequest',intent:{name:intent}},session:{attributes:{panel}},context:{System:{user:{userId:'test-owner'},device:{deviceId:device,supportedInterfaces:{'Alexa.Presentation.APL':{}}}}}});
 return {calls,reads,result};
}
(async()=>{
 const model=JSON.parse(fs.readFileSync(path.join(__dirname,'../skill-package/interactionModels/custom/en-GB.json'),'utf8'));
 const intents=model.interactionModel.languageModel.intents;
 for(const [name,phrase,volume,expected] of [
  ['PanelVolumeDownIntent','volume down',.5,.4],['PanelVolumeUpIntent','volume up',.5,.6],
  ['PanelVolumeDownIntent','volume down',.03,0],['PanelVolumeUpIntent','volume up',.98,1]]){
  assert(intents.find(i=>i.name===name).samples.includes(phrase));
  const r=await run(name,volume);assert.equal(r.calls.length,1);
  assert.deepEqual(r.calls[0].slice(0,3),['media_player','volume_set',{entity_id:'media_player.test_speaker',volume_level:expected}]);
  assert.equal(r.reads.length,1);assert.match(r.reads[0],/^\/api\/states\/media_player.test_speaker\?device=[a-f0-9]{64}$/);
  assert.equal(r.calls[0][3],r.reads[0].slice(r.reads[0].indexOf('?')));
  assert.equal(r.result.response.outputSpeech,undefined);
 }
 for(const volume of [undefined,null,'0.5',NaN]){const r=await run('PanelVolumeDownIntent',volume);assert.equal(r.calls.length,0);assert.match(JSON.stringify(r.result),/could not read/);}
 const missing=await run('PanelVolumeDownIntent',.5,null);assert.equal(missing.calls.length,0);assert.match(JSON.stringify(missing.result),/No volume speaker/);
 const failed=await run('PanelVolumeDownIntent',.5,undefined,undefined,true);assert.match(JSON.stringify(failed.result),/could not adjust/);assert.doesNotMatch(JSON.stringify(failed.result),/relay is not enabled/);
 const a=await run('PanelVolumeDownIntent',.5,'media_player.first','first-show'),b=await run('PanelVolumeDownIntent',.5,'media_player.second','second-show');
 assert.equal(a.calls[0][2].entity_id,'media_player.first');assert.equal(b.calls[0][2].entity_id,'media_player.second');assert.notEqual(a.calls[0][3],b.calls[0][3]);
 console.log('Relative volume PASS: real intent handler, model phrases, permitted service, limits, missing state, failure response and Show isolation');
})().catch(e=>{console.error(e);process.exitCode=1;});
