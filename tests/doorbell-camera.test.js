'use strict';
const assert=require('node:assert/strict');
const fs=require('node:fs');
const vm=require('node:vm');
const context={require,process:{env:{}},exports:{},console,URL,Buffer,setTimeout,clearTimeout};
vm.createContext(context);
vm.runInContext(fs.readFileSync(require('node:path').join(__dirname,'../lambda/index.js'),'utf8')+'\nexports.test={camera,change};',context);
const {camera,change}=context.exports.test;
function find(value,id){
  if(!value||typeof value!=='object')return;
  if(value.id===id)return value;
  for(const child of Object.values(value)){
    if(Array.isArray(child)){for(const item of child){const found=find(item,id);if(found)return found;}}
    else if(child&&typeof child==='object'){const found=find(child,id);if(found)return found;}
  }
}
(async()=>{
  for(const [zoom,scale] of [[undefined,1],[125,1.25],[150,1.5],[999,2],[-1,1]]){
    const state={cameraUrl:'https://example.org/camera.m3u8',cameraPlay:true,layout:{camera_zoom:zoom}};
    assert.equal(find(camera(false,state),'studioCamera').transform[0].scale,scale);
  }
  const state={cameraPlay:true,layout:{pages:[1,2],doorbell_return_page:1}};
  await change(state,['cameraClose'],true);
  assert.equal(state.cameraPlay,false);
  assert.equal(state.page,1);
  const normal={cameraPlay:true,layout:{pages:[1,2]}};
  await change(normal,['cameraClose'],true);
  assert.equal(normal.page,0);
  console.log('Passed camera zoom bounds, 125% transform and camera close return checks.');
})().catch(error=>{console.error(error);process.exitCode=1;});
