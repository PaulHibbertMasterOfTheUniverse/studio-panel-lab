'use strict';
const assert=require('node:assert/strict');
const fs=require('node:fs');
const vm=require('node:vm');
const context={require,process:{env:{}},exports:{},console,URL,Buffer,setTimeout,clearTimeout};
vm.createContext(context);
vm.runInContext(fs.readFileSync(require('node:path').join(__dirname,'../lambda/index.js'),'utf8')+'\nexports.test={camera,change,pageFromEvent};',context);
const {camera,change,pageFromEvent}=context.exports.test;
function find(value,id){
  if(!value||typeof value!=='object')return;
  if(value.id===id)return value;
  for(const child of Object.values(value)){
    if(Array.isArray(child)){for(const item of child){const found=find(item,id);if(found)return found;}}
    else if(child&&typeof child==='object'){const found=find(child,id);if(found)return found;}
  }
}
(async()=>{
  const heartbeat={components:{studioPages:{value:0}}};
  assert.equal(pageFromEvent(heartbeat,{page:4,layout:{pages:[1,2]}}),4,
    'Fullscreen camera must report Camera, so HA cannot acknowledge Room before closing the overlay');
  assert.equal(pageFromEvent(heartbeat,{page:1,layout:{pages:[1,2]}}),0);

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
  // Emulate Home Assistant acknowledging only the page actually reported on screen.
  // The broken handler reported Room while the camera covered it, losing the request.
  context.heartbeatReports=[];
  vm.runInContext(`
    Object.assign(config,{owner:'test-owner',base:'https://example.org',token:'test-key',bridge:true});
    syncSpeaker=async()=>{};
    lookup=async()=>null;
    ha=async(path,data)=>{
      if(path.startsWith('/api/display/lab')&&data){
        heartbeatReports.push(data);
        return {requested_page:data.page===0?null:0};
      }
      return {};
    };
  `,context);
  const reply=await context.exports.handler({
    request:{type:'Alexa.Presentation.APL.UserEvent',token:'studio-panel-lab',
      arguments:['artworkTick','foreground'],components:{studioPages:{value:0}}},
    context:{System:{user:{userId:'test-owner'},device:{deviceId:'test-echo',
      supportedInterfaces:{'Alexa.Presentation.APL':{}}}},Viewport:{}},
    session:{attributes:{panel:{page:4,startedAt:Date.now(),palette:null,levels:[],
      cameraPlay:true,cameraUrl:'https://example.org/live.m3u8',
      layout:{pages:[1,2],controls:[],scripts:[],camera:'camera.test'}}}}
  });
  assert.equal(context.heartbeatReports[0].page,4,'HA must see the camera, not its hidden pager');
  assert.equal(reply.sessionAttributes.panel.page,0);
  assert.equal(reply.response.directives[0].type,'Alexa.Presentation.APL.RenderDocument',
    'Returning from the camera must remove its overlay by rendering Room');
  vm.runInContext(`
    ha=async(path,data)=>{
      if(path.startsWith('/api/display/lab'))return {layout:{pages:[1,2],
        controls:[{entity_id:'light.test',label:'Light'},{entity_id:'cover.test',label:'Blind'}],
        scripts:[],camera:null}};
      if(path.startsWith('/api/states/cover.test'))return {state:'open',attributes:{supported_features:15,current_position:84}};
      if(path.startsWith('/api/states/light.test'))return {state:'on',attributes:{brightness:128,supported_color_modes:['brightness']}};
      return {};
    };
  `,context);
  const fresh=await context.exports.handler({
    request:{type:'IntentRequest',intent:{name:'OpenPageIntent',slots:{page:{value:'room'}}}},
    context:{System:{user:{userId:'test-owner'},device:{deviceId:'test-echo',
      supportedInterfaces:{'Alexa.Presentation.APL':{}}}},Viewport:{}},session:{attributes:{}}
  });
  assert.equal(fresh.sessionAttributes.panel.layout.controls.length,2);
  assert.equal(fresh.sessionAttributes.panel.levels.length,2,'Never render six fallback sliders for a saved layout');
  assert.equal(fresh.sessionAttributes.panel.coverCapabilities[1].position,true,
    'A fresh page intent must hydrate blind position controls before rendering Room');
  assert.equal(fresh.sessionAttributes.panel.levels[1],84);
  assert.ok(find(fresh.response.directives[0].document,'coverPosition-1'),'Blind position slider is visible');
  const model=JSON.parse(fs.readFileSync(require('node:path').join(__dirname,'../skill-package/interactionModels/custom/en-GB.json')));
  const aliases=model.interactionModel.languageModel.intents.find(i=>i.name==='OpenPanelCameraIntent');
  assert.deepEqual(aliases.samples,['camera','doorbell camera','show camera','show doorbell camera']);
  context.cameraRequests=[];
  vm.runInContext(`
    ha=async(path,data)=>{
      if(path.startsWith('/api/display/lab'))return {layout:{pages:[1,2],controls:[],scripts:[],camera:'camera.test',camera_zoom:125}};
      if(path.startsWith('/api/camera/x16')){cameraRequests.push(path);return {path:'/api/studio_panel_lab/media/live.m3u8'};}
      return {};
    };
  `,context);
  for(const deviceId of ['test-show-a','test-show-b']){
    const reply=await context.exports.handler({request:{type:'IntentRequest',intent:{name:'OpenPanelCameraIntent'}},
      context:{System:{user:{userId:'test-owner'},device:{deviceId,supportedInterfaces:{'Alexa.Presentation.APL':{},VideoApp:{}}}},Viewport:{}},
      session:{attributes:{}}});
    assert.equal(reply.sessionAttributes.panel.page,4);
    assert.equal(reply.sessionAttributes.panel.cameraPlay,true);
    assert.equal(reply.response.directives[0].type,'Alexa.Presentation.APL.RenderDocument');
    assert.equal(find(reply.response.directives[0].document,'studioCamera').transform[0].scale,1.25);
    for(const intent of [{name:'OpenPanelDashboardIntent'},{name:'AMAZON.CancelIntent'},{name:'AMAZON.StopIntent'},{name:'AMAZON.NavigateHomeIntent'},{name:'OpenPageIntent',slots:{page:{value:'room'}}}]){
      const closed=await context.exports.handler({request:{type:'IntentRequest',intent},
        context:{System:{user:{userId:'test-owner'},device:{deviceId,supportedInterfaces:{'Alexa.Presentation.APL':{}}}},Viewport:{}},
        session:{attributes:{panel:reply.sessionAttributes.panel}}});
      assert.equal(closed.sessionAttributes.panel.page,0);
      assert.equal(closed.sessionAttributes.panel.cameraPlay,false);
      assert.equal(find(closed.response.directives[0].document,'studioCamera'),undefined);
    }
    const hash=require('node:crypto').createHash('sha256').update(deviceId).digest('hex');
    assert.equal(context.cameraRequests.at(-1),'/api/camera/x16?device='+hash);
  }
  console.log('Passed camera zoom/return, fresh sliders, singular aliases and addressed-Show isolation checks.');
})().catch(error=>{console.error(error);process.exitCode=1;});
