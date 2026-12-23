"""Acknowledgements target the registered Show without changing music routing."""
import ast
import asyncio
import logging
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace, ModuleType
from unittest.mock import AsyncMock, patch

source = ast.parse((Path(__file__).parents[1] / 'custom_components/studio_panel_lab/__init__.py').read_text())
function = next(n for n in source.body if isinstance(n, ast.AsyncFunctionDef) and n.name == 'show_chime')
ns = {'asyncio': asyncio, 'BASE_PATH': '/api/studio_panel_lab', 'DOMAIN': 'studio_panel_lab', '_LOGGER': logging.getLogger(__name__)}
exec(compile(ast.Module(body=[function], type_ignores=[]), 'acknowledgements', 'exec'), ns)

class ChimeTests(unittest.IsolatedAsyncioTestCase):
    async def test_tone_targets_only_show_and_suppresses_duplicate(self):
        tasks = []
        services = SimpleNamespace(has_service=lambda *args: True, async_call=AsyncMock())
        def schedule(coro):
            tasks.append(asyncio.create_task(coro))
            return tasks[-1]
        hass = SimpleNamespace(services=services, async_create_task=schedule)
        network = ModuleType('homeassistant.helpers.network')
        network.get_url = lambda *args, **kwargs: 'https://example.com'
        network.NoURLAvailableError = RuntimeError
        with patch.dict(sys.modules, {'homeassistant.helpers.network': network}), patch.object(
                asyncio, 'sleep', wraps=asyncio.sleep) as sleep:
            result = await ns['show_chime'](hass, 'media_player.test_show', True)
            self.assertFalse(result)
            self.assertEqual(len(tasks), 1)
            services.async_call.assert_awaited_once()
            await tasks[0]
            self.assertFalse(any(call.args[0] > 0 for call in sleep.await_args_list))
        args = services.async_call.call_args
        self.assertEqual(args.args[:2], ('notify', 'alexa_media'))
        data = args.args[2]
        self.assertEqual(data['target'], ['media_player.test_show'])
        self.assertEqual(data['data'], {'type': 'tts'})
        self.assertIn('/skill_audio/processing3.mp3', data['message'])
        services.async_call.assert_awaited_once()

    async def test_disabled_never_schedules_audio(self):
        hass = SimpleNamespace(async_create_task=lambda coro: self.fail('Disabled chime scheduled'))
        self.assertFalse(await ns['show_chime'](hass, 'media_player.test_show', False))

    async def test_missing_alexa_media_keeps_skill_audio_fallback(self):
        hass = SimpleNamespace(services=SimpleNamespace(has_service=lambda *args: False))
        self.assertTrue(await ns['show_chime'](hass, 'media_player.test_show', True))

    async def test_legacy_host_keeps_original_skill_audio(self):
        hass = SimpleNamespace(services=SimpleNamespace(has_service=lambda *args: True),
            data={'studio_panel_lab': {'recovery': SimpleNamespace(config={'check_local_host': False})}})
        self.assertTrue(await ns['show_chime'](hass, 'media_player.test_show', True))

    async def test_missing_public_url_keeps_skill_audio_fallback(self):
        network = ModuleType('homeassistant.helpers.network')
        network.NoURLAvailableError = RuntimeError
        def unavailable(*args, **kwargs):
            raise RuntimeError()
        network.get_url = unavailable
        hass = SimpleNamespace(services=SimpleNamespace(has_service=lambda *args: True))
        with patch.dict(sys.modules, {'homeassistant.helpers.network': network}):
            self.assertTrue(await ns['show_chime'](hass, 'media_player.test_show', True))

if __name__ == '__main__':
    unittest.main()
