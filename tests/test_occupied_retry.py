"""Exercise occupied-room recovery without HA, devices or network calls."""
import ast
import asyncio
import unittest
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace as NS
from unittest.mock import AsyncMock, Mock

SRC = Path(__file__).parents[1] / 'custom_components/studio_panel_lab/recovery.py'
tree = ast.parse(SRC.read_text())
tree.body = [n for n in tree.body if not isinstance(n,(ast.Import,ast.ImportFrom)) or
             (isinstance(n,ast.Import) and n.names[0].name in ('logging','json','re','asyncio')) or
             (isinstance(n,ast.ImportFrom) and n.module in ('datetime','urllib.parse'))]
class Store:
    def __init__(self,*args):
        self.async_load=AsyncMock(return_value={})
        self.async_save=AsyncMock()
ns = {'HomeAssistantView':object,'Store':Store}
exec(compile(tree,'candidate','exec'),ns)
Guard = ns['RecoveryGuard']
E,F = 'media_player.test','media_player.other'
def state(value):
    return NS(state=value,attributes={})

class OccupiedRetryTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.now = 5000
        ns['time'] = NS(time=lambda: self.now, monotonic=lambda: self.now)
        self.states = {E:state('idle'),F:state('idle'),'automation.test':state('on'),
                       'binary_sensor.test':state('on'),'automation.other':state('on'),
                       'binary_sensor.other':state('on')}
        self.send = AsyncMock()
        self.hass = NS(is_running=True, states=NS(get=self.states.get,async_set=Mock()),services=NS(async_call=self.send))
        self.g = Guard(self.hass,{}, {E:'sensor.test',F:'sensor.other'},'http://test')
        self.g.startup_until = 0
        self.g.startup_rearmed = True
        self.g.probe = AsyncMock(return_value='')
        self.g.notify = AsyncMock()
        self.g.config = {**self.g.config,'recovery_automations':{E:'automation.test'},'presence_sensors':{E:'binary_sensor.test'}}
    async def expire(self):
        await self.g.request(E)
        self.now += 90
    def hold(self):
        self.g.runtime['youtube'] = NS(active=lambda echo:echo==E)
    async def test_blueprint_before_first_tick_preserves_launch_budget(self):
        self.g.startup_rearmed = False
        self.g.startup_until = self.now
        await self.g.request(E)
        self.send.assert_awaited_once()
        self.now += 1
        await self.g.tick(None)
        self.send.assert_awaited_once()
        self.now += 89
        await self.g.tick(None)
        self.assertEqual(self.send.await_count,2)
        self.now += 90
        await self.g.tick(None)
        self.assertEqual(self.send.await_count,2)
        self.assertIn(E,self.g.blocked)
        self.g.notify.assert_awaited_once()
    async def test_blueprint_rearms_inherited_launch_only_after_grace(self):
        self.g.startup_rearmed = False
        self.g.startup_until = self.now + 1
        self.g.pending[E] = self.now - 100
        await self.g.request(E)
        self.send.assert_not_awaited()
        self.assertFalse(self.g.startup_rearmed)
        self.now += 1
        await self.g.request(E)
        self.send.assert_awaited_once()
        self.assertNotIn(E,self.g.retried)
        await self.g.tick(None)
        self.send.assert_awaited_once()
    async def test_once_only_and_phone_once(self):
        await self.g.request(E)
        self.now += 89
        await self.g.tick(None)
        self.assertEqual(self.send.await_count,1)
        self.now += 1
        await self.g.tick(None)
        self.assertEqual(self.send.await_count,2)
        self.assertEqual(self.g.pending[E],self.now)
        self.g.notify.assert_not_awaited()
        self.now += 90
        for i in range(10):
            await self.g.tick(None)
            await self.g.request(E)
            self.now += 35
        self.assertIn(E,self.g.blocked)
        self.assertNotIn(E,self.g.pending)
        self.assertEqual(self.send.await_count,2)
        self.g.notify.assert_awaited_once()
    async def test_return_after_retry_keeps_dashboard_through_next_deadline(self):
        # A stale foreground label and a background report cannot confirm the retry.
        self.states['sensor.test'] = NS(state='foreground',
            last_reported=datetime.fromtimestamp(self.now - 20, timezone.utc))
        await self.expire()
        await self.g.tick(None)
        self.assertEqual(self.send.await_count, 2)
        await self.g.dashboard_reported(E, 'background')
        self.assertIn(E, self.g.pending)
        for step in range(36):
            self.now += 3
            self.states['sensor.test'].last_reported = datetime.fromtimestamp(self.now, timezone.utc)
            await self.g.dashboard_reported(E, 'foreground')
            await self.g.tick(None)
            self.assertTrue(self.g.fresh(E))
            self.assertFalse(self.g.blocked or self.g.pending or self.g.retried)
        self.assertEqual(self.send.await_count, 2)
        self.g.notify.assert_not_awaited()

    async def test_request_timeout_forces_probe_even_with_fresh_cache(self):
        await self.expire()
        self.g.checked = self.now
        await self.g.request(E)
        self.assertEqual(self.g.probe.await_count,2)
        self.assertEqual(self.send.await_count,2)
        self.now += 90
        await self.g.request(E)
        self.assertEqual(self.send.await_count,2)
        self.assertIn(E,self.g.blocked)
    async def test_confirmed_occupancy_required(self):
        for value in ('off','unknown','unavailable',None):
            with self.subTest(value=value):
                self.setUp()
                await self.expire()
                if value is None:
                    self.g.config['presence_sensors'] = {}
                else:
                    self.states['binary_sensor.test'].state = value
                await self.g.tick(None)
                self.assertIn(E,self.g.blocked)
                self.assertEqual(self.send.await_count,1)
    async def test_disabled_or_missing_automation(self):
        for value in ('off','unavailable',None):
            with self.subTest(value=value):
                self.setUp()
                await self.expire()
                if value is None:
                    self.g.config['recovery_automations'] = {}
                else:
                    self.states['automation.test'].state = value
                await self.g.tick(None)
                self.assertEqual(self.send.await_count,1)
                self.assertIn(E,self.g.blocked)
    async def test_only_idle_may_retry(self):
        for value in ('paused','playing','standby','buffering','off','unknown','unavailable',None):
            with self.subTest(value=value):
                self.setUp()
                await self.expire()
                if value is None:
                    self.states.pop(E)
                else:
                    self.states[E].state = value
                    self.states[E].attributes['media_content_type'] = 'music'
                await self.g.request(E)
                self.assertEqual(self.send.await_count,1)
                self.assertIn(E,self.g.blocked)
    async def test_foreground_or_youtube_never_retries(self):
        for cond in ('foreground','youtube'):
            with self.subTest(cond=cond):
                self.setUp()
                await self.expire()
                if cond == 'foreground':
                    self.states['sensor.test']=NS(state=cond,last_reported=datetime.fromtimestamp(self.now,timezone.utc))
                else:
                    self.hold()
                await self.g.tick(None)
                self.assertEqual(self.send.await_count,1)
                self.assertFalse(self.g.pending or self.g.blocked)
    async def test_cloud_failure_no_retry_no_false_launch_block(self):
        await self.expire()
        self.g.checked = self.now
        self.g.probe.return_value='cloud unavailable'
        await self.g.request(E)
        self.assertEqual(self.send.await_count,1)
        self.assertTrue(self.g.problem)
        self.assertFalse(self.g.pending or self.g.blocked)
        self.g.notify.assert_awaited_once()
    async def test_transport_error_never_retries(self):
        for failed_attempt in (1,2):
            with self.subTest(failed_attempt=failed_attempt):
                self.setUp()
                if failed_attempt == 2:
                    await self.expire()
                self.send.side_effect=RuntimeError('do not disclose')
                await self.g.request(E)
                self.now += 200
                await self.g.tick(None)
                self.assertIn(E,self.g.blocked)
                self.assertEqual(self.send.await_count,failed_attempt)
                self.g.notify.assert_awaited_once()
    async def test_concurrent_ticks_and_requests(self):
        await self.expire()
        async def delay():
            await asyncio.sleep(0)
            return ''
        self.g.probe.side_effect=delay
        await asyncio.gather(*[call for _ in range(12) for call in (self.g.tick(None),self.g.request(E))])
        self.assertEqual(self.send.await_count,2)
        self.now+=90
        await asyncio.gather(self.g.request(E),self.g.tick(None),self.g.request(E))
        self.assertEqual(self.send.await_count,2)
        self.g.notify.assert_awaited_once()
    async def test_report_during_health_probe_and_save(self):
        for first in (True,False):
            for place in ('probe','save'):
                with self.subTest(first=first,place=place):
                    self.setUp()
                    if not first:
                        await self.expire()
                    async def report(*_):
                        self.g.store.async_save.side_effect=None
                        await self.g.dashboard_reported(E,'foreground')
                        return ''
                    if place=='probe':
                        self.g.probe.side_effect=report
                    else:
                        self.g.store.async_save.side_effect=report
                    await self.g.request(E)
                    self.assertEqual(self.send.await_count,0 if first else 1)
                    self.assertFalse(self.g.pending or self.g.blocked)
    async def test_report_while_waiting_in_tick(self):
        await self.expire()
        async def report():
            await self.g.dashboard_reported(E,'foreground')
            return ''
        self.g.probe.side_effect=report
        await self.g.tick(None)
        self.assertEqual(self.send.await_count,1)
        self.assertFalse(self.g.pending or self.g.blocked)
    async def test_report_during_tick_before_first_attempt(self):
        async def report():
            await self.g.dashboard_reported(E,'foreground')
            return ''
        self.g.probe.side_effect=report
        await self.g.tick(None)
        self.send.assert_not_awaited()
    async def test_explicit_failed_health_result_fails_closed(self):
        await self.expire()
        self.g.check = AsyncMock(return_value=False)
        await self.g.request(E)
        self.g.check.assert_awaited_once_with(force=True)
        self.assertEqual(self.send.await_count,1)
    async def test_second_timeout_ack_during_block_save_suppresses_alert(self):
        await self.expire()
        await self.g.request(E)
        self.now+=90
        async def report(*_):
            self.g.store.async_save.side_effect=None
            await self.g.dashboard_reported(E,'foreground')
        self.g.store.async_save.side_effect=report
        await self.g.request(E)
        self.g.notify.assert_not_awaited()
        self.assertFalse(self.g.blocked or self.g.pending)
    async def test_changed_conditions_during_probe_and_save(self):
        for place in ('probe','save'):
            for cond in ('occupancy','automation','player','youtube','stopping'):
                with self.subTest(place=place,cond=cond):
                    self.setUp()
                    await self.expire()
                    async def change(*_):
                        self.g.store.async_save.side_effect=None
                        if cond=='occupancy':
                            self.states['binary_sensor.test'].state='off'
                        elif cond=='automation':
                            self.states['automation.test'].state='off'
                        elif cond=='player':
                            self.states[E].state='playing'
                        elif cond=='youtube':
                            self.hold()
                        else:
                            self.hass.is_running=False
                        return ''
                    if place=='probe':
                        self.g.probe.side_effect=change
                    else:
                        self.g.store.async_save.side_effect=change
                    await self.g.request(E)
                    self.assertEqual(self.send.await_count,1)
                    self.assertFalse(self.g.pending)
    async def test_late_failure_cannot_block_a_confirmed_dashboard(self):
        await self.expire()
        async def fail(*args,**kwargs):
            await self.g.dashboard_reported(E,'foreground')
            raise RuntimeError('transport response lost')
        self.send.side_effect=fail
        await self.g.request(E)
        self.assertFalse(self.g.pending or self.g.blocked)
        self.g.notify.assert_not_awaited()
    async def test_acknowledged_launch_or_explicit_rearm_gets_new_budget(self):
        for action in ('foreground','presence','startup','manual'):
            with self.subTest(action=action):
                self.setUp()
                await self.expire()
                await self.g.request(E)
                self.now+=90
                if action=='foreground':
                    await self.g.dashboard_reported(E,'foreground')
                else:
                    await self.g.request(E)
                    self.assertIn(E,self.g.blocked)
                    if action=='manual':
                        self.g.blocked.pop(E)
                        self.g.pending.pop(E,None)
                await self.g.request(E,reason=action if action in ('presence','startup') else 'periodic')
                self.now+=90
                await self.g.tick(None)
                self.assertEqual(self.send.await_count,4)
                self.assertFalse(self.g.blocked)
    async def test_other_echo_unchanged(self):
        self.g.config['presence_sensors'][F]='binary_sensor.other'
        self.g.config['recovery_automations'][F]='automation.other'
        self.states['binary_sensor.other'].state='off'
        await self.g.request(F)
        await self.expire()
        await self.g.tick(None)
        self.assertIn(F,self.g.blocked)
        self.assertNotIn(E,self.g.blocked)
        self.assertEqual([call.args[2]['entity_id'] for call in self.send.await_args_list],[F,E,E])

if __name__ == '__main__':
    unittest.main()
