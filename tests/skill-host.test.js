'use strict';
const assert=require('node:assert/strict');
const {once}=require('node:events');
const {createServer}=require('../studio_panel_skill/server');
const {SkillRequestSignatureVerifier,TimestampVerifier}=require('../studio_panel_skill/node_modules/ask-sdk-express-adapter');
const skillId='amzn1.ask.skill.test-id';
const envelope=()=>({version:'1.0',context:{System:{application:{applicationId:skillId}}},
  request:{type:'LaunchRequest',timestamp:new Date().toISOString()}});
async function withServer(options,run){
 const server=createServer({skillId,...options}); server.listen(0,'127.0.0.1'); await once(server,'listening');
 try{await run('http://127.0.0.1:'+server.address().port);}finally{await new Promise(r=>server.close(r));}
}
(async()=>{
 let seen,called=0;
 await withServer({handler:async e=>{called++;return {version:'1.0',response:{directives:[{type:'test',requestType:e.request.type}]}};},
  signatureVerifier:{verify:async(raw)=>{seen=raw;}}},async base=>{
   const raw=JSON.stringify(envelope(),null,2);
   const response=await fetch(base+'/ask',{method:'POST',body:raw});
   assert.equal(response.status,200); assert.equal(seen,raw,'Signature verifier gets the exact bytes');
   assert.equal((await response.json()).response.directives[0].requestType,'LaunchRequest');
   const wrong=envelope();wrong.session={application:{applicationId:'amzn1.ask.skill.other'}};
   assert.equal((await fetch(base+'/ask',{method:'POST',body:JSON.stringify(wrong)})).status,401);
   const stale=envelope();stale.request.timestamp='2000-01-01T00:00:00Z';
   assert.equal((await fetch(base+'/ask',{method:'POST',body:JSON.stringify(stale)})).status,401);
   assert.equal((await fetch(base+'/ask',{method:'POST',body:'{'})).status,401);
   assert.equal((await fetch(base+'/ask',{method:'POST',body:'x'.repeat(1024*1024+1)})).status,413);
   assert.equal((await fetch(base+'/media/../server.js')).status,404);
   assert.equal((await fetch(base+'/media/padd_3.mp3')).status,200);
   const invalid=envelope();invalid.request.timestamp='invalid';
   assert.equal((await fetch(base+'/ask',{method:'POST',body:JSON.stringify(invalid)})).status,401);
   assert.equal(called,1,'Rejected requests never reach device actions');
 });
 await withServer({handler:async()=>{throw Error('Must never execute');}},async base=>{
  for(const headers of [{},{'signaturecertchainurl':'http://s3.amazonaws.com/echo.api/fake.pem','signature-256':'bad'},
   {'signaturecertchainurl':'https://example.org/echo.api/fake.pem','signature-256':'bad'}]){
    assert.equal((await fetch(base+'/ask',{method:'POST',body:JSON.stringify(envelope()),headers})).status,401);
  }
 });
 const verifier=new SkillRequestSignatureVerifier();
 assert.throws(()=>verifier._validateCertChain('not a certificate'));
 console.log('Passed raw-body verification, skill binding, timestamp, unsigned/hostile requests, size and audio allowlist checks.');
})().catch(e=>{console.error(e);process.exitCode=1;});
