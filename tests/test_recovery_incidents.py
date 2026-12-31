"""Exercise the real recovery guard with a fake clock, phones and Echo Shows."""
import ast
import asyncio
import unittest
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace as NS
from unittest.mock import AsyncMock, Mock


class Store:
    def __init__(self, *args):
        self.async_save = AsyncMock()


source = Path(__file__).parents[1] / 'custom_components/studio_panel_lab/recovery.py'
tree = ast.parse(source.read_text())
tree.body = [node for node in tree.body if not (
    isinstance(node, ast.ImportFrom) and node.module.startswith(('homeassistant', 'aiohttp'))
    or isinstance(node, ast.Import) and node.names[0].name == 'voluptuous'
)]
runtime = {'Store': Store, 'HomeAssistantView': object}
exec(compile(tree, 'recovery.py', 'exec'), runtime)
A, B = 'media_player.first', 'media_player.second'
PHONES = ['mobile_app_first', 'mobile_app_second']


class RecoveryIncidents(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.now = 5000
        runtime['time'] = NS(time=lambda: self.now, monotonic=lambda: self.now)
        self.tasks = []
        self.states = {}
        self.calls = []

        def schedule(coroutine, *args, **kwargs):
            task = asyncio.create_task(coroutine)
            self.tasks.append(task)
            return task

        async def service(domain, action, service_data, **kwargs):
            self.calls.append((domain, action, service_data))

        hass = NS(is_running=True, async_create_task=schedule,
                  states=NS(get=self.states.get, async_set=Mock()),
                  services=NS(async_call=service))
        self.guard = runtime['RecoveryGuard'](hass, {}, {A: 'sensor.first', B: 'sensor.second'}, 'http://test')
        self.guard.startup_until = 0
        self.guard.startup_rearmed = True
        self.guard.probe = AsyncMock(return_value='')
        self.guard.config = {**self.guard.config, 'notify_services': ['notify.' + p for p in PHONES],
                             'recovery_automations': {}, 'presence_sensors': {}}
        self.enable(A)

    def enable(self, echo):
        name = echo.split('.')[1]
        self.states[echo] = NS(state='idle', attributes={'friendly_name': name})
        for key, domain in [('recovery_automations', 'automation'), ('presence_sensors', 'binary_sensor')]:
            entity = domain + '.' + name
            self.guard.config[key][echo] = entity
            self.states[entity] = NS(state='on')

    def display(self, echo, visibility, changed=0, reported=0):
        def ago(seconds):
            return datetime.fromtimestamp(self.now - seconds, timezone.utc)
        self.states[self.guard.sensors[echo]] = NS(state=visibility, attributes={},
                                                  last_changed=ago(changed), last_reported=ago(reported))

    async def drain(self):
        while self.tasks:
            await self.tasks.pop(0)

    async def asyncTearDown(self):
        await self.drain()

    def events(self, domain, action=None):
        return [(name, data) for kind, name, data in self.calls
                if kind == domain and (action is None or name == action)]

    def launches(self, echo):
        return sum(data['entity_id'] == echo for _, data in self.events('media_player', 'play_media'))

    def assert_one_alert(self):
        phones = self.events('notify')
        self.assertCountEqual([name for name, _ in phones], PHONES)
        tags = {data['data']['tag'] for _, data in phones}
        self.assertEqual(len(tags), 1)
        persistent = self.events('persistent_notification', 'create')
        self.assertEqual(len(persistent), 1)
        note = persistent[0][1]
        for _, data in phones:
            self.assertIn('paused', data['title'].lower())
            self.assertEqual(data['message'], note['message'])
        return tags.pop(), note['notification_id']

    async def fail_twice(self, echo):
        await self.guard.request(echo)
        self.now += 90
        await self.guard.request(echo)
        self.now += 90
        await self.guard.request(echo)
        await self.drain()
        self.assertIn(echo, self.guard.blocked)
        self.assertEqual(self.launches(echo), 2)
        return self.assert_one_alert()

    async def test_rearm_can_reopen_but_must_not_repeat_an_unresolved_alert(self):
        await self.guard.tick(None)
        self.now += 90
        await self.guard.tick(None)
        await self.drain()
        self.assertEqual(self.launches(A), 2)
        self.assertFalse(self.events('notify') or self.events('persistent_notification'))
        self.now += 90
        await self.guard.tick(None)
        await self.drain()
        self.assert_one_alert()
        for entity, old, new in [('binary_sensor.first', 'off', 'on'), (A, 'unavailable', 'idle')]:
            before = self.launches(A)
            event = NS(data={'entity_id': entity, 'old_state': NS(state=old), 'new_state': NS(state=new)})
            await self.guard.state_changed(event)
            self.assertEqual(self.launches(A), before + 1)
            for _ in range(2):
                self.now += 90
                await self.guard.tick(None)
            await self.drain()
            self.assertEqual(self.launches(A), before + 2)
            self.assertIn(A, self.guard.blocked)
            self.assert_one_alert()

    async def test_no_eligible_retry_has_distinct_explanation(self):
        self.states['binary_sensor.first'].state = 'off'
        await self.guard.request(A)
        self.now += 90
        await self.guard.tick(None)
        await self.drain()
        self.assertEqual(self.launches(A), 1)
        self.assert_one_alert()
        single = self.events('notify')[0][1]['message']
        self.display(A, 'foreground')
        await self.guard.dashboard_reported(A, 'foreground')
        await self.drain()
        self.states['binary_sensor.first'].state = 'on'
        self.now += 30
        self.calls.clear()
        await self.fail_twice(A)
        repeated = self.events('notify')[0][1]['message']
        self.assertIn('retry', repeated.lower())
        self.assertIn('occupancy', single.lower())
        self.assertNotEqual(single, repeated)
        self.assertIn('retry', self.guard.blocked[A].lower())

    async def test_recovered_show_clears_only_its_own_alerts(self):
        first = await self.fail_twice(A)
        self.calls.clear()
        self.enable(B)
        second = await self.fail_twice(B)
        self.calls.clear()
        self.guard.probe.return_value = 'Connection unavailable'
        await self.guard.check(force=True)
        await self.drain()
        connection = self.assert_one_alert()
        for index in (0, 1):
            self.assertEqual(len({first[index], second[index], connection[index]}), 3)
        self.calls.clear()
        for _ in range(2):
            self.display(A, 'foreground')
            await self.guard.dashboard_reported(A, 'foreground')
            await self.drain()
        self.assertNotIn(A, self.guard.blocked)
        self.assertIn(B, self.guard.blocked)
        self.assertTrue(self.guard.problem)
        dismissals = self.events('persistent_notification', 'dismiss')
        self.assertEqual([data['notification_id'] for _, data in dismissals], [first[1]])
        self.assertCountEqual([(name, data['message'], data['data']['tag']) for name, data in self.events('notify')],
                              [(phone, 'clear_notification', first[0]) for phone in PHONES])
        self.assertFalse(self.events('persistent_notification', 'create'))

    async def test_only_fresh_foreground_ends_incident_and_permits_next_alert(self):
        await self.fail_twice(A)
        self.calls.clear()
        for visibility in ('background', 'hidden'):
            self.display(A, visibility)
            await self.guard.dashboard_reported(A, visibility)
        self.display(A, 'foreground', changed=80, reported=13)
        await self.guard.tick(None)
        await self.drain()
        self.assertIn(A, self.guard.blocked)
        self.assertFalse(self.calls)
        self.display(A, 'foreground')
        await self.guard.dashboard_reported(A, 'foreground')
        await self.drain()
        self.assertNotIn(A, self.guard.blocked)
        self.calls.clear()
        self.now += 30
        await self.fail_twice(A)

    async def test_brief_background_is_not_a_failure_or_an_acknowledgement(self):
        self.display(A, 'background', changed=2, reported=1)
        await self.guard.tick(None)
        await self.guard.request(A)
        self.assertEqual(self.launches(A), 0)
        self.assertFalse(self.guard.pending)
        self.now += 11
        self.display(A, 'background', changed=13, reported=1)
        await self.guard.tick(None)
        self.assertEqual(self.launches(A), 1)
        await self.guard.dashboard_reported(A, 'background')
        self.assertIn(A, self.guard.pending)

    async def test_background_during_probe_or_save_cancels_only_unsent_launch(self):
        for when in ('probe', 'save'):
            with self.subTest(when=when):
                self.states.pop('sensor.first', None)
                async def transition(*args):
                    self.display(A, 'background', changed=1)
                    return ''
                self.guard.checked = 0
                hook = self.guard.probe if when == 'probe' else self.guard.store.async_save
                hook.side_effect = transition
                await self.guard.request(A)
                hook.side_effect = None
                self.assertEqual(self.launches(A), 0)
                self.assertFalse(self.guard.pending or self.guard.blocked)
        self.now += 12
        await self.guard.tick(None)
        self.assertEqual(self.launches(A), 1)
        self.display(A, 'background')
        await self.guard.tick(None)
        self.assertIn(A, self.guard.pending)

    async def test_startup_rearms_without_losing_the_existing_incident(self):
        await self.fail_twice(A)
        saved = self.guard.store.async_save.call_args.args[0]
        self.assertIn(A, saved['alerted'])
        self.guard.startup_rearmed = False
        self.guard.alerted = set(saved['alerted'])
        self.guard.blocked = dict(saved['blocked'])
        for _ in range(3):
            await self.guard.tick(None)
            self.now += 90
        self.assertEqual(self.launches(A), 4)
        self.assert_one_alert()
        self.display(A, 'foreground')
        await self.guard.dashboard_reported(A, 'foreground')
        await self.drain()
        self.assertEqual(self.guard.store.async_save.call_args.args[0]['alerted'], [])

    async def test_success_after_rearm_stays_foreground_beyond_retry_timeout(self):
        await self.fail_twice(A)
        await self.guard.request(A, 'presence')
        self.assertEqual(self.launches(A), 3)
        for _ in range(36):
            self.now += 3
            self.display(A, 'foreground')
            await self.guard.dashboard_reported(A, 'foreground')
            await self.guard.tick(None)
            self.assertTrue(self.guard.fresh(A))
            self.assertFalse(self.guard.pending or self.guard.blocked or self.guard.alerted)
        await self.drain()
        self.assertEqual(self.launches(A), 3)
        self.assertEqual(len(self.events('persistent_notification', 'dismiss')), 1)
        self.assertEqual(len(self.events('persistent_notification', 'create')), 1)

    async def test_hidden_still_triggers_immediate_recovery(self):
        self.display(A, 'hidden')
        await self.guard.tick(None)
        self.assertEqual(self.launches(A), 1)
        self.assertIn(A, self.guard.pending)

    async def test_alarm_focus_is_per_show_and_cancels_pending_without_alert(self):
        self.enable(B)
        guard = self.guard
        guard.runtime['show_alerts'] = NS(in_focus=lambda echo: echo == A)
        guard.pending[A] = self.now - 95
        guard.retried.add(A)
        await guard.tick(None)
        self.assertNotIn(A, guard.pending)
        self.assertNotIn(A, guard.retried)
        self.assertFalse(guard.blocked or guard.alerted)
        self.assertEqual([call[2]['entity_id'] for call in self.calls], [B])
        for reason in ('presence', 'periodic', 'startup'):
            await guard.request(A, reason)
        self.assertEqual(len(self.calls), 1)
        guard.runtime['show_alerts'].in_focus = lambda _: False
        await asyncio.gather(guard.request(A), guard.request(A, 'presence'), guard.tick(None))
        self.assertEqual([call[2]['entity_id'] for call in self.calls], [B, A])
        self.display(A, 'foreground')
        await guard.dashboard_reported(A, 'foreground')
        self.assertNotIn(A, guard.pending)
        self.assertFalse(guard.blocked or guard.alerted)

    async def test_alarm_during_probe_or_save_prevents_dispatch_and_false_pause(self):
        for phase in ('probe', 'save'):
            guard = self.guard
            guard.runtime.pop('show_alerts', None)
            guard.probe.side_effect = None
            guard.checked = 0
            async def interrupt(*args, **kwargs):
                guard.runtime['show_alerts'] = NS(in_focus=lambda _: True)
                return ''
            if phase == 'probe':
                guard.probe.side_effect = interrupt
            else:
                guard.store.async_save.side_effect = interrupt
            await guard.request(A)
            self.assertFalse(self.calls or guard.pending or guard.blocked or guard.alerted)


if __name__ == '__main__':
    unittest.main()
