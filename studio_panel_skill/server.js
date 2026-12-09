'use strict';
const http = require('node:http');
const fs = require('node:fs');
const path = require('node:path');
const {SkillRequestSignatureVerifier, TimestampVerifier} = require('ask-sdk-express-adapter');
const LIMIT = 1024 * 1024;
const sounds = new Set(['input_ok_4.mp3','padd_3.mp3','processing3.mp3','scrshow.mp3']);

function createServer({skillId, handler, signatureVerifier = new SkillRequestSignatureVerifier(),
  timestampVerifier = new TimestampVerifier(), mediaDir = path.join(__dirname,'media')}) {
  if (!/^amzn1\.ask\.skill\.[a-zA-Z0-9-]+$/.test(skillId || '')) throw Error('Configure the existing skill ID');
  let active = 0;
  return http.createServer(async (req,res) => {
    const reply = (status, body) => {
      res.writeHead(status, {'Content-Type':'application/json','Cache-Control':'no-store'});
      res.end(JSON.stringify(body));
    };
    if (req.method === 'GET' && req.url === '/health') return reply(200,{status:'ready'});
    if (req.method === 'GET' && req.url.startsWith('/media/')) {
      const name=req.url.slice('/media/'.length);
      if (!sounds.has(name)) return reply(404,{error:'Not found'});
      try {
        const data=await fs.promises.readFile(path.join(mediaDir,name));
        res.writeHead(200,{'Content-Type':'audio/mpeg'}); return res.end(data);
      } catch { return reply(404,{error:'Not found'}); }
    }
    if (req.method !== 'POST' || req.url !== '/ask') return reply(404,{error:'Not found'});
    if (active >= 16) return reply(503,{error:'Busy'});
    active++;
    try {
      const chunks=[]; let length=0;
      for await (const chunk of req) {
        length += chunk.length;
        if (length > LIMIT) return reply(413,{error:'Request too large'});
        chunks.push(chunk);
      }
      const body=Buffer.concat(chunks).toString('utf8');
      let envelope;
      try {
        envelope=JSON.parse(body);
        const contextId=envelope.context?.System?.application?.applicationId;
        const sessionId=envelope.session?.application?.applicationId;
        if ((contextId || sessionId) !== skillId || (contextId && contextId !== skillId)
          || (sessionId && sessionId !== skillId)) throw Error('Wrong skill');
        const timestamp=Date.parse(envelope.request?.timestamp);
        if (!Number.isFinite(timestamp) || Math.abs(Date.now()-timestamp)>150000) throw Error('Invalid timestamp');
        // Never reserialize the body before checking Amazon's signature.
        await timestampVerifier.verify(body);
        await signatureVerifier.verify(body,req.headers);
      } catch { return reply(401,{error:'Unauthorized'}); }
      const result=await handler(envelope);
      reply(200,result);
    } catch {
      // Request bodies contain credentials and device identifiers: never log them.
      if (!res.headersSent) reply(500,{error:'Skill request failed'});
    } finally { active--; }
  });
}

if (require.main === module) {
  const options=JSON.parse(fs.readFileSync('/data/options.json','utf8'));
  process.env.PANEL_CONNECTION_FILE='/config/private-connection.json';
  const connection=JSON.parse(fs.readFileSync(process.env.PANEL_CONNECTION_FILE,'utf8'));
  const base=new URL(connection.base);
  if (base.protocol !== 'https:' || base.username || base.password) throw Error('Configure a public HTTPS base');
  process.env.PANEL_MEDIA_BASE=base.origin+'/api/studio_panel_lab/skill_audio/';
  if (process.getuid?.() === 0) { process.setgroups([]); process.setgid(1000); process.setuid(1000); }
  const handler=require('./skill').handler;
  const server=createServer({skillId:options.skill_id,handler});
  server.requestTimeout=10000;
  server.headersTimeout=10000;
  server.listen(8080,'0.0.0.0',()=>console.log('Studio Panel Lab skill host ready'));
}
module.exports={createServer};
