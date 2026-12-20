"""Quiet circuit breaker for automatic dashboard launches."""
import asyncio
import logging
import json
import re
import time
from datetime import timedelta
from urllib.parse import urlsplit

import voluptuous as vol
from aiohttp import ClientError, ClientTimeout, web
from homeassistant.components import websocket_api
from homeassistant.components.http import HomeAssistantView
from homeassistant.const import EVENT_HOMEASSISTANT_STARTED, EVENT_HOMEASSISTANT_STOP
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.event import async_track_time_interval, async_track_state_change_event
from homeassistant.helpers.network import get_url, NoURLAvailableError
from homeassistant.helpers.storage import Store
from homeassistant.exceptions import ServiceValidationError

DOMAIN = 'studio_panel_lab'
STATUS = 'sensor.studio_panel_lab_recovery'
_LOGGER = logging.getLogger(__name__)
DEFAULTS = {'notify_services': [], 'public_url': '', 'check_local_host': True, 'recovery_automations': {}, 'presence_sensors': {}}


def validate_config(value):
    result = {**DEFAULTS, **value}
    if (not isinstance(result['notify_services'], list) or
        any(not isinstance(s, str) or not re.fullmatch(r'notify\.mobile_app_[a-z0-9_]+', s)
            for s in result['notify_services'])):
        raise ValueError('Choose Home Assistant Companion phone notification services.')
    url = result['public_url']
    if not isinstance(url, str):
        raise ValueError('Enter a public HTTPS Home Assistant address.')
    p = urlsplit(url)
    if url and (p.scheme != 'https' or not p.hostname or p.username or p.password or p.query or p.fragment):
        raise ValueError('Use a public HTTPS address without credentials or query parameters.')
    if not isinstance(result['check_local_host'], bool):
        raise ValueError('Choose whether the skill uses the local host.')
    for key, domain in [('recovery_automations', 'automation'), ('presence_sensors', 'binary_sensor')]:
        mapping = result[key]
        if not isinstance(mapping, dict) or any(
                not isinstance(echo, str) or not re.fullmatch(r'media_player\.[a-z0-9_]+', echo)
                or not isinstance(entity, str) or not re.fullmatch(domain + r'\.[a-z0-9_]+', entity)
                for echo, entity in mapping.items()):
            raise ValueError('Choose one registered Echo and valid recovery automation or presence sensor.')
    return {k: result[k] for k in DEFAULTS}


class RecoveryHealthView(HomeAssistantView):
    url = '/api/studio_panel_lab/recovery_health'
    name = 'api:studio_panel_lab:recovery_health'
    requires_auth = False  # Only a fixed readiness response; no settings or identifiers.

    def __init__(self, guard):
        self.guard = guard

    async def get(self, request):
        ready = not await self.guard.local_problem()
        return web.json_response({'status': 'ready' if ready else 'unavailable'}, status=200 if ready else 503)


class RecoveryGuard:
    def __init__(self, hass, runtime, sensors, backend):
        self.hass, self.runtime, self.sensors, self.backend = hass, runtime, sensors, backend.rstrip('/')
        self.store = Store(hass, 1, DOMAIN + '.recovery')
        self.config = dict(DEFAULTS)
        self.problem = ''
        self.announced = False
        self.blocked = {}
        self.pending = {}
        self.healthy = 0
        self.checked = 0
        self.lock = asyncio.Lock()
        self.launch_locks = {}
        self.unsubscribe = None
        self.state_unsubscribe = None
        self.startup_until = time.monotonic() + 90
        self.startup_rearmed = False
        self.last_rearm = {}
        self.retried = set()
        self.reports = {}

    async def setup(self):
        saved = await self.store.async_load() or {}
        try:
            self.config = validate_config(saved.get('config', {}))
        except (ValueError, TypeError):
            _LOGGER.warning('Invalid recovery protection settings; using safe defaults')
        self.problem = saved.get('problem', '')
        self.announced = saved.get('announced', bool(self.problem))
        self.blocked = saved.get('blocked', {})
        self.pending = saved.get('pending', {})
        self.publish()
        self.hass.http.register_view(RecoveryHealthView(self))
        self.unsubscribe = async_track_time_interval(self.hass, self.tick, timedelta(seconds=30))
        self.hass.bus.async_listen_once(EVENT_HOMEASSISTANT_STOP, self.stop)
        self.hass.bus.async_listen_once(EVENT_HOMEASSISTANT_STARTED, self.started)
        self.state_unsubscribe = async_track_state_change_event(self.hass,
            list(self.sensors) + list(set(self.config['presence_sensors'].values())), self.state_changed)

        async def recover(call):
            echo = call.data['echo_show']
            if echo not in self.sensors:
                raise ServiceValidationError('Register this Echo Show first.')
            await self.request(echo, reason=call.data.get('reason', 'periodic'))

        self.hass.services.async_register(DOMAIN, 'recover_display', recover,
            schema=vol.Schema({vol.Required('echo_show'): str, vol.Optional('reason', default='periodic'): vol.In(['periodic', 'startup', 'presence'])}))

        @websocket_api.websocket_command({vol.Required('type'): DOMAIN + '/recovery',
            vol.Optional('config'): dict, vol.Optional('retry'): str})
        @websocket_api.async_response
        async def manage(hass, connection, message):
            if not connection.user.is_admin:
                connection.send_error(message['id'], 'unauthorized', 'Administrator access required')
                return
            if 'config' in message:
                try:
                    updated_config = validate_config({**self.config, **message['config']})
                except (ValueError, TypeError) as exc:
                    connection.send_error(message['id'], 'invalid_config', str(exc))
                    return
                if any(echo not in self.sensors for key in ['recovery_automations', 'presence_sensors'] for echo in updated_config[key]):
                    connection.send_error(message['id'], 'invalid_echo', 'Register the selected Echo first')
                    return
                self.config = updated_config
                if self.state_unsubscribe:
                    self.state_unsubscribe()
                self.state_unsubscribe = async_track_state_change_event(self.hass,
                    list(self.sensors) + list(set(self.config['presence_sensors'].values())), self.state_changed)
                self.checked = 0
                await self.save()
            if 'retry' in message:
                echo = message['retry']
                if echo not in self.sensors:
                    connection.send_error(message['id'], 'invalid_echo', 'Register this Echo first')
                    return
                self.blocked.pop(echo, None)
                self.pending.pop(echo, None)
                await self.check(force=True)
                await self.save()
            available = ['notify.' + s for s in hass.services.async_services().get('notify', {})
                         if s.startswith('mobile_app_')]
            connection.send_result(message['id'], {**self.config, 'available_phones': available,
                'problem': self.problem, 'blocked': self.blocked, 'pending': self.pending, 'known_echoes': list(self.sensors)})
        websocket_api.async_register_command(self.hass, manage)

    async def started(self, event):
        # Cloud and Alexa integrations often finish later than Core's first HTTP response.
        self.startup_until = time.monotonic() + 90
        self.startup_rearmed = False
        await self.tick(event)

    def enabled(self, echo):
        entity = self.config['recovery_automations'].get(echo)
        state = self.hass.states.get(entity) if entity else None
        return bool(state and state.state == 'on')

    async def state_changed(self, event):
        old, new = event.data.get('old_state'), event.data.get('new_state')
        if not new or not old or old.state == new.state:
            return
        entity = event.data['entity_id']
        for echo, presence in self.config['presence_sensors'].items():
            if entity == presence and old.state == 'off' and new.state == 'on' and self.enabled(echo):
                await self.request(echo, reason='presence')
        if entity in self.sensors and old.state in {'unknown', 'unavailable'} and new.state not in {'unknown', 'unavailable'} and self.enabled(entity):
            await self.request(entity, reason='startup')

    async def stop(self, event):
        if self.unsubscribe:
            self.unsubscribe()
        if self.state_unsubscribe:
            self.state_unsubscribe()

    async def save(self):
        await self.store.async_save({'config': self.config, 'problem': self.problem, 'announced': self.announced, 'blocked': self.blocked, 'pending': self.pending})
        self.publish()

    def publish(self):
        self.hass.states.async_set(STATUS, 'paused' if self.problem or self.blocked else 'ready', {
            'friendly_name': 'Studio Panel Lab recovery protection',
            'problem': self.problem, 'paused_echoes': dict(self.blocked),
            'automatic_resume': 'Connection failures resume after two healthy checks; launch failures can retry on room entry, Home Assistant startup, Echo reconnection, a fresh dashboard check-in or Retry recovery.',
        })

    async def notify(self, message, resumed=False):
        title = 'Studio Panel Lab recovery resumed' if resumed else 'Studio Panel Lab recovery paused'
        data = {'title': title, 'message': message}
        try:
            await self.hass.services.async_call('persistent_notification', 'create', {
                **data, 'notification_id': 'studio_panel_lab_recovery'}, blocking=True)
        except Exception:
            _LOGGER.warning('Could not create recovery status notification')
        for service in self.config['notify_services']:
            try:
                await self.hass.services.async_call('notify', service.split('.', 1)[1], {
                    **data, 'data': {'tag': 'studio_panel_lab_recovery', 'url': '/studio-panel-lab/displays', 'clickAction': '/studio-panel-lab/displays'}}, blocking=True)
            except Exception:
                _LOGGER.warning('Could not deliver recovery phone notification')

    async def ready_response(self, url):
        try:
            async with async_get_clientsession(self.hass).get(url,
                    timeout=ClientTimeout(total=5), allow_redirects=False) as response:
                if response.status != 200:
                    return False
                body = bytearray()
                async for chunk in response.content.iter_chunked(257):
                    body.extend(chunk)
                    if len(body) > 256:
                        return False
                return json.loads(body).get('status') == 'ready'
        except (ClientError, TimeoutError, ValueError, AttributeError):
            return False

    async def local_problem(self):
        if self.config['check_local_host'] and not await self.ready_response(self.backend + '/health'):
            return 'The local skill host is unavailable.'
        return ''

    async def probe(self):
        if reason := await self.local_problem():
            return reason
        try:
            base = self.config['public_url'] or get_url(self.hass, allow_internal=False,
                                                       require_ssl=True, prefer_cloud=True)
        except NoURLAvailableError:
            return 'No working public HTTPS Home Assistant address is available. Check Nabu Casa remote access.'
        if not await self.ready_response(base.rstrip('/') + RecoveryHealthView.url):
            return 'The public Home Assistant skill connection is unavailable. Check internet access, Nabu Casa remote access and Home Assistant updates.'
        return ''

    async def check(self, force=False):
        async with self.lock:
            if not force and self.checked and time.monotonic() - self.checked < 25:
                return not self.problem
            reason = await self.probe()
            self.checked = time.monotonic()
            if reason:
                self.healthy = 0
                if not self.problem:
                    self.problem = reason
                    await self.save()
                if not self.announced and getattr(self.hass, 'is_running', True):
                    self.announced = True
                    await self.save()
                    await self.notify(reason + ' Automatic dashboard reopening is paused to keep the Echo quiet. It will resume after the connection passes two silent checks. Open Studio Panel Lab Manager for status and Retry recovery.')
            elif self.problem:
                self.healthy += 1
                if self.healthy >= 2:
                    self.problem = ''
                    self.healthy = 0
                    announced = self.announced
                    self.announced = False
                    await self.save()
                    if announced:
                        await self.notify('The skill connection is healthy again. Automatic recovery can resume on displays where you left it enabled.', resumed=True)
            return not self.problem

    def fresh(self, echo, after=0):
        panel = self.hass.states.get(self.sensors[echo])
        return bool(panel and panel.state == 'foreground' and
                    time.time() - panel.last_reported.timestamp() < 12 and
                    panel.last_reported.timestamp() >= after)

    async def dashboard_reported(self, echo, visibility):
        """Record an authenticated check-in before a later state can replace it."""
        if visibility != 'foreground' or echo not in self.sensors:
            return
        self.reports[echo] = self.reports.get(echo, 0) + 1
        self.retried.discard(echo)
        changed = echo in self.pending or echo in self.blocked
        self.pending.pop(echo, None)
        self.blocked.pop(echo, None)
        if changed:
            await self.save()

    async def block(self, echo, reason):
        self.pending.pop(echo, None)
        if echo not in self.blocked:
            self.blocked[echo] = reason
            await self.save()
            if self.blocked.get(echo) != reason:
                return
            name = self.hass.states.get(echo)
            label = name.attributes.get('friendly_name', 'Echo Show') if name else 'Echo Show'
            await self.notify(label + ': ' + reason + ' Repeated launch requests are paused. A fresh dashboard check-in resumes automatically. You can also use Retry recovery in Studio Panel Lab Manager.')

    def _rearm_startup(self):
        # A blueprint or room event can beat the first watchdog tick after grace.
        # Clear inherited attempts once, before any of these paths can dispatch.
        if self.startup_rearmed:
            return False
        self.startup_rearmed = True
        for echo in self.config['recovery_automations']:
            if self.enabled(echo):
                self.blocked.pop(echo, None)
                self.pending.pop(echo, None)
        return True

    async def tick(self, event):
        pending = dict(self.pending)
        reports = dict(self.reports)
        await self.check()
        if time.monotonic() < self.startup_until or not getattr(self.hass, 'is_running', True):
            return
        if self._rearm_startup():
            pending.clear()
            await self.save()
        # A known connection outage is recoverable by silent probes. Do not
        # turn its in-flight launches into unrelated sticky launch failures.
        if self.problem and self.pending:
            self.pending.clear()
            await self.save()
        for echo in list(self.blocked):
            if echo in self.sensors and self.fresh(echo):
                self.blocked.pop(echo, None)
                await self.save()
        for echo, started in pending.items():
            if self.pending.get(echo) == started:
                await self.request(echo, reason='timeout')

        # Each pending attempt was handled above, even if it was just acknowledged.
        for echo in self.config['recovery_automations']:
            if echo not in pending and reports.get(echo) == self.reports.get(echo) and self.enabled(echo):
                await self.request(echo)

    def _retry_allowed(self, echo):
        sensor = self.config['presence_sensors'].get(echo)
        presence = self.hass.states.get(sensor) if sensor else None
        player = self.hass.states.get(echo)
        return bool(self.enabled(echo) and presence and presence.state == 'on'
                    and player and player.state == 'idle')

    async def _cancelled(self, echo, started, report):
        # The display endpoint and the manager can clear a pending request during I/O.
        if self.pending.get(echo) != started or self.reports.get(echo) != report or echo in self.blocked:
            return True
        youtube = self.runtime.get('youtube')
        if (self.problem or not getattr(self.hass, 'is_running', True)
                or (youtube and youtube.active(echo)) or self.fresh(echo, started or 0)):
            if started is not None:
                self.pending.pop(echo, None)
                self.retried.discard(echo)
                await self.save()
            return True
        return False

    async def request(self, echo, reason='periodic'):
        previous = self.pending.get(echo)
        report = self.reports.get(echo)
        timeout = 'Alexa was asked to open the skill, but no fresh dashboard check-in arrived within 90 seconds.'
        async with self.launch_locks.setdefault(echo, asyncio.Lock()):
            if time.monotonic() < self.startup_until or not getattr(self.hass, 'is_running', True):
                return
            if self._rearm_startup():
                previous = self.pending.get(echo)
                await self.save()
            if self.pending.get(echo) != previous or self.reports.get(echo) != report:
                return
            retry = previous is not None
            if retry:
                if await self._cancelled(echo, previous, report) or time.time() - previous < 90:
                    return
                if echo in self.retried or not self._retry_allowed(echo):
                    return await self.block(echo, timeout)
            elif reason == 'timeout':
                return
            youtube = self.runtime.get('youtube')
            if not retry and ((youtube and youtube.active(echo)) or self.fresh(echo)):
                return
            if reason in {'presence', 'startup'} and echo in self.blocked and time.time() - self.last_rearm.get(echo, 0) >= 60:
                # New physical intent/availability allows one fresh attempt, while
                # periodic watchdog ticks remain silent after an unconfirmed launch.
                self.last_rearm[echo] = time.time()
                self.blocked.pop(echo, None)
                self.pending.pop(echo, None)
                await self.save()
            # Only an unconfirmed launch can earn one retry. Probe again even if
            # the normal health result was cached. Re-check all gates after I/O.
            healthy = await self.check(force=retry)
            if await self._cancelled(echo, previous, report) or not healthy:
                return
            if retry and not self._retry_allowed(echo):
                return await self.block(echo, timeout)
            state = self.hass.states.get(echo)
            if not state or state.state in {'unknown', 'unavailable', 'buffering'}:
                return
            if state.state == 'playing' and state.attributes.get('media_content_type') != 'music':
                return
            if retry:
                self.retried.add(echo)
            else:
                self.retried.discard(echo)
            started = self.pending[echo] = time.time()
            await self.save()
            if await self._cancelled(echo, started, report):
                return
            if retry and not self._retry_allowed(echo):
                return await self.block(echo, timeout)
            try:
                await self.hass.services.async_call('media_player', 'play_media', {
                    'entity_id': echo, 'media': {'media_content_type': 'custom',
                                               'media_content_id': 'open studio panel lab'}}, blocking=True)
            except Exception:
                if not await self._cancelled(echo, started, report):
                    await self.block(echo, 'Home Assistant could not send the dashboard launch request to Alexa.')
