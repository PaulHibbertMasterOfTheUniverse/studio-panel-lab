"""Quiet circuit breaker for automatic dashboard launches."""
import asyncio
import logging
import json
import re
import time
from datetime import timedelta
from hashlib import sha256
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
        # A retry, room entry or reconnect may rearm a launch without resolving
        # the existing failure. Only a fresh foreground report ends the incident.
        self.alerted = set()
        self.alert_locks = {}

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
        self.alerted = set(saved.get('alerted', []))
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
        await self.store.async_save({
            'config': self.config, 'problem': self.problem, 'announced': self.announced,
            'blocked': dict(self.blocked), 'pending': dict(self.pending), 'alerted': sorted(self.alerted),
        })
        self.publish()

    def publish(self):
        self.hass.states.async_set(STATUS, 'paused' if self.problem or self.blocked else 'ready', {
            'friendly_name': 'Studio Panel Lab recovery protection',
            'problem': self.problem, 'paused_echoes': dict(self.blocked),
            'pending_since': dict(self.pending),
            'pending_retries': sorted(self.retried.intersection(self.pending)),
            'automatic_resume': 'Connection failures resume after two healthy checks; launch failures can retry on room entry, Home Assistant startup, Echo reconnection, a fresh dashboard check-in or Retry recovery.',
        })

    async def notify(self, message, resumed=False, *, echo=None, clear=False):
        tag = 'studio_panel_lab_recovery'
        if echo:
            tag += '_' + sha256(echo.encode()).hexdigest()[:16]
        title = 'Studio Panel Lab recovery resumed' if resumed else 'Studio Panel Lab recovery paused'
        data = {'title': title, 'message': message}
        persistent = {'notification_id': tag}
        if clear:
            phone = {'message': 'clear_notification', 'data': {'tag': tag}}
        else:
            persistent.update(data)
            phone = {**data, 'data': {'tag': tag, 'url': '/studio-panel-lab/displays',
                                      'clickAction': '/studio-panel-lab/displays'}}
        try:
            await self.hass.services.async_call('persistent_notification', 'dismiss' if clear else 'create',
                                                persistent, blocking=True)
        except Exception:
            _LOGGER.warning('Could not update recovery status notification')
        for service in self.config['notify_services']:
            if echo and not clear and echo not in self.alerted:
                break  # The dashboard returned during notification delivery.
            try:
                await self.hass.services.async_call('notify', service.split('.', 1)[1], phone, blocking=True)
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

    def _transitioning(self, echo):
        # A voice response briefly backgrounds a healthy panel. Bound this by
        # the transition time so new background heartbeats cannot extend it.
        panel = self.hass.states.get(self.sensors[echo])
        if not panel or panel.state != 'background':
            return False
        changed = getattr(panel, 'last_changed', None)
        return changed is not None and 0 <= time.time() - changed.timestamp() < 12

    async def _clear_alert(self, echo):
        # A delayed clear must not remove a newer failure or another Show's alert.
        async with self.alert_locks.setdefault(echo, asyncio.Lock()):
            if echo not in self.alerted:
                await self.notify('', echo=echo, clear=True)

    async def dashboard_reported(self, echo, visibility):
        """Record an authenticated check-in before a later state can replace it."""
        if visibility != 'foreground' or echo not in self.sensors:
            return
        self.reports[echo] = self.reports.get(echo, 0) + 1
        self.retried.discard(echo)
        clear = echo in self.alerted
        changed = echo in self.pending or echo in self.blocked or clear
        self.pending.pop(echo, None)
        self.blocked.pop(echo, None)
        self.alerted.discard(echo)
        if changed:
            await self.save()
        if clear:
            # Do not hold up a time-sensitive display POST on phone delivery.
            self.hass.async_create_task(self._clear_alert(echo))

    async def block(self, echo, reason):
        self.pending.pop(echo, None)
        if echo not in self.blocked:
            self.blocked[echo] = reason
            await self.save()
            async with self.alert_locks.setdefault(echo, asyncio.Lock()):
                if self.blocked.get(echo) != reason or echo in self.alerted:
                    return
                name = self.hass.states.get(echo)
                label = name.attributes.get('friendly_name', 'Echo Show') if name else 'Echo Show'
                self.alerted.add(echo)
                await self.save()
                if echo in self.alerted:
                    await self.notify(
                        f'{label}. {reason} A fresh dashboard check-in resumes recovery automatically. '
                        'To try now, select Retry recovery in Studio Panel Lab Manager.', echo=echo)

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
        for echo in self.blocked.keys() | self.alerted:
            if echo in self.sensors and self.fresh(echo, self.pending.get(echo, 0)):
                await self.dashboard_reported(echo, 'foreground')
        for echo, started in pending.items():
            if self.pending.get(echo) == started:
                await self.request(echo, reason='timeout')

        # Each pending attempt was handled above, even if it was just acknowledged.
        for echo in self.config['recovery_automations']:
            if echo not in pending and reports.get(echo) == self.reports.get(echo) and self.enabled(echo):
                await self.request(echo)

    def _retry_exclusion(self, echo):
        if not self.enabled(echo):
            return 'recovery is not enabled'
        sensor = self.config['presence_sensors'].get(echo)
        if not sensor:
            return 'no room presence sensor is configured'
        presence = self.hass.states.get(sensor)
        if not presence or presence.state != 'on':
            return 'room occupancy was not confirmed'
        player = self.hass.states.get(echo)
        if not player or player.state != 'idle':
            return 'the Show was not confirmed idle'
        return ''

    async def _missed(self, echo, skipped=''):
        if skipped:
            reason = f'The dashboard did not check in within 90 seconds. I skipped the retry because {skipped}.'
        else:
            reason = 'The dashboard did not check in after the first launch or the one retry. Each had 90 seconds.'
        await self.block(echo, reason)

    async def _cancelled(self, echo, started, report):
        # The display endpoint and the manager can clear a pending request during I/O.
        if self.pending.get(echo) != started or self.reports.get(echo) != report or echo in self.blocked:
            return True
        youtube = self.runtime.get('youtube')
        alerts = self.runtime.get('show_alerts')
        if (self.problem or not getattr(self.hass, 'is_running', True)
                or (alerts and alerts.in_focus(echo))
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
                if echo in self.retried:
                    return await self._missed(echo)
                if skipped := self._retry_exclusion(echo):
                    return await self._missed(echo, skipped)
            elif reason == 'timeout':
                return
            youtube = self.runtime.get('youtube')
            alerts = self.runtime.get('show_alerts')
            if not retry and alerts and alerts.in_focus(echo):
                return
            if not retry and ((youtube and youtube.active(echo)) or self.fresh(echo)):
                return
            if reason in {'presence', 'startup'} and echo in self.blocked and time.time() - self.last_rearm.get(echo, 0) >= 60:
                # New physical intent/availability allows one fresh attempt, while
                # periodic watchdog ticks remain silent after an unconfirmed launch.
                self.last_rearm[echo] = time.time()
                self.blocked.pop(echo, None)
                self.pending.pop(echo, None)
                await self.save()
            if not retry and self._transitioning(echo):
                return
            # Only an unconfirmed launch can earn one retry. Probe again even if
            # the normal health result was cached. Re-check all gates after I/O.
            healthy = await self.check(force=retry)
            if await self._cancelled(echo, previous, report) or not healthy:
                return
            if retry and (skipped := self._retry_exclusion(echo)):
                return await self._missed(echo, skipped)
            if not retry and self._transitioning(echo):
                return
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
            if retry and (skipped := self._retry_exclusion(echo)):
                self.retried.discard(echo)
                return await self._missed(echo, skipped)
            if not retry and self._transitioning(echo):
                self.pending.pop(echo, None)
                await self.save()
                return
            try:
                await self.hass.services.async_call('media_player', 'play_media', {
                    'entity_id': echo, 'media': {'media_content_type': 'custom',
                                               'media_content_id': 'open studio panel lab'}}, blocking=True)
            except Exception:
                if not await self._cancelled(echo, started, report):
                    await self.block(echo, 'Home Assistant could not send the dashboard launch request to Alexa.')
