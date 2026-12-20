'use strict';
const assert=require('node:assert/strict'),fs=require('node:fs'),vm=require('node:vm'),path=require('node:path');
const source=fs.readFileSync(path.join(__dirname,'../lambda/index.js'),'utf8');
async function run(intent,volume,speaker='media_player.test_speaker',device='test-show',options={}){
 const calls=[],reads=[];
 const ctx={require,process:{env:{}},exports:{},console,URL,Buffer,setTimeout,clearTimeout};
 vm.createContext(ctx);vm.runInContext(source,ctx);
 ctx.read=async (route,data)=>{
  if(data!==undefined){
   const url=new URL(route,'https://example.org');
   const [domain,action]=url.pathname.split('/').slice(-2);
   calls.push([domain,action,JSON.parse(JSON.stringify(data)),url.search]);
   if(options.fail)throw Object.assign(Error('Unavailable'),{status:404});
   return options.relay||{};
  }
  reads.push(route);
  if(route.startsWith('/api/display/lab?'))return {layout,playback_targets:{media:speaker},page:options.page};
  if(route.startsWith('/api/camera/'))return {path:'/api/studio_panel_lab/media/sample'};
  return {attributes:{volume_level:volume}};
 };
 vm.runInContext("loadConnection=async()=>{};Object.assign(config,{owner:'test-owner',base:'https://example.org',token:'test-key',bridge:true});ha=read;",ctx);
 if(options.failRender)vm.runInContext("view=()=>{throw Error('Render failed')}",ctx);
 const layout={controls:[],scripts:[],quick_actions:[],pages:[1,2,3]};
 const panel=options.cold?undefined:{startedAt:Date.now(),levels:[],library:[],page:options.page??0,layout,playbackTargets:{media:speaker}};
 const slots=options.target?{DeviceQuery:{value:options.target}}:{};
 const supportedInterfaces=options.noApl?{}:{'Alexa.Presentation.APL':{}};
 const result=await ctx.exports.handler({request:{type:'IntentRequest',intent:{name:intent,slots}},session:{attributes:{panel,keep:'existing'}},context:{System:{user:{userId:'test-owner'},device:{deviceId:device,supportedInterfaces}}}});
 return {calls,reads,result};
}
function assertDisplay(result,page,volume,error){
 assert.equal(result.sessionAttributes.keep,'existing');
 assert.equal(result.sessionAttributes.panel.page,page);
 if(error){
  assert.equal(result.response.outputSpeech.type,'PlainText');
  assert.match(result.response.outputSpeech.text,error);
 }else{
  assert.equal(result.sessionAttributes.panel.volume,volume);
  assert.equal(result.response.outputSpeech,undefined);
 }
 assert.equal(result.response.shouldEndSession,undefined);
 const [render]=result.response.directives;
 assert.equal(render.type,'Alexa.Presentation.APL.RenderDocument');
 assert.equal(render.token,'studio-panel-lab');
 assert(render.document.handleTick.some(t=>t.minimumDelay===3000));
 const find=(value,id)=>{
  if(!value||typeof value!=='object')return;
  if(value.id===id)return value;
  for(const item of Object.values(value)){const found=find(item,id);if(found)return found;}
 };
 assert.equal(find(render.document,'studioPages').initialPage,page===4?0:page);
 if(page===4)assert(find(render.document,'layoutCamera'));
 if(!error)assert.equal(find(render.document,'roomVolume').bind.find(item=>item.name==='volume').value,volume);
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
  assertDisplay(r.result,0,Math.round(expected*100));
 }
 for(const volume of [undefined,null,'0.5',NaN,-.1,1.1]){
  const r=await run('PanelVolumeDownIntent',volume,undefined,undefined,{page:1});
  assert.equal(r.calls.length,0);
  assertDisplay(r.result,1,undefined,/could not read/);
 }
 const missing=await run('PanelVolumeDownIntent',.5,null);
 assert.equal(missing.calls.length,0);
 assertDisplay(missing.result,0,undefined,/No volume speaker/);
 const failed=await run('PanelVolumeDownIntent',.5,undefined,undefined,{fail:true});
 assert.equal(failed.calls.length,1);
 assertDisplay(failed.result,0,undefined,/could not adjust/);
 assert.doesNotMatch(JSON.stringify(failed.result),/relay is not enabled/);
 const bothFailed=await run('PanelVolumeDownIntent',.5,undefined,undefined,{fail:true,failRender:true});
 assert.equal(bothFailed.calls.length,1);
 assert.equal(bothFailed.result.response.shouldEndSession,undefined);
 assert.match(bothFailed.result.response.outputSpeech.text,/could not adjust/);
 const a=await run('PanelVolumeDownIntent',.5,'media_player.first','first-show'),b=await run('PanelVolumeDownIntent',.5,'media_player.second','second-show');
 assert.equal(a.calls[0][2].entity_id,'media_player.first');assert.equal(b.calls[0][2].entity_id,'media_player.second');assert.notEqual(a.calls[0][3],b.calls[0][3]);
 for(const cold of [false,true])for(const page of [1,4]){
  const r=await run('PanelVolumeUpIntent',.35,undefined,undefined,{cold,page});
  assert.equal(r.calls.length,1);
  assert.equal(r.reads.some(route=>route.startsWith('/api/display/lab?')),cold);
  assertDisplay(r.result,page,45);
  if(cold&&page===4)assert.equal(r.result.sessionAttributes.panel.cameraPlay,true);
 }
 const renderFailure=await run('PanelVolumeDownIntent',.35,undefined,undefined,{failRender:true});
 assert.equal(renderFailure.calls.length,1);
 assert.equal(renderFailure.result.sessionAttributes.panel.volume,25);
 assert.equal(renderFailure.result.response.shouldEndSession,undefined);
 assert.equal(renderFailure.result.response.outputSpeech,undefined);
 const named=await run('PanelVolumeUpIntent',.35,undefined,undefined,{target:'sample speaker',relay:{chime:false}});
 assert.equal(named.calls.length,1);
 assert.deepEqual(named.calls[0].slice(0,3),['voice','smart_home',{verb:'volume up on',target:'sample speaker'}]);
 assert.equal(named.result.response.shouldEndSession,true);
 const speakerOnly=await run('PanelVolumeDownIntent',.35,undefined,undefined,{noApl:true});
 assert.equal(speakerOnly.calls.length,0);
 assert.equal(speakerOnly.result.response.shouldEndSession,true);
 console.log('Relative volume PASS: live panel, cold session, render failure, named target, non-APL, real intent handler, model phrases, permitted service, limits, missing state, failure response and Show isolation');
})().catch(e=>{console.error(e);process.exitCode=1;});
