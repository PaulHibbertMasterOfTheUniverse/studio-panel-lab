"""Validate native Alexa handoffs without dispatching any device commands."""
import ast
from pathlib import Path
import re
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock
from aiohttp import web

module=ast.parse((Path(__file__).parents[1]/'custom_components/studio_panel_lab/__init__.py').read_text())
method=next(n for node in module.body if isinstance(node,ast.ClassDef) for n in node.body if isinstance(n,ast.AsyncFunctionDef) and n.name=='voice_smart_home')
namespace={'web':web,'re':re,'DOMAIN':'studio_panel_lab','display_chimes':lambda runtime,echo:{'smart_home':True},'select_routine':lambda routines,phrase,echo:None,'routine_key':lambda s:' '.join(s.casefold().split()),'execute_routine':AsyncMock(),'routine_service':lambda s:s,'execute_direct_voice':AsyncMock(),'HomeAssistantError':RuntimeError}
routine_namespace = {}
exec((Path(__file__).parents[1]/'custom_components/studio_panel_lab/routines.py').read_text(), routine_namespace)
namespace['show_chime'] = AsyncMock(side_effect=lambda hass, echo, enabled: enabled)
namespace['select_routine'] = routine_namespace['select_routine']
exec(compile(ast.Module(body=[method],type_ignores=[]),'voice_smart_home','exec'),namespace)
class VoiceHandoffTests(unittest.IsolatedAsyncioTestCase):
    def setup_view(self,enabled=True,bound=True):
        return SimpleNamespace(allow_voice_smart_home=enabled,
            hass=SimpleNamespace(data={'studio_panel_lab':{'echo_bindings':{'device':'media_player.test'} if bound else {}}},async_create_task=lambda coro:coro.close()),
            relay_alexa_command=AsyncMock(),json=lambda data:data)
    def request(self,verb,target):
        return SimpleNamespace(query={'device':'device'},content_type='application/json',content_length=150,json=AsyncMock(return_value={'verb':verb,'target':target}))
    async def test_all_supported_actions_are_handed_to_alexa(self):
        verbs=['open','close','turn on','turn off','set','run','start','lock','volume up on','volume down on','raise','lower','increase','decrease','dim','brighten','stop','pause','resume','activate']
        for verb in verbs:
            with self.subTest(verb=verb):
                view=self.setup_view()
                result=await namespace['voice_smart_home'](view,self.request(verb,'device only known to Alexa'))
                self.assertTrue(result['chime'])
                view.relay_alexa_command.assert_called_once_with('media_player.test',verb+' device only known to Alexa',reopen_dashboard=True,reopen_delay=0.5 if verb.startswith('volume ') else 3)
    async def test_disabled_and_unregistered_requests_are_rejected(self):
        for view in [self.setup_view(enabled=False),self.setup_view(bound=False)]:
            with self.assertRaises(web.HTTPForbidden):await namespace['voice_smart_home'](view,self.request('turn off','lamp'))
            view.relay_alexa_command.assert_not_called()
    async def test_unlock_disarm_and_chained_or_malformed_requests_are_rejected(self):
        for verb,target in [('unlock','door'),('disarm','alarm'),('open','door and then unlock garage'),('set','alarm to disarm'),('turn on','lamp; unlock door'),('turn off',''),('set','x'*121)]:
            view=self.setup_view()
            with self.subTest(verb=verb,target=target):
                with self.assertRaises(web.HTTPBadRequest):await namespace['voice_smart_home'](view,self.request(verb,target))
                view.relay_alexa_command.assert_not_called()

    async def test_direct_success_never_relays(self):
        view=self.setup_view()
        view.hass.data['studio_panel_lab']['voice_control']={'provider':'home_assistant','entities':['cover.test']}
        namespace['execute_direct_voice'].reset_mock()
        namespace['execute_direct_voice'].return_value='cover.test'
        namespace['execute_direct_voice'].side_effect=None
        result=await namespace['voice_smart_home'](view,self.request('open','Kitchen curtains'))
        self.assertEqual(result['entity_id'],'cover.test')
        view.relay_alexa_command.assert_not_called()
    async def test_direct_failure_never_relays(self):
        view=self.setup_view()
        view.hass.data['studio_panel_lab']['voice_control']={'provider':'home_assistant','entities':[]}
        namespace['execute_direct_voice'].side_effect=ValueError('No selected entity')
        try:
            result=await namespace['voice_smart_home'](view,self.request('open','Kitchen curtains'))
            self.assertFalse(result['queued'])
            self.assertEqual(result['error'],'No selected entity')
            view.relay_alexa_command.assert_not_called()
        finally:
            namespace['execute_direct_voice'].side_effect=None

    async def test_known_room_routines_never_relay_under_broad_intents(self):
        for verb in ['run', 'start', 'activate', 'turn on', 'set']:
            with self.subTest(verb=verb):
                view = self.setup_view()
                dining = {'phrase': 'Chill out mode', 'echo_show': 'media_player.test', 'steps': []}
                other = {'phrase': 'Chill out mode', 'echo_show': 'media_player.other', 'steps': []}
                view.hass.data['studio_panel_lab']['routines'] = {'dining': dining, 'other': other}
                namespace['execute_routine'].reset_mock()
                result = await namespace['voice_smart_home'](view, self.request(verb, 'chill out mode'))
                self.assertEqual(result['provider'], 'studio_panel_lab')
                self.assertTrue(result['queued'])
                namespace['execute_routine'].assert_awaited_once_with(view.hass, dining, namespace['routine_service'])
                view.relay_alexa_command.assert_not_called()

    async def test_routine_from_another_room_never_relays(self):
        view = self.setup_view()
        view.hass.data['studio_panel_lab']['routines'] = {'other': {
            'phrase': 'Chill out mode', 'echo_show': 'media_player.other', 'steps': []}}
        result = await namespace['voice_smart_home'](view, self.request('run', 'chill out mode'))
        self.assertFalse(result['queued'])
        view.relay_alexa_command.assert_not_called()


# Exercise the actual voice endpoint and relay together, without contacting Alexa.
import asyncio
from unittest.mock import Mock
playback_method=next(n for node in module.body if isinstance(node,ast.ClassDef) for n in node.body if isinstance(n,ast.AsyncFunctionDef) and n.name=='voice_playback')
relay_method=next(n for node in module.body if isinstance(node,ast.ClassDef) for n in node.body if isinstance(n,ast.AsyncFunctionDef) and n.name=='relay_alexa_command')

class PlaylistReturnTests(unittest.IsolatedAsyncioTestCase):
    async def run_request(self, action='play', hold=False, enabled=True, bound=True, fail=False):
        tasks=[]
        services=SimpleNamespace(async_call=AsyncMock(side_effect=RuntimeError('relay failed') if fail else None))
        def queue(coro):
            tasks.append(asyncio.create_task(coro))
        ns={'web':web,'re':re,'DOMAIN':'studio_panel_lab','HomeAssistantError':RuntimeError,
            'display_chimes':lambda runtime,echo:{'music':True},'show_chime':AsyncMock(return_value=False),
            'asyncio':SimpleNamespace(sleep=AsyncMock()),'_LOGGER':Mock()}
        exec(compile(ast.Module(body=[playback_method,relay_method],type_ignores=[]),'playlist_return','exec'),ns)
        view=SimpleNamespace(allow_voice_music=enabled,spotify_entity=None,json=lambda data:data,
            hass=SimpleNamespace(services=services,async_create_task=queue,data={'studio_panel_lab':{
                'echo_bindings':{'device':'media_player.test_show'} if bound else {},
                'youtube':SimpleNamespace(active=lambda echo:hold)}}))
        view.relay_alexa_command=lambda *a,**kw:ns['relay_alexa_command'](view,*a,**kw)
        req=SimpleNamespace(query={'device':'device'},content_type='application/json',content_length=80,
            json=AsyncMock(return_value={'query':'test playlist','action':action}))
        try:
            result=await ns['voice_playback'](view,req,'music')
            if tasks:await asyncio.gather(*tasks)
            return result,services.async_call.call_args_list,ns
        finally:
            for task in tasks:
                if not task.done():task.cancel()

    async def test_play_and_shuffle_reopen_the_originating_show(self):
        for action in ['play','shuffle']:
            with self.subTest(action=action):
                result,calls,ns=await self.run_request(action)
                self.assertTrue(result['queued'])
                self.assertEqual(len(calls),2)
                self.assertEqual(calls[0].args[2]['media']['media_content_id'],action+' test playlist')
                self.assertEqual(calls[1].args[2]['media']['media_content_id'],'open studio panel lab')
                self.assertTrue(all(c.args[2]['entity_id']=='media_player.test_show' for c in calls))
                self.assertEqual([c.args[0] for c in ns['asyncio'].sleep.call_args_list],[0.35,3])

    async def test_youtube_hold_suppresses_the_return(self):
        _,calls,_=await self.run_request(hold=True)
        self.assertEqual(len(calls),1)
        self.assertEqual(calls[0].args[2]['media']['media_content_id'],'play test playlist')

    async def test_disabled_or_unregistered_requests_never_dispatch(self):
        for kw in [{'enabled':False},{'bound':False}]:
            with self.subTest(kw=kw):
                with self.assertRaises(web.HTTPForbidden):await self.run_request(**kw)

    async def test_failed_music_dispatch_does_not_send_an_extra_command(self):
        _,calls,_=await self.run_request(fail=True)
        self.assertEqual(len(calls),1)
