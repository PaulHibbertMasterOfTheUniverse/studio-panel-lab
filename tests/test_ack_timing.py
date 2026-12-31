"""Exercise the voice bridge with a notification that cannot finish until released."""
import ast
import asyncio
import json
from pathlib import Path
import re
import runpy
import sys
from types import SimpleNamespace as NS
import unittest
from unittest.mock import AsyncMock, Mock, patch

from aiohttp import web

ROOT = Path(__file__).parents[1] / 'custom_components/studio_panel_lab'
DOMAIN = 'studio_panel_lab'
SHOW = 'media_player.test_show'
DOT = 'media_player.test_dot'
SPOTIFY = 'media_player.spotify'
ROUTINE = {'phrase': 'Movie mode'}
ACTIVATE = {'verb': 'activate', 'target': 'Movie mode'}
LIGHT = {'verb': 'turn on', 'target': 'Desk lamp'}


def voice_view(hass, registry):
    # Exercise the installed request handlers and validation code without loading HA.
    module = ast.parse((ROOT / '__init__.py').read_text())
    view = next(n for n in module.body if isinstance(n, ast.ClassDef) and n.name == 'PanelView')
    methods = [n for n in view.body if getattr(n, 'name', '') in {
        'post', 'voice_playback', 'voice_music_player', 'playback_targets', 'layout',
        'relay_alexa_command', 'voice_smart_home'}]
    helpers = [n for n in module.body if getattr(n, 'name', '') in {
        'routine_service', 'routine_key', 'show_chime', 'display_chimes'}]
    actions = next(n for n in module.body if isinstance(n, ast.Assign)
                   and getattr(n.targets[0], 'id', '') == 'ROUTINE_ACTIONS')
    constants = [n for n in module.body if isinstance(n, ast.Assign)
                 and getattr(n.targets[0], 'id', '') in {'MEDIA_ACTIONS', 'FIELDS'}]
    routines = runpy.run_path(str(ROOT / 'routines.py'))
    namespace = dict(DOMAIN=DOMAIN, BASE_PATH='/api/test', web=web, _LOGGER=Mock(),
                     HomeAssistantError=RuntimeError, er=registry, json=json, re=re,
                     asyncio=NS(sleep=lambda delay: asyncio.sleep(0)),
                     execute_direct_voice=runpy.run_path(str(ROOT / 'direct_voice.py'))['execute'],
                     music_query=runpy.run_path(str(ROOT / 'music_routing.py'))['music_query'],
                     select_routine=routines['select_routine'], execute_routine=routines['execute_routine'])
    exec(compile(ast.Module(body=[actions, *constants, *helpers, *methods], type_ignores=[]),
                 'voice_timing', 'exec'), namespace)
    panel = type('Panel', (), {n.name: namespace[n.name] for n in methods})()
    panel.hass = hass
    panel.allow_voice_smart_home = panel.allow_voice_music = True
    panel.spotify_entity = SPOTIFY
    panel.authenticate = lambda request: None
    panel.json = lambda data: data
    return panel


class AckTimingTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.events = []
        self.tasks = []
        self.release = asyncio.Event()
        self.missing = set()
        self.fail_domain = None
        self.states = {
            'light.desk': NS(state='off', attributes={'friendly_name': 'Desk lamp'}),
            'switch.screen': NS(state='off', attributes={}),
            DOT: NS(name='Test Echo Dot', state='idle'),
            SPOTIFY: NS(state='playing', attributes={'source': 'Test Echo Dot'}),
        }
        self.runtime = {
            'echo_bindings': {'origin': SHOW}, 'display_bindings': {'origin': 'sensor.test'},
            'layouts': {'sensor.test': {'spotify_player': DOT}},
            'routines': {'movie': {**ROUTINE, 'echo_show': SHOW, 'steps': [
                {'entity_id': 'light.desk', 'action': 'turn_off'},
                {'entity_id': 'switch.screen', 'action': 'turn_on'},
            ]}},
            'voice_control': {'provider': 'home_assistant', 'entities': ['light.desk']},
        }
        registry = NS(async_get=lambda hass: NS(async_get=lambda entity: NS(platform='alexa_media')))
        network = NS(get_url=lambda *a, **kw: 'https://example.invalid', NoURLAvailableError=RuntimeError)
        modules = patch.dict(sys.modules, {
            'homeassistant.helpers': NS(entity_registry=registry),
            'homeassistant.helpers.network': network,
        })
        modules.start()
        self.addCleanup(modules.stop)
        services = NS(has_service=lambda domain, service: (domain, service) not in self.missing,
                      async_call=self.service)
        hass = NS(data={DOMAIN: self.runtime}, services=services, states=NS(get=self.states.get),
                  async_create_task=self.schedule)
        self.view = voice_view(hass, registry)

    def schedule(self, coro):
        task = asyncio.create_task(coro)
        self.tasks.append(task)
        return task

    async def asyncTearDown(self):
        self.release.set()
        await asyncio.gather(*self.tasks)

    async def service(self, domain, service, data, *, blocking, return_response=False):
        if domain == 'notify':
            self.events.append((domain, service, data['target'], data['message'].split('/skill_audio/')[1].split('"')[0]))
            if self.fail_domain != domain:
                await self.release.wait()
        else:
            self.events.append((domain, service, data['entity_id'], data.get('media', {}).get('media_content_id')))
        if self.fail_domain == domain:
            raise RuntimeError('Service failed')

    async def send(self, name, payload):
        request = NS(query={'device': 'origin'}, content_type='application/json', content_length=80,
                     content=NS(read=AsyncMock(return_value=json.dumps(payload).encode())),
                     json=AsyncMock(return_value=payload))
        # A request waiting on notify would deadlock here. Only await relay
        # tasks, leaving the audio request blocked until teardown.
        result = await asyncio.wait_for(self.view.post(request, 'voice', name), 1)
        relays = [t for t in self.tasks if t.get_coro().__name__ == 'relay_alexa_command']
        if relays:
            await asyncio.wait_for(asyncio.gather(*relays), 1)
        self.assertIs(result['chime'], False)
        return result

    def tone(self, music=False):
        return ('notify', 'alexa_media', [SHOW], 'padd_3.mp3' if music else 'processing3.mp3')

    async def test_both_routine_routes_start_one_tone_before_ordered_steps(self):
        for route, payload in [('routine', ROUTINE), ('smart_home', ACTIVATE)]:
            with self.subTest(route=route):
                self.events.clear()
                await self.send(route, payload)
                self.assertEqual(self.events, [self.tone(), ('light', 'turn_off', 'light.desk', None),
                                               ('switch', 'turn_on', 'switch.screen', None)])

    async def test_direct_command_starts_while_notification_is_blocked(self):
        result = await self.send('smart_home', LIGHT)
        self.assertTrue(result['queued'])
        self.assertEqual(self.events, [self.tone(), ('light', 'turn_on', 'light.desk', None)])

    async def test_spotify_transport_starts_after_notification_dispatch(self):
        result = await self.send('music', {'action': 'next'})
        self.assertTrue(result['handled'])
        self.assertEqual(self.events, [self.tone(True), ('spotifyplus', 'player_media_skip_next', SPOTIFY, None)])

    async def test_relays_keep_their_own_speaker_and_return_only_to_show(self):
        self.runtime['voice_control'] = {'provider': 'alexa'}
        for route, payload, target, command in [
                ('smart_home', LIGHT, SHOW, 'turn on Desk lamp'),
                ('music', {'query': 'Jazz'}, DOT, 'play Jazz'),
                ('music', {'action': 'resume'}, DOT, 'resume music')]:
            with self.subTest(command=command):
                self.events.clear()
                await self.send(route, payload)
                self.assertEqual(self.events, [self.tone(route == 'music'),
                    ('media_player', 'play_media', target, command),
                    ('media_player', 'play_media', SHOW, 'open studio panel lab')])

    async def test_an_alert_suppresses_only_the_automatic_reopen(self):
        self.runtime['show_alerts'] = NS(in_focus=lambda echo: echo == SHOW)
        await self.send('music', {'query': 'Jazz'})
        self.assertEqual(self.events, [self.tone(True), ('media_player', 'play_media', DOT, 'play Jazz')])

    async def test_validation_errors_never_schedule_a_tone_or_partial_action(self):
        del self.states['switch.screen']
        for route, payload in [('routine', ROUTINE), ('smart_home', ACTIVATE)]:
            with self.assertRaises(web.HTTPConflict):
                await self.send(route, payload)
        self.missing.add(('light', 'turn_on'))
        self.assertFalse((await self.send('smart_home', LIGHT))['queued'])
        self.missing.add(('spotifyplus', 'player_media_skip_next'))
        with self.assertRaises((web.HTTPConflict, web.HTTPBadGateway, web.HTTPServiceUnavailable)):
            await self.send('music', {'action': 'next'})
        self.assertEqual(self.tasks, [])
        self.assertEqual(self.events, [])

    async def test_notification_failure_cannot_cancel_or_repeat_action(self):
        self.fail_domain = 'notify'
        self.assertTrue((await self.send('smart_home', LIGHT))['queued'])
        self.assertEqual(self.events, [self.tone(), ('light', 'turn_on', 'light.desk', None)])

    async def test_runtime_failure_does_not_retry_or_relay(self):
        self.fail_domain = 'light'
        result = await self.send('smart_home', LIGHT)
        self.assertFalse(result['queued'])
        self.assertIn('error', result)
        self.assertEqual(self.events, [self.tone(), ('light', 'turn_on', 'light.desk', None)])

    async def test_disabled_category_still_executes_once(self):
        self.runtime['chimes'] = {SHOW: {'smart_home': False, 'music': True}}
        await self.send('smart_home', LIGHT)
        self.assertEqual(self.events, [('light', 'turn_on', 'light.desk', None)])
        await self.send('music', {'action': 'pause'})
        self.assertEqual(self.events[1:], [self.tone(True), ('spotifyplus', 'player_media_pause', SPOTIFY, None)])

    async def test_missing_notification_service_preserves_skill_fallback(self):
        self.missing.add(('notify', 'alexa_media'))
        request = NS(query={'device': 'origin'}, content_type='application/json', content_length=80,
                     json=AsyncMock(return_value=LIGHT))
        result = await self.view.post(request, 'voice', 'smart_home')
        self.assertIs(result['chime'], True)
        self.assertFalse(self.tasks)
        self.assertEqual(self.events, [('light', 'turn_on', 'light.desk', None)])

    async def from_service(self, domain, action, entity, category=None, fingerprint='origin'):
        self.view.allowed = {('spotifyplus', 'player_transfer_playback'): {SPOTIFY}}
        self.runtime['layouts']['sensor.test']['controls'] = [{'entity_id': 'light.desk'}]
        self.view.media_entity = self.view.spotify_device = None
        query = {'device': fingerprint}
        if category is not None:
            query['voice_chime'] = category
        payload = json.dumps({'entity_id': entity}).encode()
        request = NS(query=query, content_length=len(payload), content=NS(read=AsyncMock(return_value=payload)))
        return await asyncio.wait_for(self.view.post(request, 'services', domain, action), 1)

    async def test_voice_service_fallback_and_resume_keep_touch_silent(self):
        for domain, action, entity, kind in [
                ('light', 'turn_on', 'light.desk', 'smart_home'),
                ('spotifyplus', 'player_transfer_playback', SPOTIFY, 'music')]:
            with self.subTest(domain=domain):
                self.events.clear()
                self.assertEqual(await self.from_service(domain, action, entity), {})
                self.assertEqual(self.events, [(domain, action, entity, None)])
                self.events.clear()
                result = await self.from_service(domain, action, entity, kind)
                self.assertEqual(result, {'chime': False})
                self.assertEqual(self.events, [self.tone(kind == 'music'), (domain, action, entity, None)])

    async def test_service_chime_does_not_bypass_scope_or_category_checks(self):
        for args, error in [
                (('light', 'turn_on', 'light.unknown', 'smart_home'), web.HTTPForbidden),
                (('light', 'turn_on', 'light.desk', 'music'), web.HTTPBadRequest),
                (('spotifyplus', 'player_transfer_playback', SPOTIFY, 'smart_home'), web.HTTPBadRequest),
                (('light', 'turn_on', 'light.desk', 'smart_home', 'unknown'), web.HTTPForbidden)]:
            with self.subTest(args=args), self.assertRaises(error):
                await self.from_service(*args)
        self.assertEqual(self.events, [])
        self.assertEqual(self.tasks, [])

    async def test_service_still_works_with_fallback_or_disabled_chime(self):
        self.missing.add(('notify', 'alexa_media'))
        self.assertEqual(await self.from_service('light', 'turn_on', 'light.desk', 'smart_home'), {'chime': True})
        self.runtime['chimes'] = {SHOW: {'smart_home': False}}
        self.assertEqual(await self.from_service('light', 'turn_on', 'light.desk', 'smart_home'), {'chime': False})
        self.assertEqual(self.events, [('light', 'turn_on', 'light.desk', None)] * 2)
