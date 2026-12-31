'use strict';
const assert=require('node:assert/strict');
const fs=require('node:fs');
const vm=require('node:vm');
const cp=require('node:child_process');
const path=require('node:path');
const os=require('node:os');
const root=path.join(__dirname,'..');
class FixtureDate extends Date {
 constructor(...args){super(...(args.length ? args : [1700000000000]));}
 static now(){return 1700000000000;}
}
function load(source,env={}){
 const ctx={require,process:{env},exports:{},console,URL,Buffer,setTimeout,clearTimeout,Date:FixtureDate};
 vm.createContext(ctx);vm.runInContext(source+'\nexports.testing={loadConnection,config};',ctx);return ctx;
}
// The artist line is an intentional addition to the baseline presentation.
function withoutArtist(value){
 if(Array.isArray(value))return value.filter(item=>item?.id!=='roomArtist'&&item?.componentId!=='roomArtist').map(withoutArtist);
 if(value&&typeof value==='object')return Object.fromEntries(Object.entries(value).filter(([key])=>key!=='artist').map(([key,item])=>[key,withoutArtist(item)]));
 return value;
}
const source=fs.readFileSync(path.join(root,'lambda/index.js'),'utf8');
(async()=>{
 // Public deployment immediately before the hosting migration (keep full git history).
 const old=load(cp.execFileSync('git',['show','6b1aada:lambda/index.js'],{cwd:root,encoding:'utf8'}));
 const current=load(source);
 const requests=[{type:'LaunchRequest'},{type:'SessionEndedRequest'},
  ...['AMAZON.CancelIntent','OpenPageIntent'].map(name=>({type:'IntentRequest',intent:{name,slots:{Page:{value:'photos'}}}}))];
 for(const request of requests){
  const e={request,context:{System:{user:{userId:'test-user'},device:{deviceId:'test-device',supportedInterfaces:{'Alexa.Presentation.APL':{}}}},Viewport:{}},session:{attributes:{}}};
  const before=await old.exports.handler(e),after=await current.exports.handler(e);
  const normalise=x=>JSON.stringify(withoutArtist(x)).replace(/"startedAt":\d+/g,'"startedAt":0');
  assert.equal(normalise(after),normalise(before),request.type+':'+request.intent?.name);
 }
 // Replay unchanged intents and touch controls. External YouTube now creates a persistent hold,
 // which is verified separately in youtube.test.js instead of baseline output parity.
 const contexts=[old,current];
 for(const ctx of contexts){
  ctx.callLog=[];
  vm.runInContext(`
   Object.assign(config,{owner:'test-user',base:'https://example.org',token:'test-key',bridge:true});
   ha=async(path,data)=>{
    callLog.push({path,data});
    if(path.startsWith('/api/voice/alert?'))return {handled:false};
    if(path.startsWith('/api/display/lab'))return {page:0,layout:{pages:[1,2,3],
     controls:[{entity_id:'light.test',label:'Test light'},{entity_id:'cover.test',label:'Test blind'},
      {entity_id:'switch.test',label:'Test switch'}],scripts:[],quick_actions:[],camera:'camera.test'},playback_targets:{media:'media_player.test',spotify:'Test'}};
    if(path.startsWith('/api/states/cover.'))return {state:'open',attributes:{supported_features:15,current_position:50}};
    if(path.startsWith('/api/states/light.'))return {state:'on',attributes:{brightness:128,supported_color_modes:['rgb']}};
    if(path.startsWith('/api/states/'))return {state:'on',attributes:{}};
    if(path.startsWith('/api/camera/'))return {video:'https://example.org/live.m3u8',poster:'https://example.org/still.jpg'};
    return {queued:true,handled:true,chime:false,items:[],sources:[]};
   };
  `,ctx);
 }
 const model=JSON.parse(fs.readFileSync(path.join(root,'skill-package/interactionModels/custom/en-GB.json')));
 // Home intentionally closes the camera and returns to Room; covered by doorbell-camera.test.js.
 const baselineNames=new Set(JSON.parse(cp.execFileSync('git',['show','6b1aada:skill-package/interactionModels/custom/en-GB.json'],{cwd:root,encoding:'utf8'})).interactionModel.languageModel.intents.map(i=>i.name));
 const fixtures=model.interactionModel.languageModel.intents.filter(i=>baselineNames.has(i.name) && i.name!=='OpenYouTubeIntent' && i.name!=='AMAZON.NavigateHomeIntent').map(intent=>({type:'IntentRequest',intent:{name:intent.name,
  slots:Object.fromEntries((intent.slots||[]).map(slot=>[slot.name,{name:slot.name,value:slot.name==='Duration'?'PT10S':slot.name==='page'?'room':slot.name==='MusicQuery'?'test music':slot.name==='RoutinePhrase'?'test routine':'test light to 50 percent'}]))}}));
 for(const args of [['light',0,50],['power',2],['coverPosition',1,50],['coverAction',1,'stop_cover'],
  ['pick',0],['reloadPhotos'],['cameraPlay'],['cameraClose'],['navigate',1],['navigate',2],
  ['transport','media_next_track'],['volume',50]])fixtures.push({type:'Alexa.Presentation.APL.UserEvent',token:'studio-panel-lab',arguments:args});
 for(const request of fixtures){
  const e={request,context:{System:{user:{userId:'test-user'},device:{deviceId:'test-device',supportedInterfaces:{'Alexa.Presentation.APL':{}}}},Viewport:{}},session:{attributes:{}}};
  if(request.type==='Alexa.Presentation.APL.UserEvent')e.session.attributes.panel={page:0,startedAt:1,palette:null,levels:[50,50,0],
   layout:{pages:[1,2,3],controls:[{entity_id:'light.test',label:'Test light'},{entity_id:'cover.test',label:'Test blind'},{entity_id:'switch.test',label:'Test switch'}],scripts:[],quick_actions:[],camera:'camera.test'},
   playbackTargets:{media:'media_player.test',spotify:'Test'},coverCapabilities:[null,{open:true,close:true,position:true,stop:true},null]};
  const results=[];
  for(const ctx of contexts){ctx.callLog.length=0;const reply=await ctx.exports.handler(JSON.parse(JSON.stringify(e)));results.push({reply,calls:ctx.callLog.slice()});}
  if(request.intent?.name==='AMAZON.StopIntent'){
    // Verify the one extra check, then compare the entire original inactive path.
    const fingerprint=require('node:crypto').createHash('sha256').update('test-device').digest('hex');
    assert.deepEqual(JSON.parse(JSON.stringify(results[1].calls.shift())),
      {path:'/api/voice/alert?device='+fingerprint,data:{stop:'auto'}});
  }
  const normalise=x=>JSON.stringify(withoutArtist(x)).replace(/"(?:startedAt|cameraAttemptAt)":\d+/g,'"time":0');
  assert.equal(normalise(results[1]),normalise(results[0]),'Feature parity: '+(request.intent?.name||request.arguments[0]));
 }
 const dir=fs.mkdtempSync(path.join(os.tmpdir(),'studio-panel-connection-'));
 try{
  const file=path.join(dir,'private.json');
  fs.writeFileSync(file,JSON.stringify({base:'https://example.org',key:'a'.repeat(64),ownerFingerprint:'b'.repeat(64),customAcknowledgements:true}));
  const local=load(source,{PANEL_CONNECTION_FILE:file});await local.exports.testing.loadConnection();
  assert.equal(local.exports.testing.config.base,'https://example.org');
  assert.equal(local.exports.testing.config.bridge,true);
  assert.equal(local.exports.testing.config.customAcknowledgements,true);
 }finally{fs.rmSync(dir,{recursive:true});}
 assert.equal(fs.readFileSync(path.join(root,'studio_panel_skill/skill.js'),'utf8'),source,'App bundle must match handler');
 console.log('Passed baseline hosting parity, local private settings and bundled handler checks.');
})().catch(e=>{console.error(e);process.exitCode=1;});
