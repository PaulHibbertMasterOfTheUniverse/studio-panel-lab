"""Use synthetic registry entries, deadlines, speakers and a fake service bus."""
import ast
import asyncio
from datetime import datetime, timezone
from pathlib import Path
import runpy
from types import SimpleNamespace as NS
import unittest
from unittest.mock import AsyncMock, Mock
from aiohttp import web

ROOT = Path(__file__).parents[1] / "custom_components/studio_panel_lab"
SHOW = "media_player.show"
OTHER = "media_player.second"
NOW = 1780000000


def stamp(delta=0):
    return datetime.fromtimestamp(NOW + delta, timezone.utc).isoformat()


def entry(entity_id, key=None, device="display", platform="alexa_media"):
    return NS(entity_id=entity_id, translation_key=key, unique_id=entity_id,
              device_id=device, platform=platform, config_entry_id="account", disabled_by=None)


def endpoint(hass):
    tree = ast.parse((ROOT / "__init__.py").read_text())
    method = next(n for n in ast.walk(tree) if getattr(n, "name", "") == "post")
    ns = {"web": web, "DOMAIN": "test"}
    exec(compile(ast.Module(body=[method], type_ignores=[]), "endpoint", "exec"), ns)
    return NS(hass=hass, json=lambda data: data, authenticate=Mock()), ns["post"]


class AlertTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.now = NOW
        self.tasks = []
        self.entries = {
            SHOW: entry(SHOW), OTHER: entry(OTHER, device="second"),
            "sensor.wake": entry("sensor.wake", "next_alarm"),
            "sensor.count": entry("sensor.count", "next_timer"),
            "sensor.other": entry("sensor.other", "next_alarm", device="second"),
        }
        self.states = {SHOW: NS(state="idle"), OTHER: NS(state="idle")}
        self.bindings = {"abc": SHOW, "xyz": OTHER}
        self.registry = NS(async_get=lambda h: NS(async_get=self.entries.get),
            async_entries_for_device=lambda r, d: [s for s in self.entries.values() if s.device_id == d])
        self.call = AsyncMock()
        self.hass = NS(states=NS(get=self.states.get), services=NS(async_call=self.call),
            async_create_task=lambda c: self.tasks.append(asyncio.create_task(c)))
        cls = runpy.run_path(str(ROOT / "alerts.py"))["ShowAlerts"]
        cls.stop.__globals__.update(time=NS(time=lambda: self.now), asyncio=NS(sleep=lambda s: asyncio.sleep(0)))
        self.alerts = cls(self.hass, self.registry, self.bindings)
        self.hass.data = {"test": {"show_alerts": self.alerts, "echo_bindings": self.bindings}}

    async def asyncTearDown(self):
        await asyncio.gather(*self.tasks)

    def sensor(self, when=-1, entity="sensor.wake", **attrs):
        self.states[entity] = NS(state=stamp(when) if type(when) is int else when,
                                 attributes={"status": "ON", **attrs})

    def request(self, data, origin="abc"):
        return NS(query={"device": origin}, content_type="application/json",
                  content_length=40, json=AsyncMock(return_value=data))

    async def test_authenticated_stop_dismisses_on_origin_once_no_music_or_reopen(self):
        self.sensor()
        view, post = endpoint(self.hass)
        request = self.request({"stop": "auto"})
        self.assertEqual(await post(view, request, "voice", "alert"), {"handled": True})
        view.authenticate.assert_called_once_with(request)
        self.assertTrue(self.alerts.stop("abc", "alarm"))
        self.assertFalse(self.alerts.stop("xyz", "auto"))
        await asyncio.gather(*self.tasks)
        self.call.assert_awaited_once_with("media_player", "play_media", {
            "entity_id": SHOW, "media": {"media_content_type": "custom",
                "media_content_id": "dismiss the ringing alarm"}}, blocking=True)
        self.states.clear()
        self.assertTrue(self.alerts.stop("abc", "auto"))
        self.now += 6
        self.assertFalse(self.alerts.stop("abc", "auto"))

    async def test_no_arbitrary_command_no_unpaired_request(self):
        self.sensor()
        view, post = endpoint(self.hass)
        for payload in (None, ["auto"], {}, {"stop": None}, {"stop": ["alarm"]},
                        {"stop": "disable alarm"}, {"stop": "alarm", "entity_id": OTHER}):
            with self.assertRaises(web.HTTPBadRequest):
                await post(view, self.request(payload), "voice", "alert")
        with self.assertRaises(web.HTTPForbidden):
            await post(view, self.request({"stop": "auto"}, "unknown"), "voice", "alert")
        bad = self.request({"stop": "auto"})
        bad.json.side_effect = ValueError()
        with self.assertRaises(web.HTTPBadRequest):
            await post(view, bad, "voice", "alert")
        view.authenticate.side_effect = web.HTTPUnauthorized()
        with self.assertRaises(web.HTTPUnauthorized):
            await post(view, self.request({"stop": "auto"}), "voice", "alert")
        self.assertFalse(self.tasks)

    async def test_future_snoozed_stale_dismissed_unavailable_and_invalid_are_ignored(self):
        for when, attrs in [(25, {}), (-300, {}), (-8, {"status": "OFF"}),
                (-8, {"status": "SNOOZED"}), (-16, {"dismissed": stamp(-12)}),
                (-8, {"total_active": 0}), ("unavailable", {}), ("unknown", {}),
                (None, {}), ("not-a-time", {}), (stamp()[:-6], {})]:
            self.sensor(when, **attrs)
            self.assertFalse(self.alerts.in_focus(SHOW))
            self.assertFalse(self.alerts.stop("abc", "auto"))
        self.assertFalse(self.tasks)

    async def test_consecutive_timers_native_stop_and_repeat_do_not_hit_music(self):
        self.sensor(-30, "sensor.count", total_active=2)
        self.assertTrue(self.alerts.in_focus(SHOW))
        self.sensor(28, "sensor.count", dismissed=stamp(-9), total_active=1)
        self.assertFalse(self.alerts.in_focus(SHOW))
        self.assertTrue(self.alerts.stop("abc", "auto"))
        self.assertFalse(self.alerts.stop("xyz", "auto"))
        self.assertFalse(self.tasks)
        self.now += 4
        self.assertFalse(self.alerts.stop("abc", "auto"))
        self.now += 126
        self.assertTrue(self.alerts.in_focus(SHOW))
        self.assertTrue(self.alerts.stop("abc", "auto"))
        await asyncio.gather(*self.tasks)
        self.call.assert_awaited_once()
        self.assertEqual(self.call.await_args.args[2]["media"]["media_content_id"], "dismiss the ringing timer")

    async def test_different_registry_device_account_or_provider_never_controls_show(self):
        self.sensor(entity="sensor.other")
        self.assertTrue(self.alerts.in_focus(OTHER))
        self.assertFalse(self.alerts.in_focus(SHOW))
        self.sensor()
        for field, value in [("platform", "other"), ("disabled_by", "user"),
                             ("device_id", "second"), ("config_entry_id", "other")]:
            row = self.entries["sensor.wake"]
            old = getattr(row, field)
            setattr(row, field, value)
            self.assertFalse(self.alerts.stop("abc", "alarm"))
            setattr(row, field, old)
        row.translation_key = None
        row.unique_id = self.entries[SHOW].unique_id + "_next Alarm"
        self.assertTrue(self.alerts.in_focus(SHOW))
        self.assertFalse(self.tasks)

    async def test_later_alarm_selected_and_active_list_variations(self):
        row = {"date_time": datetime.fromtimestamp(NOW - 5, timezone.utc), "status": "ON"}
        for fields in ({"brief": {"active": [row]}}, {"sorted_active": [None, row]}):
            self.sensor(3600, **fields)
            self.assertTrue(self.alerts.in_focus(SHOW))
            self.assertFalse(self.alerts.stop("abc", "timer"))
            row["status"] = "SNOOZED"
            self.assertFalse(self.alerts.in_focus(SHOW))
            row["status"] = "ON"
        self.sensor(3600, sorted_active=[row], dismissed=stamp(-1))
        self.assertFalse(self.alerts.in_focus(SHOW))

    async def test_expired_timer_no_countdown_or_wrong_kind(self):
        row = {"id": "finished", "version": "3", "type": "Timer", "remainingTime": 0, "status": "ON"}
        self.sensor(3600, "sensor.count", prior_value=stamp(-2), sorted_active=[row])
        self.assertFalse(self.alerts.stop("abc", "auto"))
        async def notify(when=-2, **changes):
            await self.alerts.notification(NS(time_fired=stamp(when),
                data={"device": {"entity_id": "sensor.count"}, "event": ["key", {**row, **changes}]}))
        for changes in ({"id": "different"}, {"version": "2"}, {"when": -600}, {"status": "OFF"}):
            await notify(**changes)
            self.assertFalse(self.alerts.stop("abc", "auto"))
        await notify()
        self.assertFalse(self.alerts.stop("abc", "alarm"))
        self.assertTrue(self.alerts.stop("abc", "auto"))
        await asyncio.gather(*self.tasks)
        self.assertEqual(self.call.await_args.args[2]["media"]["media_content_id"], "dismiss the ringing timer")

    async def test_recheck_after_yield_handles_dismissal_rebinding_or_snooze(self):
        for action in ("dismiss", "remap", "offline", "snooze", "expired"):
            self.now = NOW
            self.alerts.recent.clear()
            self.bindings["abc"] = SHOW
            self.states[SHOW].state = "idle"
            self.sensor()
            self.assertTrue(self.alerts.stop("abc", "auto"))
            if action == "dismiss":
                self.sensor(dismissed=stamp())
            elif action == "remap":
                self.bindings["abc"] = OTHER
            elif action == "offline":
                self.states[SHOW].state = "unavailable"
            elif action == "snooze":
                self.sensor(status="SNOOZED")
            else:
                self.now += 400
            await asyncio.gather(*self.tasks)
            self.call.assert_not_awaited()

    async def test_failure_does_not_retry(self):
        self.sensor()
        self.call.side_effect = TimeoutError()
        with self.assertLogs(level="WARNING"):
            self.assertTrue(self.alerts.stop("abc", "auto"))
            await asyncio.gather(*self.tasks)
        self.call.assert_awaited_once()
        self.assertTrue(self.alerts.stop("abc", "auto"))
        self.assertEqual(len(self.tasks), 1)

    async def test_focus_time_bound_and_before_deadline_does_not_dismiss(self):
        self.sensor(2)
        self.assertTrue(self.alerts.in_focus(SHOW))
        self.assertFalse(self.alerts.stop("abc", "auto"))
        self.now += 2
        self.assertTrue(self.alerts.in_focus(SHOW))
        self.now += 180
        self.assertFalse(self.alerts.in_focus(SHOW))
        self.assertTrue(self.alerts.stop("abc", "auto"))
