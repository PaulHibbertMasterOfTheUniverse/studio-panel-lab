"""Exercise the real registration service against fresh and existing installs."""
import ast
import asyncio
from pathlib import Path
from types import SimpleNamespace
import re
import unittest
from unittest.mock import AsyncMock

source = ast.parse((Path(__file__).parents[1] / 'custom_components/studio_panel_lab/__init__.py').read_text())
setup = next(n for n in source.body if isinstance(n, ast.AsyncFunctionDef) and n.name == 'async_setup')
method = next(n for n in setup.body if isinstance(n, ast.AsyncFunctionDef) and n.name == 'register_display')
class ValidationError(Exception): pass

class RegisterTests(unittest.IsolatedAsyncioTestCase):
    def fixture(self):
        display = 'sensor.studio_panel_lab_display'
        first, second = 'a' * 64, 'b' * 64
        echo, other = 'media_player.first_show', 'media_player.second_show'
        states = {echo: object(), other: object(), display+'_'+first: object(), display+'_'+second: object()}
        store = SimpleNamespace(async_save=AsyncMock())
        runtime = {'display_bindings':{}, 'echo_bindings':{}, 'page_requests':{}}
        ns = dict(re=re, ServiceValidationError=ValidationError, register_lock=asyncio.Lock(),
                  displays={}, echo_entity=echo, DISPLAY=display, runtime=runtime, sensors={}, store=store,
                  hass=SimpleNamespace(states=SimpleNamespace(get=states.get)))
        exec(compile(ast.Module(body=[method], type_ignores=[]),'register_display','exec'),ns)
        async def register(target, fingerprint):
            await ns['register_display'](SimpleNamespace(data={'echo_show':target,'fingerprint':fingerprint}))
        return register,ns,states,echo,other,first,second

    async def test_first_then_second_and_duplicate_binding(self):
        register,ns,states,echo,other,first,second = self.fixture()
        await register(echo, first)
        self.assertEqual(ns['runtime']['echo_bindings'][first], echo)
        self.assertEqual(ns['sensors'][echo], ns['DISPLAY'])
        ns['store'].async_save.assert_awaited_once_with({echo:first})
        await register(other, second)
        self.assertEqual(ns['runtime']['echo_bindings'][second], other)
        with self.assertRaisesRegex(ValidationError,'already registered'):
            await register(other, first)
        self.assertEqual(ns['displays'], {echo:first,other:second})

    async def test_default_must_be_first_and_failure_saves_nothing(self):
        register,ns,states,echo,other,first,second = self.fixture()
        with self.assertRaisesRegex(ValidationError,'default Echo'):
            await register(other, second)
        ns['store'].async_save.assert_not_awaited()
        self.assertEqual(ns['displays'], {})

    async def test_missing_discovery_and_invalid_fingerprint(self):
        register,ns,states,echo,other,first,second = self.fixture()
        states.pop(ns['DISPLAY']+'_'+first)
        with self.assertRaisesRegex(ValidationError,'Open the Lab'):
            await register(echo, first)
        with self.assertRaisesRegex(ValidationError,'fingerprint'):
            await register(echo, 'invalid')
        ns['store'].async_save.assert_not_awaited()
