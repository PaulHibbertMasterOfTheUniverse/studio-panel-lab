"""Exercise the real display endpoint without Home Assistant or Echo traffic."""
import ast
import json
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, Mock
from aiohttp import web

module = ast.parse((Path(__file__).parents[1] / 'custom_components/studio_panel_lab/__init__.py').read_text())
# Populate the actual runtime key chosen by setup so a mismatched lookup cannot pass.
guard_key = next(ast.literal_eval(n.targets[0].slice) for n in ast.walk(module)
                 if isinstance(n, ast.Assign) and isinstance(n.targets[0], ast.Subscript)
                 and isinstance(n.value, ast.Call) and isinstance(n.value.func, ast.Name)
                 and n.value.func.id == 'RecoveryGuard')
method = next(n for cls in module.body if isinstance(cls, ast.ClassDef)
              for n in cls.body if isinstance(n, ast.AsyncFunctionDef) and n.name == 'post')
namespace = {'json': json, 'web': web, 'DOMAIN': 'studio_panel_lab',
             'display_chimes': lambda runtime, echo: {}}
exec(compile(ast.Module(body=[method], type_ignores=[]), 'display_endpoint', 'exec'), namespace)

class ReportTests(unittest.IsolatedAsyncioTestCase):
    async def test_valid_reports_acknowledge_only_bound_origin(self):
        for bound in (True, False):
            for visibility in ('foreground', 'background', 'hidden'):
                with self.subTest(bound=bound, visibility=visibility):
                    guard = SimpleNamespace(dashboard_reported=AsyncMock())
                    runtime = {'echo_bindings': {'device': 'media_player.test'} if bound else {},
                               'display_bindings': {'device': 'sensor.test'}, guard_key: guard}
                    view = SimpleNamespace(authenticate=Mock(), display_sensor=lambda request: 'sensor.test',
                        requested_page=lambda sensor: None, pending_layout=lambda sensor: None,
                        hass=SimpleNamespace(data={'studio_panel_lab': runtime},
                            states=SimpleNamespace(get=lambda sensor: None, async_set=Mock())), json=lambda data: data)
                    request = SimpleNamespace(query={'device': 'device'}, content=SimpleNamespace(
                        read=AsyncMock(return_value=json.dumps({'visibility': visibility, 'page': 0}).encode())))
                    await namespace['post'](view, request, 'display', 'lab')
                    view.authenticate.assert_called_once_with(request)
                    attributes = view.hass.states.async_set.call_args.args[2]
                    self.assertEqual(attributes['registered_echo'], 'media_player.test' if bound else None)
                    if bound:
                        guard.dashboard_reported.assert_awaited_once_with('media_player.test', visibility)
                    else:
                        guard.dashboard_reported.assert_not_awaited()
