"""Give a due alert first use of its own Echo Show. Never modify Alexa schedules."""
import asyncio
from collections.abc import Mapping
from datetime import datetime
import logging
import time

_LOGGER = logging.getLogger(__name__)
COMMAND = {"alarm": "dismiss the ringing alarm", "timer": "dismiss the ringing timer"}
# An ON alarm is a schedule, not a microphone or a ringing indicator. Bound the
# time that an old schedule can affect Stop, and bound recovery separately.
DISMISS_WINDOW = 300
FOCUS_WINDOW = 180


def timestamp(value):
    if isinstance(value, str):
        try:
            value = datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError:
            return None
    if isinstance(value, datetime) and value.tzinfo is not None:
        try:
            return value.timestamp()
        except (OSError, OverflowError, ValueError):
            pass
    return None


def deadlines(state, kind, elapsed=None):
    """Read only active occurrences, including a just-due alarm behind a future one."""
    if not state or state.state == "unavailable":
        return
    attrs = state.attributes
    dismissed = timestamp(attrs.get("dismissed"))
    if attrs.get("status") == "ON" and attrs.get("total_active") != 0:
        due = timestamp(state.state)
        if due is not None and (dismissed is None or due > dismissed):
            yield due
    rows = attrs.get("sorted_active")
    brief = attrs.get("brief")
    if not isinstance(rows, (list, tuple)) and isinstance(brief, Mapping):
        rows = brief.get("active")
    if not isinstance(rows, (list, tuple)):
        return
    for row in rows:
        if not isinstance(row, Mapping) or row.get("status") != "ON":
            continue
        if kind == "alarm":
            due = timestamp(row.get("date_time"))
        else:
            # At zero, the next-timer timestamp can disappear. Only accept a
            # matching elapsed notification, never another timer's prior value.
            if (not elapsed or row.get("remainingTime") != 0 or row.get("id") != elapsed[0]
                    or (elapsed[1] is not None and row.get("version") != elapsed[1])):
                continue
            due = elapsed[2]
        if due is not None and (dismissed is None or due > dismissed):
            yield due


class ShowAlerts:
    def __init__(self, hass, registry, bindings):
        self.hass = hass
        self.registry = registry
        self.bindings = bindings
        self.recent = {}
        self.elapsed = {}

    async def notification(self, event):
        """Record a timer edge. A notification by itself never triggers an action."""
        source = event.data.get("device")
        record = event.data.get("event")
        if not isinstance(source, Mapping) or not isinstance(record, (tuple, list)) or len(record) != 2:
            return
        sensor, row = source.get("entity_id"), record[1]
        if (not isinstance(sensor, str) or not isinstance(row, Mapping) or row.get("type") != "Timer"
                or row.get("status") != "ON" or not isinstance(row.get("id"), str) or not row["id"]):
            return
        due = timestamp(event.time_fired)
        if due is not None and 0 <= time.time() - due < DISMISS_WINDOW:
            self.elapsed[sensor] = (row["id"], row.get("version"), due)

    def sensors(self, echo):
        """Resolve by device and Alexa Media Player account, never by room name."""
        registry = self.registry.async_get(self.hass)
        player = registry.async_get(echo)
        if not player or player.platform != "alexa_media" or not player.device_id:
            return
        for entry in self.registry.async_entries_for_device(registry, player.device_id):
            if (entry.platform != "alexa_media" or entry.config_entry_id != player.config_entry_id
                    or not entry.entity_id.startswith("sensor.") or entry.disabled_by is not None):
                continue
            key = entry.translation_key or ""
            for kind in COMMAND:
                if key == "next_" + kind or entry.unique_id == f"{player.unique_id}_next {kind.title()}":
                    state = self.hass.states.get(entry.entity_id)
                    if state and state.state != "unavailable":
                        yield kind, state, self.elapsed.get(entry.entity_id)

    def occurrences(self, echo):
        for kind, state, elapsed in self.sensors(echo):
            for due in deadlines(state, kind, elapsed):
                yield kind, due

    def in_focus(self, echo):
        now = time.time()
        return any(-2 <= now - due < FOCUS_WINDOW for _, due in self.occurrences(echo))

    def stop(self, fingerprint, requested):
        echo = self.bindings[fingerprint]
        now = time.time()
        recent = self.recent.get(echo)
        if recent and now - recent[1] < 5 and requested in ("auto", recent[0]):
            return True  # Don't turn a second delivery into a music command.
        due = [(kind, when) for kind, when in self.occurrences(echo)
               if requested in ("auto", kind) and 0 <= now - when < DISMISS_WINDOW]
        if not due:
            # Alexa may already have dismissed this occurrence while a repeated
            # Stop was in flight. Leave music alone without delaying recovery.
            return requested == "auto" and any(
                dismissed is not None and 0 <= now - dismissed < 12
                for _, state, _ in self.sensors(echo)
                for dismissed in [timestamp(state.attributes.get("dismissed"))]
            )
        kind, when = max(due, key=lambda pair: pair[1])
        self.recent[echo] = (kind, now)
        self.hass.async_create_task(self._dispatch(fingerprint, echo, kind, when))
        return True

    async def _dispatch(self, fingerprint, echo, kind, when):
        # Let the skill release voice focus first. Recheck after the await in
        # case Alexa already dismissed it, snoozed it or changed the binding.
        await asyncio.sleep(0.35)
        player = self.hass.states.get(echo)
        if (self.bindings.get(fingerprint) != echo or not player
                or player.state in {"unknown", "unavailable"}
                or not 0 <= time.time() - when < DISMISS_WINDOW
                or (kind, when) not in self.occurrences(echo)):
            return
        try:
            await self.hass.services.async_call("media_player", "play_media", {
                "entity_id": echo, "media": {"media_content_type": "custom",
                                             "media_content_id": COMMAND[kind]}}, blocking=True)
        except Exception:
            _LOGGER.warning("Studio Panel Lab could not send the ringing %s dismissal", kind)
