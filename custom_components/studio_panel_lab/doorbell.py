"""Private, opt-in doorbell settings and temporary per-display camera overrides."""

import asyncio
import logging
import time
from uuid import uuid4

import voluptuous as vol
from homeassistant.components import websocket_api
from homeassistant.const import EVENT_HOMEASSISTANT_STOP
from homeassistant.core import callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.event import async_track_state_change_event
from homeassistant.helpers.storage import Store

_LOGGER = logging.getLogger(__name__)
DOMAIN = "studio_panel_lab"
DEFAULTS = {"enabled": False, "trigger": None, "trigger_state": "on",
            "ring_enabled": True, "person_enabled": False, "person_trigger": None,
            "camera": None, "targets": [], "zoom": 125, "duration": 30, "return_page": 1}
SCHEMA = vol.Schema({
    vol.Required("enabled"): bool,
    vol.Required("trigger"): vol.Any(None, cv.entity_id),
    vol.Optional("ring_enabled", default=True): bool,
    vol.Optional("person_enabled", default=False): bool,
    vol.Optional("person_trigger", default=None): vol.Any(None, cv.entity_id),
    vol.Required("trigger_state"): vol.All(str, str.strip, vol.Length(min=1, max=64)),
    vol.Required("camera"): vol.Any(None, cv.entity_id),
    vol.Required("targets"): vol.All([cv.entity_id], vol.Length(max=20)),
    vol.Required("zoom"): vol.All(int, vol.Range(min=100, max=200)),
    vol.Required("duration"): vol.All(int, vol.Range(min=5, max=300)),
    vol.Required("return_page"): vol.In((1, 2, 3)),
})


class DoorbellTakeover:
    def __init__(self, hass, runtime, sensors, settings):
        self.hass, self.runtime, self.sensors = hass, runtime, sensors
        self.allowed = settings.get("allow_camera_snapshot") is True
        self.store = Store(hass, 1, f"{DOMAIN}.doorbell")
        self.config = dict(DEFAULTS)
        self.active = {}
        self.tasks = {}
        self.lock = asyncio.Lock()
        self.unsubscribe = None

    async def setup(self):
        stored = await self.store.async_load()
        if stored:
            try:
                self.config = SCHEMA(stored)
            except vol.Invalid:
                _LOGGER.warning("Invalid doorbell settings; takeover remains disabled")
        self.listen()
        self.hass.bus.async_listen_once(EVENT_HOMEASSISTANT_STOP, self.stop)

        @websocket_api.websocket_command({
            vol.Required("type"): f"{DOMAIN}/doorbell",
            vol.Optional("config"): SCHEMA,
        })
        @websocket_api.async_response
        async def manage(hass, connection, message):
            if not connection.user.is_admin:
                connection.send_error(message["id"], "unauthorized", "Administrator access required")
                return
            async with self.lock:
                if "config" in message:
                    config = message["config"]
                    try:
                        self.validate(config)
                    except ValueError as exc:
                        connection.send_error(message["id"], "invalid_doorbell", str(exc))
                        return
                    await self.store.async_save(config)
                    # Restore each active display before replacing its settings.
                    for task in self.tasks.values():
                        task.cancel()
                    await asyncio.gather(*self.tasks.values(), return_exceptions=True)
                    self.tasks.clear()
                    for echo in list(self.active):
                        await self.finish(echo)
                    self.config = config
                    self.listen()
                connection.send_result(message["id"], {"config": self.config,
                    "targets": list(self.sensors), "camera_allowed": self.allowed})

        websocket_api.async_register_command(self.hass, manage)

    def validate(self, config):
        if not config["enabled"]:
            return
        if not self.allowed:
            raise ValueError("Enable camera access in the Studio Panel Lab configuration first.")
        camera = config["camera"]
        if not config["ring_enabled"] and not config["person_enabled"]:
            raise ValueError("Select doorbell press, person detected, or both.")
        if config["ring_enabled"]:
            trigger = config["trigger"]
            if (not trigger or trigger.split(".", 1)[0] not in {"binary_sensor", "input_boolean", "event"}
                    or self.hass.states.get(trigger) is None):
                raise ValueError("Choose an available doorbell sensor, event entity or toggle helper.")
        if config["person_enabled"]:
            person = config["person_trigger"]
            if (not person or person.split(".", 1)[0] not in {"binary_sensor", "input_boolean"}
                    or self.hass.states.get(person) is None):
                raise ValueError("Choose an available person-detection binary sensor or toggle helper.")
        if not camera or not camera.startswith("camera.") or self.hass.states.get(camera) is None:
            raise ValueError("Choose an available camera.")
        if not config["targets"] or len(set(config["targets"])) != len(config["targets"]):
            raise ValueError("Choose at least one Echo Show, without duplicates.")
        for echo in config["targets"]:
            layout = self.runtime["layouts"].get(self.sensors.get(echo))
            if echo not in self.sensors or not layout or config["return_page"] not in layout["pages"]:
                raise ValueError("Register each Echo, save its layout and enable the return page first.")

    def listen(self):
        if self.unsubscribe:
            self.unsubscribe()
            self.unsubscribe = None
        triggers = []
        if self.config["ring_enabled"] and self.config["trigger"]:
            triggers.append(self.config["trigger"])
        if self.config["person_enabled"] and self.config["person_trigger"]:
            triggers.append(self.config["person_trigger"])
        if self.config["enabled"] and triggers:
            self.unsubscribe = async_track_state_change_event(
                self.hass, list(dict.fromkeys(triggers)), self.changed)

    @callback
    def changed(self, event):
        old, new = event.data.get("old_state"), event.data.get("new_state")
        if not old or not new or old.state in {"unknown", "unavailable"}:
            return
        if new.state in {"unknown", "unavailable"} or old.state == new.state:
            return
        if not self.config["enabled"]:
            return
        entity = event.data.get("entity_id")
        ring = (self.config["ring_enabled"] and entity == self.config["trigger"]
                and (entity.startswith("event.") or new.state == self.config["trigger_state"]))
        person = (self.config["person_enabled"] and entity == self.config["person_trigger"]
                  and old.state == "off" and new.state == "on")
        if not ring and not person:
            return
        try:
            self.validate(self.config)
        except ValueError:
            _LOGGER.warning("Doorbell takeover skipped: check saved settings and display layouts")
            return
        for echo in self.config["targets"]:
            previous = self.tasks.get(echo)
            if previous:
                previous.cancel()
            config = dict(self.config)
            self.active[echo] = config
            self.tasks[echo] = self.hass.async_create_background_task(
                self.run(echo, config, previous), "Studio Panel Lab doorbell takeover")

    def refresh(self, echo, page):
        sensor = self.sensors[echo]
        self.runtime["page_requests"][sensor] = (page, time.monotonic() + 60)
        self.runtime["layout_requests"][sensor] = (uuid4().hex, time.monotonic() + 60)

    async def run(self, echo, config, previous=None):
        if previous:
            await asyncio.gather(previous, return_exceptions=True)
        youtube = self.runtime.get("youtube")
        if youtube and youtube.active(echo):
            await youtube.manual_return(echo)
        self.refresh(echo, 4)
        try:
            # A launch request uses our temporary layout and the APL camera player.
            # It also wakes a display whose dashboard is no longer in the foreground.
            try:
                async with asyncio.timeout(10):
                    await self.hass.services.async_call("media_player", "play_media", {
                        "entity_id": echo, "media": {"media_content_type": "custom",
                        "media_content_id": "open studio panel lab"}}, blocking=True)
            except (HomeAssistantError, TimeoutError):
                _LOGGER.warning("Could not open a doorbell display; dashboard return is still scheduled")
            await asyncio.sleep(config["duration"])
            await self.finish(echo)
        finally:
            if self.tasks.get(echo) is asyncio.current_task():
                self.tasks.pop(echo, None)

    async def finish(self, echo):
        config = self.active.pop(echo, None)
        youtube = self.runtime.get("youtube")
        if youtube and youtube.active(echo):
            return
        if not config or echo not in self.sensors:
            return
        page = config["return_page"]
        layout = self.runtime["layouts"].get(self.sensors[echo], {})
        if page not in layout.get("pages", []):
            page = next(iter(layout.get("pages", [1])), 1)
        self.refresh(echo, page - 1)
        try:
            await self.hass.services.async_call(DOMAIN, "show_page", {
                "echo_show": echo, "page": page}, blocking=True)
        except HomeAssistantError:
            _LOGGER.warning("Doorbell ended but the dashboard return could not be requested")

    def layout(self, echo, original):
        config = self.active.get(echo)
        if not config or not original:
            return original
        camera_options = {} if original.get("camera") == config["camera"] else {
            "camera_rotation": "auto", "camera_dewarp": False}
        return {**original, **camera_options, "camera": config["camera"], "camera_zoom": config["zoom"],
                "doorbell_return_page": config["return_page"] - 1}

    def camera_allowed(self, entity, rotation, dewarp):
        for echo in self.active:
            layout = self.layout(echo, self.runtime["layouts"].get(self.sensors[echo]))
            if (layout and layout.get("camera") == entity
                    and layout.get("camera_rotation", "auto") == rotation
                    and layout.get("camera_dewarp", False) == dewarp):
                return True
        return False

    @callback
    def stop(self, event):
        if self.unsubscribe:
            self.unsubscribe()
        for task in self.tasks.values():
            task.cancel()
