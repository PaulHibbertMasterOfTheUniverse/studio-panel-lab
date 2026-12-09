const assert=require('node:assert/strict');
const fs=require('node:fs');
const vm=require('node:vm');
const context={require,process:{env:{}},exports:{},console,URL,Buffer,setTimeout,clearTimeout};
vm.createContext(context);
vm.runInContext(fs.readFileSync(require('node:path').join(__dirname,'../lambda/index.js'),'utf8')+'\nexports.renew=renewCameraPreview;',context);
context.calls=0;
vm.runInContext("getCamera=async()=>{calls++;return {video:'https://example.org/live?expires='+Math.floor(Date.now()/1000+900),poster:'new-poster'}}",context);
(async()=>{
 const expired=()=>({page:0,cameraUrl:'https://example.org/live?expires='+Math.floor(Date.now()/1000-1)});
 for(const [visibility,page,state] of [['background',0,expired()],['foreground',1,expired()],['foreground',4,{...expired(),page:4}],['foreground',0,{...expired(),cameraUrl:'https://example.org/live?expires='+Math.floor(Date.now()/1000+900)}]]){
  assert.equal((await context.exports.renew(state,visibility,page)).length,0);
 }
 assert.equal(context.calls,0,'Leave other pages, fullscreen and background apps alone');
 const state=expired();
 const commands=await context.exports.renew(state,'foreground',0);
 assert.equal(commands.length,1);assert.equal(commands[0].componentId,'x16Preview');
 assert.equal(commands[0].source[0].url,state.cameraUrl);assert.equal(state.cameraPoster,'new-poster');
 assert.equal((await context.exports.renew(state,'foreground',0)).length,0);
 vm.runInContext("getCamera=async()=>{calls++;throw Error('offline')}",context);
 const offline=expired();
 assert.equal((await context.exports.renew(offline,'foreground',0)).length,0);
 const count=context.calls;
 assert.equal((await context.exports.renew(offline,'foreground',0)).length,0);
 assert.equal(context.calls,count,'Throttle failed renewal attempts');
 console.log('Passed expired preview renewal, page isolation and outage retry checks.');
})().catch(e=>{console.error(e);process.exitCode=1});
