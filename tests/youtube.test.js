const assert=require('node:assert/strict'),fs=require('node:fs'),vm=require('node:vm');
const source=fs.readFileSync(__dirname+'/../lambda/index.js','utf8');
const calls=[],ctx={require,exports:{},process:{env:{}},URL,Buffer,console,setTimeout,clearTimeout};
vm.createContext(ctx);const split=source.indexOf('function youtubeRequest(intent)');vm.runInContext(source.slice(0,split),ctx);vm.runInContext('exports.handler=async()=>({original:true})',ctx);vm.runInContext(source.slice(split),ctx);
vm.runInContext(`Object.assign(config,{owner:'owner',bridge:true});loadConnection=async()=>{};ha=async(path,data)=>{testCalls.push({path,data});if(path.startsWith('/api/voice/youtube'))return {url:'https://www.youtube.com/watch?v=abcdefghijk&autoplay=1'};return {page:0,layout:{pages:[1,2,3],controls:[{entity_id:'light.a',label:'A'},{entity_id:'light.b',label:'B'},{entity_id:'switch.c',label:'C'}]},playback_targets:{}}};`,Object.assign(ctx,{testCalls:calls}));
const e=(name,slots={})=>({request:{type:'IntentRequest',intent:{name,slots}},context:{System:{user:{userId:'owner'},device:{deviceId:'device',supportedInterfaces:{'Alexa.Presentation.APL':{}}}}},session:{attributes:{}}});
(async()=>{
for(const [name,slots,query] of [['OpenYouTubeIntent',{},''],['PlayYouTubeIntent',{VideoQuery:{value:'Bluey'}},'Bluey'],['PlayPanelMusicIntent',{MusicQuery:{value:'Bluey on YouTube'}},'Bluey']]){
 const r=await ctx.exports.handler(e(name,slots));assert.equal(calls.at(-1).data.query,query);assert.equal(r.response.shouldEndSession,true);assert.equal(r.response.directives[0].document.onMount.length,0);assert.equal(r.response.directives[1].type,'Alexa.Presentation.APL.ExecuteCommands');assert.equal(r.response.directives[1].commands[0].type,'OpenURL');const count=r.response.directives.length;ctx.testReply=r;vm.runInContext('oneShotYouTubeLaunch(testReply)',ctx);assert.equal(r.response.directives.length,count);
}
const launch=e();launch.request={type:'LaunchRequest'};calls.length=0;await ctx.exports.handler(launch);assert.equal(calls[0].data.action,'return');
let bad=e('OpenYouTubeIntent');bad.context.System.user.userId='other';calls.length=0;assert((await ctx.exports.handler(bad)).response.outputSpeech.text.includes('Register'));assert.equal(calls.length,0);
vm.runInContext("ha=async()=>({url:'https://evil.example/watch'})",ctx);assert((await ctx.exports.handler(e('OpenYouTubeIntent'))).response.outputSpeech.text.includes('could not'));
console.log('YouTube named launch, explicit same-device return, owner checks and destination validation passed');
})().catch(e=>{console.error(e);process.exitCode=1});
