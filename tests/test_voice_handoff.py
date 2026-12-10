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
namespace={'web':web,'re':re,'DOMAIN':'studio_panel_lab','display_chimes':lambda runtime,echo:{'smart_home':True},'execute_direct_voice':AsyncMock(),'HomeAssistantError':RuntimeError}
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
