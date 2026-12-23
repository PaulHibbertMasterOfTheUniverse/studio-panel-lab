"""Validate native Alexa handoffs without dispatching any device commands."""
import ast
import asyncio
from pathlib import Path
import re
import runpy
from types import SimpleNamespace
import unittest
from unittest.mock import ANY, AsyncMock, Mock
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
                namespace['execute_routine'].assert_awaited_once_with(view.hass, dining, namespace['routine_service'], before_dispatch=ANY)
                view.relay_alexa_command.assert_not_called()

    async def test_routine_from_another_room_never_relays(self):
        view = self.setup_view()
        view.hass.data['studio_panel_lab']['routines'] = {'other': {
            'phrase': 'Chill out mode', 'echo_show': 'media_player.other', 'steps': []}}
        result = await namespace['voice_smart_home'](view, self.request('run', 'chill out mode'))
        self.assertFalse(result['queued'])
        view.relay_alexa_command.assert_not_called()


# Exercise the actual voice endpoint and relay together, without contacting Alexa.
music_query = runpy.run_path(str(Path(__file__).parents[1] / 'custom_components/studio_panel_lab/music_routing.py'))['music_query']
methods = [n for node in module.body if isinstance(node, ast.ClassDef) and node.name == 'PanelView'
           for n in node.body if getattr(n, 'name', '') in {
               'voice_playback', 'voice_music_player', 'layout', 'playback_targets', 'relay_alexa_command'}]


class DotAliasTests(unittest.TestCase):
    def test_preserve_titles_and_providers(self):
        for query, expected in [
                ('music on the Dot', 'music'), ('music ON MY ECHO DOT.', 'music'),
                ('music on Dot', 'music'), ('jazz on Echo Dot on Spotify', 'jazz on Spotify'),
                ('jazz on Spotify on the dot', 'jazz on Spotify'), ('On the Dot Blues', 'On the Dot Blues'),
                ('Nine on the Dot live', 'Nine on the Dot live'), ('Music on the Dotty', 'Music on the Dotty'),
                ('The Dot', 'The Dot'), ('music on the west speaker', 'music on the west speaker')]:
            with self.subTest(query=query):
                self.assertEqual(music_query(query, 'Test Echo Dot'), expected)

    def test_unverified_dot_or_empty_request_cannot_reach_alexa(self):
        for speaker in ('', 'East Echo Show', 'Dotty'):
            with self.subTest(speaker=speaker), self.assertRaises(ValueError):
                music_query('music on the dot', speaker)
        for query in ('on my dot', 'music on the Dot on the Dot'):
            with self.subTest(query=query), self.assertRaises(ValueError):
                music_query(query, 'East Echo Dot')


class PlaylistReturnTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.registry = {}
        self.states = {}
        self.layouts = {'sensor.test': {}, 'sensor.other': {}}
        self.holds = set()
        self.runtime = {
            'echo_bindings': {'device': 'media_player.test_show', 'other': 'media_player.other_show'},
            'display_bindings': {'device': 'sensor.test', 'other': 'sensor.other'},
            'layouts': self.layouts, 'youtube': SimpleNamespace(active=self.holds.__contains__),
        }
        self.service = AsyncMock()
        self.chime = AsyncMock(return_value=False)
        self.tasks = []
        self.ns = {
            'web': web, 're': re, 'DOMAIN': 'studio_panel_lab', 'HomeAssistantError': RuntimeError,
            'display_chimes': lambda runtime, echo: {'music': True}, 'show_chime': self.chime,
            'asyncio': SimpleNamespace(sleep=AsyncMock()), '_LOGGER': Mock(), 'music_query': music_query,
            'er': SimpleNamespace(async_get=lambda hass: SimpleNamespace(async_get=self.registry.get)),
        }
        exec(compile(ast.Module(body=methods, type_ignores=[]), 'playlist_return', 'exec'), self.ns)
        self.view = type('TestPanel', (), {method.name: self.ns[method.name] for method in methods})()
        self.view.json = lambda data: data
        self.view.spotify_entity = None
        self.view.hass = SimpleNamespace(
            services=SimpleNamespace(async_call=self.service, has_service=lambda *args: True), states=SimpleNamespace(get=self.states.get),
            async_create_task=lambda coro: self.tasks.append(asyncio.create_task(coro)),
            data={'studio_panel_lab': self.runtime},
        )

    def speaker(self, room, platform='alexa_media', state='idle', name='Test Echo Dot'):
        player = f'media_player.{room}_speaker'
        self.layouts[f'sensor.{room}'] = {'spotify_player': player,
            'volume_player': 'media_player.unrelated_dot', 'spotify_connect_name': 'Connect identifier'}
        self.states[player] = SimpleNamespace(name=name, state=state)
        self.registry[player] = SimpleNamespace(platform=platform)
        return player

    async def run_request(self, action='play', hold=False, enabled=True, bound=True, fail=False,
                          query='test playlist', device='device', operation='music'):
        self.view.allow_voice_music = enabled
        if hold:
            self.holds.add('media_player.test_show')
        self.service.reset_mock()
        self.chime.reset_mock()
        self.ns['asyncio'].sleep.reset_mock()
        self.service.side_effect = RuntimeError('relay failed') if fail else None
        payload = {'action': action}
        if query is not None:
            payload['query'] = query
        req = SimpleNamespace(query={'device': device if bound else 'unregistered'},
                              content_type='application/json', content_length=80,
                              json=AsyncMock(return_value=payload))
        try:
            result = await self.view.voice_playback(req, operation)
            if self.tasks:
                await asyncio.gather(*self.tasks)
            return result, self.service.call_args_list, self.ns
        finally:
            for task in self.tasks:
                if not task.done():
                    task.cancel()
            self.tasks.clear()

    async def test_different_shows_use_their_own_speakers_and_reopen_only_the_origin(self):
        self.speaker('test')
        self.speaker('other')
        for device, room in [('device', 'test'), ('other', 'other')]:
            for action, query, expected in [
                    ('shuffle', 'music', 'shuffle music'), ('play', 'music on the Dot', 'play music'),
                    ('play', 'Jazz on the Echo Dot on Spotify', 'play Jazz on Spotify')]:
                with self.subTest(device=device, query=query):
                    _, calls, _ = await self.run_request(action, query=query, device=device)
                    show = f'media_player.{room}_show'
                    self.assertEqual([(c.args[2]['entity_id'], c.args[2]['media']['media_content_id'])
                                      for c in calls], [
                        (f'media_player.{room}_speaker', expected), (show, 'open studio panel lab')])
                    self.chime.assert_awaited_once_with(self.view.hass, show, True, sound='padd_3.mp3')

    async def test_explicit_dot_requires_an_available_configured_alexa_dot(self):
        for platform, name in [('alexa_media', 'Test Show'), ('other', 'Test Dot')]:
            self.speaker('test', platform=platform, name=name)
            with self.assertRaises(web.HTTPConflict):
                await self.run_request(query='music on the Dot')
            self.service.assert_not_called()
            self.chime.assert_not_called()
        self.layouts['sensor.test'] = {}
        with self.assertRaises(web.HTTPConflict):
            await self.run_request(query='music on the Dot')
        self.service.assert_not_called()

    async def test_unavailable_mapping_does_not_fall_back_to_another_speaker(self):
        for issue in ['unknown', 'unavailable', 'missing', 'unregistered']:
            player = self.speaker('test', state=issue)
            if issue == 'missing':
                self.states.pop(player)
            if issue == 'unregistered':
                self.registry.pop(player)
            with self.subTest(issue=issue), self.assertRaises(web.HTTPConflict):
                await self.run_request('shuffle', query='music')
            self.service.assert_not_called()
            self.chime.assert_not_called()

    async def test_separate_player_transport_hold_and_failed_dispatch(self):
        player = self.speaker('test')
        _, calls, _ = await self.run_request('pause', query=None, hold=True)
        self.assertEqual(len(calls), 1)
        self.assertEqual(calls[0].args[2]['entity_id'], player)
        self.assertEqual(calls[0].args[2]['media']['media_content_id'], 'pause music')
        _, calls, _ = await self.run_request(operation='pause')
        self.assertEqual(calls[0].args, ('media_player', 'media_pause', {'entity_id': player}))
        self.holds.clear()
        _, calls, _ = await self.run_request(fail=True)
        self.assertEqual(len(calls), 1)
        self.assertEqual(calls[0].args[2]['entity_id'], player)

    async def test_spotify_only_speaker_preserves_direct_transport_and_show_relay(self):
        self.speaker('test', platform='other')
        self.view.spotify_entity = 'media_player.spotify'
        self.states[self.view.spotify_entity] = SimpleNamespace(
            state='playing', attributes={'source': 'Connect identifier'})
        _, calls, _ = await self.run_request('next', query=None)
        self.assertEqual(len(calls), 1)
        self.assertEqual(calls[0].args[:2], ('spotifyplus', 'player_media_skip_next'))
        _, calls, _ = await self.run_request()
        self.assertEqual([c.args[2]['entity_id'] for c in calls], ['media_player.test_show'] * 2)

    async def test_direct_transport_targets_only_the_matching_connect_speaker(self):
        self.speaker('test')
        self.view.spotify_entity = 'media_player.spotify'
        self.layouts['sensor.test']['spotify_connect_name'] = "  EAST'S DOT  "
        self.states[self.view.spotify_entity] = SimpleNamespace(
            state='playing', attributes={'source': 'East’s Dot', 'source_list': ['East’s Dot', 'West Dot']})
        for action, service in [('next', 'player_media_skip_next'), ('previous', 'player_media_skip_previous'),
                                ('pause', 'player_media_pause')]:
            with self.subTest(action=action):
                result, calls, _ = await self.run_request(action, query=None)
                self.assertTrue(result['handled'])
                self.assertEqual(len(calls), 1)
                self.assertEqual(calls[0].args, ('spotifyplus', service, {
                    'entity_id': self.view.spotify_entity, 'device_id': 'East’s Dot', 'delay': 0}))

    async def test_wrong_room_lookalike_and_ambiguous_names_skip_direct_transport(self):
        player = self.speaker('test')
        self.view.spotify_entity = 'media_player.spotify'
        for target, source, others in [
                ('East Dot', 'West Dot', []), ('East-Dot', 'East Dot', []),
                ('East Dot', 'EastDot', []), ('寝室', '台所', []), (' ', ' ', []),
                ('*', '*', []), ('East Dot', 'East Dot', ['EAST DOT'])]:
            self.layouts['sensor.test']['spotify_connect_name'] = target
            self.states[self.view.spotify_entity] = SimpleNamespace(
                state='playing', attributes={'source': source, 'source_list': [source, *others]})
            for action in ('next', 'previous', 'pause'):
                with self.subTest(target=target, source=source, action=action):
                    _, calls, _ = await self.run_request(action, query=None)
                    self.assertEqual([(c.args[0], c.args[2]['entity_id']) for c in calls], [
                        ('media_player', player), ('media_player', 'media_player.test_show')])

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
