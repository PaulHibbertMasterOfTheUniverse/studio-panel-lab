"""Circuit breaker tests: no real Echo commands or phone notifications."""
import ast
import asyncio
from datetime import datetime, timezone
from pathlib import Path
import types
import unittest
from unittest.mock import AsyncMock, Mock, patch

source = ast.parse((Path(__file__).parents[1] / 'custom_components/studio_panel_lab/recovery.py').read_text())
source.body = [n for n in source.body if not (isinstance(n, ast.ImportFrom) and n.module.startswith('homeassistant'))]
class Store:
    def __init__(self,*args): self.async_load=AsyncMock(return_value={});self.async_save=AsyncMock()
ns={'HomeAssistantView':object,'Store':Store}
exec(compile(source,'recovery.py','exec'),ns)
Guard=ns['RecoveryGuard']

class Tests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.states={echo:types.SimpleNamespace(state='idle',attributes={}) for echo in ['media_player.test','media_player.other']}
        self.hass=types.SimpleNamespace(states=types.SimpleNamespace(get=self.states.get,async_set=Mock()), services=types.SimpleNamespace(async_call=AsyncMock()))
        self.guard=Guard(self.hass,{}, {'media_player.test':'sensor.test','media_player.other':'sensor.other'},'http://skill:8080')
        self.guard.startup_until=0
        self.guard.startup_rearmed=True
        self.guard.probe=AsyncMock(return_value='')
        self.guard.notify=AsyncMock()
        self.echo='media_player.test'
    def foreground(self,echo='media_player.test'):
        self.states[self.guard.sensors[echo]]=types.SimpleNamespace(state='foreground', last_reported=datetime.now(timezone.utc))
    async def test_offline_pauses_without_launch_and_alerts_once(self):
        self.guard.probe.return_value='Cloud unavailable'
        for _ in range(5): await self.guard.request(self.echo)
        self.hass.services.async_call.assert_not_awaited()
        self.guard.notify.assert_awaited_once()
        self.assertEqual(self.guard.problem,'Cloud unavailable')
    async def test_two_healthy_checks_resume_no_forced_automation_enable(self):
        self.guard.probe.return_value='offline';await self.guard.check(force=True)
        self.guard.probe.return_value='';self.assertFalse(await self.guard.check(force=True))
        self.assertTrue(await self.guard.check(force=True))
        self.hass.services.async_call.assert_not_awaited()
        self.assertEqual(self.guard.notify.await_count,2)
    async def test_launch_once_then_pause_after_missing_checkin(self):
        await self.guard.request(self.echo)
        for _ in range(5):await self.guard.request(self.echo)
        self.assertEqual(self.hass.services.async_call.await_count,1)
        self.guard.pending[self.echo]-=91
        await self.guard.tick(None)
        self.assertIn(self.echo,self.guard.blocked)
        await self.guard.request(self.echo)
        self.assertEqual(self.hass.services.async_call.await_count,1)
        self.guard.notify.assert_awaited_once()
    async def test_fresh_dashboard_unblocks_only_addressed_echo(self):
        self.guard.blocked={self.echo:'failed','media_player.other':'failed'}
        self.foreground();await self.guard.tick(None)
        self.assertNotIn(self.echo,self.guard.blocked)
        self.assertIn('media_player.other',self.guard.blocked)
    async def test_success_is_retained_when_display_backgrounds_before_tick(self):
        await self.guard.request(self.echo)
        self.foreground()
        await self.guard.dashboard_reported(self.echo, 'foreground')
        self.states['sensor.test'].state = 'background'
        await self.guard.tick(None)
        self.assertFalse(self.guard.pending)
        self.assertFalse(self.guard.blocked)
        self.guard.notify.assert_not_awaited()

    async def test_report_unblocks_only_registered_origin_without_clearing_outage(self):
        self.guard.blocked = {self.echo: 'failed', 'media_player.other': 'failed'}
        self.guard.pending = {self.echo: 1, 'media_player.other': 1}
        self.guard.problem = 'cloud unavailable'
        await self.guard.dashboard_reported(self.echo, 'foreground')
        self.assertNotIn(self.echo, self.guard.blocked)
        self.assertNotIn(self.echo, self.guard.pending)
        self.assertIn('media_player.other', self.guard.blocked)
        self.assertIn('media_player.other', self.guard.pending)
        self.assertEqual(self.guard.problem, 'cloud unavailable')

    async def test_background_hidden_and_unregistered_reports_cannot_acknowledge(self):
        self.guard.pending[self.echo] = 1
        for visibility in ('background', 'hidden'):
            await self.guard.dashboard_reported(self.echo, visibility)
        await self.guard.dashboard_reported('media_player.unknown', 'foreground')
        self.assertEqual(self.guard.pending, {self.echo: 1})
        self.guard.store.async_save.assert_not_awaited()

    async def test_transport_exception_blocks_without_repeating(self):
        self.hass.services.async_call.side_effect=RuntimeError('private exception URL')
        await self.guard.request(self.echo);await self.guard.request(self.echo)
        self.assertEqual(self.hass.services.async_call.await_count,1)
        self.assertNotIn('private exception URL',str(self.guard.blocked))
    async def test_fresh_foreground_and_youtube_never_launch(self):
        self.foreground();await self.guard.request(self.echo)
        self.states.pop('sensor.test',None);self.guard.runtime['youtube']=types.SimpleNamespace(active=lambda echo:True)
        await self.guard.request(self.echo)
        self.hass.services.async_call.assert_not_awaited()
    async def test_outage_during_launch_does_not_prevent_automatic_resume(self):
        await self.guard.request(self.echo);self.guard.pending[self.echo]-=91
        self.guard.probe.return_value='cloud down';self.guard.checked=0
        await self.guard.tick(None)
        self.assertFalse(self.guard.pending);self.assertFalse(self.guard.blocked)
        self.guard.probe.return_value=''
        await self.guard.check(force=True);await self.guard.check(force=True)
        await self.guard.request(self.echo)
        self.assertEqual(self.hass.services.async_call.await_count,2)

    async def test_startup_pause_does_not_alert_until_home_assistant_running(self):
        self.hass.is_running=False;self.guard.probe.return_value='cloud not ready'
        await self.guard.check(force=True)
        self.assertTrue(self.guard.problem);self.guard.notify.assert_not_awaited()
        self.hass.is_running=True
        await self.guard.check(force=True)
        self.guard.notify.assert_awaited_once()

    async def test_pending_persisted_before_launch(self):
        async def launch(*args,**kwargs):
            saved=self.guard.store.async_save.call_args.args[0]
            self.assertIn(self.echo,saved['pending'])
        self.hass.services.async_call.side_effect=launch
        await self.guard.request(self.echo)
    async def test_notification_failure_cannot_break_guard(self):
        self.guard.config['notify_services']=['notify.mobile_app_test_phone']
        self.hass.services.async_call.side_effect=RuntimeError('offline')
        await Guard.notify(self.guard,'Offline')
        self.assertEqual(self.hass.services.async_call.await_count,2)
    async def test_concurrent_requests_only_launch_once(self):
        await asyncio.gather(*(self.guard.request(self.echo) for _ in range(10)))
        self.assertEqual(self.hass.services.async_call.await_count,1)
    async def test_youtube_started_during_launch_does_not_false_pause(self):
        await self.guard.request(self.echo);self.guard.pending[self.echo]-=91
        self.guard.runtime['youtube']=types.SimpleNamespace(active=lambda echo:True)
        await self.guard.tick(None)
        self.assertFalse(self.guard.blocked);self.assertFalse(self.guard.pending)

class EntryTests(Tests):
    def configure(self):
        self.guard.config={**self.guard.config,'recovery_automations':{self.echo:'automation.test'},'presence_sensors':{self.echo:'binary_sensor.room'}}
        self.states['automation.test']=types.SimpleNamespace(state='on')
    async def test_startup_grace_never_launches_early(self):
        self.guard.startup_until=float('inf')
        await self.guard.request(self.echo)
        self.hass.services.async_call.assert_not_awaited()
    async def test_startup_rearms_once_after_dependencies_settle(self):
        self.configure();self.guard.startup_rearmed=False;self.guard.blocked[self.echo]='old failure'
        await self.guard.tick(None)
        self.hass.services.async_call.assert_awaited_once()
        await self.guard.tick(None)
        self.hass.services.async_call.assert_awaited_once()
    async def test_room_entry_rearms_only_its_echo(self):
        self.configure();self.guard.blocked={self.echo:'failure','media_player.other':'failure'}
        event=types.SimpleNamespace(data={'entity_id':'binary_sensor.room','old_state':types.SimpleNamespace(state='off'),'new_state':types.SimpleNamespace(state='on')})
        await self.guard.state_changed(event)
        self.hass.services.async_call.assert_awaited_once()
        self.assertIn('media_player.other',self.guard.blocked)
    async def test_disabled_recovery_never_rearms_on_entry(self):
        self.configure();self.states['automation.test'].state='off'
        await self.guard.state_changed(types.SimpleNamespace(data={'entity_id':'binary_sensor.room','old_state':types.SimpleNamespace(state='off'),'new_state':types.SimpleNamespace(state='on')}))
        await self.guard.tick(None)
        self.hass.services.async_call.assert_not_awaited()
    async def test_unavailable_echo_is_not_marked_as_failed_launch(self):
        self.states[self.echo].state='unavailable'
        await self.guard.request(self.echo)
        self.assertFalse(self.guard.pending)
        self.hass.services.async_call.assert_not_awaited()
    async def test_reentry_does_not_override_youtube(self):
        self.configure();self.guard.blocked[self.echo]='failure'
        self.guard.runtime['youtube']=types.SimpleNamespace(active=lambda echo:True)
        await self.guard.request(self.echo,reason='presence')
        self.hass.services.async_call.assert_not_awaited()

class ConfigTests(unittest.TestCase):
    def test_private_credentials_and_non_https_rejected(self):
        for url in ['http://test','https://user:password@test','https://test/?token=secret']:
            with self.assertRaises(ValueError):ns['validate_config']({'public_url':url})
    def test_phone_targets_are_opt_in_and_scoped(self):
        self.assertEqual(ns['validate_config']({})['notify_services'],[])
        with self.assertRaises(ValueError):ns['validate_config']({'notify_services':['automation.turn_on']})

if __name__=='__main__': unittest.main()

class HttpTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        from aiohttp import ClientSession
        from aiohttp.test_utils import TestServer
        from aiohttp import web
        self.body=b'{"status":"ready"}'
        self.code=200
        async def health(request):return web.Response(body=self.body,status=self.code)
        app=web.Application();app.router.add_get('/health',health)
        self.server=TestServer(app);await self.server.start_server()
        self.session=ClientSession();ns['async_get_clientsession']=lambda hass:self.session
        self.guard=Guard(types.SimpleNamespace(),{}, {},str(self.server.make_url('')).rstrip('/'))
    async def asyncTearDown(self):
        await self.session.close();await self.server.close()
    async def test_backend_response_must_be_small_ready_json(self):
        self.assertEqual(await self.guard.local_problem(),'')
        for code,body in [(503,b'{}'),(200,b'<html>login</html>'),(200,b'x'*1000),(200,b'{"status":"unavailable"}')]:
            self.code,self.body=code,body
            self.assertTrue(await self.guard.local_problem())
    async def test_external_probe_and_health_endpoint(self):
        self.guard.config['public_url']='https://example.test'
        self.guard.ready_response=AsyncMock(side_effect=[True,False])
        self.assertIn('public',await self.guard.probe())
        view=ns['RecoveryHealthView'](self.guard)
        self.guard.local_problem=AsyncMock(return_value='offline')
        response=await view.get(None)
        self.assertEqual(response.status,503)
        self.assertNotIn('example',response.text)
