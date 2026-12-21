'use strict';
const assert=require('node:assert/strict');
const fs=require('node:fs');
const vm=require('node:vm');
const path=require('node:path');
const root=path.join(__dirname,'..');
const source=fs.readFileSync(path.join(root,'lambda/index.js'),'utf8');
const ctx={require,process:{env:{}},exports:{},console,URL,Buffer,setTimeout,clearTimeout};
vm.createContext(ctx);vm.runInContext(source+'\nexports.parse=alexaSmartHomeRequest;',ctx);
const parse=(name,value)=>JSON.parse(JSON.stringify(ctx.exports.parse({name,slots:{DeviceQuery:{value}}})));
const cases=[
 ['TurnPanelDeviceStateIntent','the wall LED lights off','turn off','the wall LED lights'],
 ['TurnPanelDeviceStateIntent','off the wall LED lights','turn off','the wall LED lights'],
 ['TurnPanelDeviceStateIntent','the desk lamp on please','turn on','the desk lamp'],
 ['TurnPanelDeviceStateIntent','the bedroom fan up','increase','the bedroom fan'],
 ['TurnPanelDeviceStateIntent','down the heating','decrease','the heating'],
 ['TurnPanelDeviceStateIntent','the lamp to red','set','the lamp to red'],
 ['PowerPanelDeviceIntent','up the garage fan','turn on','the garage fan'],
 ['PowerPanelDeviceIntent','the garage fan down','turn off','the garage fan'],
 ['WantPanelActionIntent','to turn off the lamp','turn off','the lamp'],
 ['TurnPanelDeviceOnIntent','the garage lights','turn on','the garage lights'],
 ['TurnPanelDeviceOffIntent','the air conditioning','turn off','the air conditioning'],
 ['SetPanelBrightnessIntent','the living room lamp red','set','the living room lamp to red'],
 ['SetPanelBrightnessIntent','the kitchen strip warm white','set','the kitchen strip to warm white'],
 ['SetPanelBrightnessIntent','the living room lights fifty percent','set','the living room lights to fifty percent'],
 ['SetPanelBrightnessIntent','the living room lights to fifty percent','set','the living room lights to fifty percent'],
 ['SetPanelBrightnessIntent','the thermostat twenty one degrees','set','the thermostat to twenty one degrees'],
 ['SetPanelBrightnessIntent','the thermostat to twenty one degrees','set','the thermostat to twenty one degrees'],
 ['SetPanelBrightnessIntent','the thermostat to 21°','set','the thermostat to 21 degrees'],
 ['SetPanelBrightnessIntent','the thermostat to 21°C','set','the thermostat to 21 degrees celsius'],
 ['DimPanelDeviceIntent','the kitchen lights to 50%','dim','the kitchen lights to 50 percent'],
 ['WantPanelActionIntent','the office lights off','turn off','the office lights'],
 ['SetPanelBrightnessIntent','the bedroom fan off','turn off','the bedroom fan'],
 ['RaisePanelDeviceIntent','the bedroom blinds','raise','the bedroom blinds'],
 ['LowerPanelDeviceIntent','the bedroom blinds halfway','lower','the bedroom blinds halfway'],
 ['IncreasePanelDeviceIntent','the fan speed','increase','the fan speed'],
 ['DecreasePanelDeviceIntent','the temperature by two degrees','decrease','the temperature by two degrees'],
 ['DimPanelDeviceIntent','the kitchen lights','dim','the kitchen lights'],
 ['BrightenPanelDeviceIntent','the office lights','brighten','the office lights'],
 ['StopPanelDeviceIntent','the robot vacuum','stop','the robot vacuum'],
 ['PausePanelDeviceIntent','the bedroom speaker','pause','the bedroom speaker'],
 ['ResumePanelDeviceIntent','the vacuum','resume','the vacuum'],
 ['ActivatePanelDeviceIntent','movie scene','activate','movie scene'],
 ['DeactivatePanelDeviceIntent','the fan','turn off','the fan'],
 ['WantPanelActionIntent','the blinds to be closed','close','the blinds'],
 ['WantPanelActionIntent','the office lights to be switched off','turn off','the office lights'],
 ['WantPanelActionIntent','the bedroom fan to stop','stop','the bedroom fan'],
 ['WantPanelActionIntent','turn off the lamp','turn off','the lamp'],
 ['WantPanelActionIntent','set the light to red','set','the light to red']
];
for(const [intent,query,verb,target] of cases)assert.deepEqual(parse(intent,query),{verb,target},query);
for(const [intent,query] of [['TurnPanelDeviceStateIntent','the ceiling fan'],['WantPanelActionIntent','something random'],['UnknownIntent','the fan'],['TurnPanelDeviceOffIntent',''],['TurnPanelDeviceOnIntent','x'.repeat(161)]])assert.equal(parse(intent,query),null);
const model=JSON.parse(fs.readFileSync(path.join(root,'skill-package/interactionModels/custom/en-GB.json')));
const all=new Set();
for(const intent of model.interactionModel.languageModel.intents){
 for(const sample of intent.samples||[]){assert(!all.has(sample),'Duplicate utterance: '+sample);all.add(sample);}
}
(async()=>{
 vm.runInContext(`Object.assign(config,{owner:'test-user',base:'https://example.org',token:'key',bridge:true});
   calls=[]; ha=async(path,data)=>{calls.push({path,data});return {queued:true,chime:true};};`,ctx);
 // A device absent from the dashboard must still be handed to Alexa by its own name.
 for(const [name,query,verb,target] of cases){
  ctx.calls.length=0;
  const e={request:{type:'IntentRequest',intent:{name,slots:{DeviceQuery:{value:query}}}},context:{System:{user:{userId:'test-user'},device:{deviceId:'test-device',supportedInterfaces:{'Alexa.Presentation.APL':{}}}}},session:{attributes:{panel:{page:0,layout:{pages:[1],controls:[]}}}}};
  const reply=await ctx.exports.handler(e);
  const call=ctx.calls.find(c=>c.path.startsWith('/api/voice/smart_home?device='));
  assert(call,'No Alexa handoff for '+query);
  assert.deepEqual(JSON.parse(JSON.stringify(call.data)),{verb,target},query);
  assert.equal(reply.response.shouldEndSession,true);
  assert.equal(reply.response.outputSpeech.type,'SSML');
 }
 vm.runInContext(`ha=async(path,data)=>{calls.push({path,data});return {queued:true,provider:'home_assistant',chime:true};};`,ctx);
 const directEnvelope={request:{type:'IntentRequest',intent:{name:'TurnPanelDeviceOnIntent',slots:{DeviceQuery:{value:'test light'}}}},context:{System:{user:{userId:'test-user'},device:{deviceId:'test-device',supportedInterfaces:{'Alexa.Presentation.APL':{}}}}},session:{attributes:{panel:{page:0,startedAt:1,levels:[],layout:{pages:[1],controls:[],scripts:[],quick_actions:[]}}}}};
 vm.runInContext(`view=(state)=>({type:'APL',version:'1.8',mainTemplate:{items:[]}});`,ctx);
 const direct=await ctx.exports.handler(directEnvelope);
 assert.notEqual(direct.response.shouldEndSession,true,'Direct commands must not end the visual skill session');
 assert.equal(direct.response.directives[0].type,'Alexa.Presentation.APL.RenderDocument');
 assert(direct.sessionAttributes.panel,'Retain panel state for the next command');
 directEnvelope.session.attributes=direct.sessionAttributes;
 const second=await ctx.exports.handler(directEnvelope);
 assert.notEqual(second.response.shouldEndSession,true,'Repeated direct commands stay in the skill');
 vm.runInContext(`ha=async(path,data)=>{calls.push({path,data});return {queued:true,provider:'studio_panel_lab',local_routine:true,chime:true};};`,ctx);
 const routineEnvelope=JSON.parse(JSON.stringify(directEnvelope));
 routineEnvelope.request.intent={name:'RunPanelRoutineIntent',slots:{DeviceQuery:{value:'chill out mode'}}};
 const routineReply=await ctx.exports.handler(routineEnvelope);
 assert.notEqual(routineReply.response.shouldEndSession,true,'A local routine keeps the dashboard open');
 assert.equal(routineReply.response.directives[0].type,'Alexa.Presentation.APL.RenderDocument');
 for (const [name,query] of [
  ['PlayPanelMusicIntent','Crooner Christmas Classics'],
  ['PlayPanelMusicIntent','Crooner Christmas Classics on Spotify'],
  ['PlayPanelMusicIntent','music on the Dot'],
  ['ShufflePanelMusicIntent','music']
 ]) {
  ctx.calls.length=0;
  vm.runInContext(`ha=async(path,data)=>{calls.push({path,data});return {queued:true,chime:true};};`,ctx);
  const musicEnvelope=JSON.parse(JSON.stringify(directEnvelope));
  musicEnvelope.request.intent={name,slots:{MusicQuery:{value:query}}};
  const musicReply=await ctx.exports.handler(musicEnvelope);
  const musicCalls=ctx.calls.filter(c=>c.path.startsWith('/api/voice/music?device='));
  assert.equal(musicCalls.length,1,'A music request must reach music playback once');
  assert.equal(musicCalls[0].data.action||'play',name==='ShufflePanelMusicIntent'?'shuffle':'play');
  assert.equal(musicCalls[0].data.query,query,'Preserve playlist title and requested Spotify provider');
  assert.equal(musicReply.response.shouldEndSession,true,'Leave time for native playback dispatch');
 }
 vm.runInContext(`ha=async()=>({provider:'home_assistant',error:'No selected entity',chime:false});`,ctx);
 const failed=await ctx.exports.handler(directEnvelope);
 assert.equal(failed.response.outputSpeech.text,'No selected entity');
 assert.notEqual(failed.response.shouldEndSession,true,'A spoken direct-mode error keeps the dashboard session');
 console.log('Passed '+cases.length+' command variants, unknown-device handoff, chimes, malformed-input and model duplicate checks.');
})().catch(e=>{console.error(e);process.exitCode=1;});
