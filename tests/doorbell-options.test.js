'use strict';
const assert=require('node:assert/strict');
const fs=require('node:fs');
const vm=require('node:vm');
const source=fs.readFileSync(require('node:path').join(__dirname,'../frontend/manager.js'),'utf8');
const method=source.slice(source.indexOf('  async editDoorbell() {'),source.indexOf('  async editRoutines() {'));
async function test(ring,person){
  const fields=Object.fromEntries(['enabled','trigger','trigger_state','ring_enabled','person_enabled','person_trigger','camera','zoom','duration','return_page'].map(k=>[k,{value:'',checked:false}]));
  const status={textContent:''},save={},targets={};
  const form={hidden:true,elements:{namedItem:k=>fields[k]},querySelector:()=>save,
    querySelectorAll:()=>[{value:'media_player.test'}]};
  const dialog={querySelector:s=>s==='form'?form:s==='[role=status]'?status:s==='.targets'?targets:{},addEventListener(){},showModal(){}};
  let saved;
  const config={enabled:true,ring_enabled:ring,person_enabled:person,trigger:'binary_sensor.ring',person_trigger:'binary_sensor.person',trigger_state:'on',camera:'camera.test',targets:['media_player.test'],zoom:125,duration:30,return_page:1};
  const context={document:{createElement:()=>dialog},pages:['Room','Media','Photos'],escapeHtml:s=>s};
  vm.createContext(context);
  const edit=vm.runInContext('({'+method.trim()+'}).editDoorbell',context);
  const view={shadowRoot:{querySelector:()=>null,append(){}},home:{states:{},callWS:async data=>{if(data.config){saved=data.config;return {};}return {config,targets:config.targets,camera_allowed:true};}},render(){}};
  await edit.call(view);
  assert.equal(fields.ring_enabled.checked,ring);assert.equal(fields.person_enabled.checked,person);
  assert.equal(fields.trigger.disabled,!ring);assert.equal(fields.person_trigger.disabled,!person);
  await form.onsubmit({preventDefault(){}});
  if(!ring&&!person){assert.equal(saved,undefined);assert.match(status.textContent,/Select doorbell/);}
  else {assert.equal(saved.ring_enabled,ring);assert.equal(saved.person_enabled,person);assert.equal(saved.person_trigger,'binary_sensor.person');assert.equal(saved.zoom,125);assert.equal(saved.duration,30);}
}
(async()=>{for(const [ring,person] of [[true,false],[false,true],[true,true],[false,false]])await test(ring,person);console.log('Doorbell GUI checkbox/save combinations PASS');})().catch(e=>{console.error(e);process.exitCode=1;});
