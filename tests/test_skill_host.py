"""Exercise the forwarding boundary with actual HTTP requests and an isolated backend."""
import asyncio
import ast
from pathlib import Path
import unittest
from types import SimpleNamespace
from unittest.mock import Mock
from aiohttp import web, ClientSession
from aiohttp.test_utils import TestServer, TestClient

source = ast.parse((Path(__file__).parents[1] / 'custom_components/studio_panel_lab/skill_host.py').read_text())
source.body = [n for n in source.body if not (isinstance(n, ast.ImportFrom) and n.module.startswith('homeassistant'))]
namespace = {'HomeAssistantView': object}
exec(compile(source, 'skill_host.py', 'exec'), namespace)


class SkillHostTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.received = []
        self.stream_body = None
        self.audio_body = None
        async def ask(request):
            self.received.append((await request.read(), dict(request.headers)))
            if self.stream_body is not None:
                response = web.StreamResponse()
                await response.prepare(request)
                for chunk in self.stream_body:
                    await response.write(chunk)
                    await asyncio.sleep(0.02)
                await response.write_eof()
                return response
            return web.json_response({'version': '1.0'})
        async def audio(request):
            if self.audio_body is not None:
                response = web.StreamResponse()
                await response.prepare(request)
                for chunk in self.audio_body:
                    await response.write(chunk)
                    await asyncio.sleep(0.02)
                await response.write_eof()
                return response
            return web.Response(body=b'clip', content_type='audio/mpeg')
        app = web.Application()
        app.router.add_post('/ask', ask)
        app.router.add_get('/media/padd_3.mp3', audio)
        self.backend = TestServer(app)
        await self.backend.start_server()
        self.session = ClientSession()
        namespace['async_get_clientsession'] = lambda hass: self.session
        self.view = namespace['SkillHostView'](None, str(self.backend.make_url('')).rstrip('/'))
        self.audio = namespace['SkillSoundView'](None, str(self.backend.make_url('')).rstrip('/'))
        app = web.Application(client_max_size=2 * 1024 * 1024)
        app.router.add_post('/alexa', self.view.post)
        async def serve_audio(request):
            return await self.audio.get(request, request.match_info['filename'])
        app.router.add_get('/audio/{filename}', serve_audio)
        self.client = TestClient(TestServer(app))
        await self.client.start_server()

    async def asyncTearDown(self):
        await self.client.close()
        await self.session.close()
        await self.backend.close()

    async def test_signature_headers_and_body_are_preserved(self):
        raw = b'{ "request": {"type":"LaunchRequest"} }'
        response = await self.client.post('/alexa', data=raw, headers={
            'SignatureCertChainUrl': 'https://s3.amazonaws.com/echo.api/test.pem',
            'Signature-256': 'signature', 'Authorization': 'Never forward HA browser credentials'})
        self.assertEqual(response.status, 200)
        self.assertEqual(self.received[0][0], raw)
        self.assertEqual(self.received[0][1]['Signature-256'], 'signature')
        self.assertNotIn('Authorization', self.received[0][1])

    async def test_cloudhook_preserves_bytes_headers_and_rejects_unsigned(self):
        registrations=[]
        namespace['webhook']=SimpleNamespace(async_register=lambda *a,**kw:registrations.append((a,kw)))
        namespace['register_skill_cloudhook'](None,self.view)
        args,options=registrations[0]
        self.assertEqual(options,{'local_only':False,'allowed_methods':('POST',)})
        handler=args[4]
        class Stream:
            def __init__(self,raw):self.raw=raw
            async def read(self,n):chunk,self.raw=self.raw[:n],self.raw[n:];return chunk
        raw=b'{ "request" : { "type" : "LaunchRequest" } }'
        request=SimpleNamespace(content=Stream(raw),headers={
            'SignatureCertChainUrl':'https://s3.amazonaws.com/echo.api/test.pem',
            'Signature-256':'signature', 'Authorization':'never forward'})
        response=await handler(None,args[3],request)
        self.assertEqual(response.status,200)
        self.assertEqual(self.received[-1][0],raw)
        self.assertNotIn('Authorization',self.received[-1][1])
        self.assertEqual(self.received[-1][1]['Signature-256'],'signature')
        count=len(self.received)
        response=await handler(None,args[3],SimpleNamespace(content=Stream(b'{}'),headers={}))
        self.assertEqual(response.status,401)
        self.assertEqual(len(self.received),count)
        response=await handler(None,args[3],SimpleNamespace(content=Stream(b'x'*(namespace['LIMIT']+1)),headers=request.headers))
        self.assertEqual(response.status,413)
        self.assertEqual(len(self.received),count)

    async def test_unsigned_and_oversized_requests_never_reach_backend(self):
        self.assertEqual((await self.client.post('/alexa', data=b'{}')).status, 401)
        response = await self.client.post('/alexa', data=b'x' * (1024 * 1024 + 1), headers={
            'SignatureCertChainUrl': 'https://s3.amazonaws.com/echo.api/test.pem', 'Signature-256': 'signature'})
        self.assertEqual(response.status, 413)
        self.assertEqual(self.received, [])

    async def test_audio_allowlist_and_internal_url_validation(self):
        self.assertEqual((await self.client.get('/audio/padd_3.mp3')).status, 200)
        self.assertEqual((await self.client.get('/audio/private-connection.json')).status, 404)
        for url in ['https://example.org', 'http://user:password@host', 'http://host/private', 'http://host?key=secret']:
            with self.assertRaises(ValueError): namespace['SkillHostView'](None, url)

    async def test_fragmented_response_is_forwarded_completely(self):
        self.stream_body = [b'{"version":"1.0","payload":"', b'x' * 110000, b'"}']
        response = await self.client.post('/alexa', data=b'{}', headers={
            'SignatureCertChainUrl': 'https://s3.amazonaws.com/echo.api/test.pem', 'Signature-256': 'signature'})
        self.assertEqual(response.status, 200)
        self.assertEqual(await response.read(), b''.join(self.stream_body))

    async def test_fragmented_audio_is_forwarded_completely(self):
        self.audio_body = [b'ID3', b'a' * 30000, b'end']
        response = await self.client.get('/audio/padd_3.mp3')
        self.assertEqual(response.status, 200)
        self.assertEqual(await response.read(), b''.join(self.audio_body))

    async def test_fragmented_oversized_responses_are_rejected(self):
        self.stream_body = [b'x' * 600000, b'y' * 500000]
        response = await self.client.post('/alexa', data=b'{}', headers={
            'SignatureCertChainUrl': 'https://s3.amazonaws.com/echo.api/test.pem', 'Signature-256': 'signature'})
        self.assertEqual(response.status, 502)
        self.audio_body = [b'x' * 40000, b'y' * 30000]
        response = await self.client.get('/audio/padd_3.mp3')
        self.assertEqual(response.status, 502)
