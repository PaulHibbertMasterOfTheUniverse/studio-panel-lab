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
from homeassistant.helpers.event import async_track_time_interval
from homeassistant.helpers.network import get_url, NoURLAvailableError
from homeassistant.helpers.storage import Store
from homeassistant.exceptions import ServiceValidationError

DOMAIN = 'studio_panel_lab'
STATUS = 'sensor.studio_panel_lab_recovery'
_LOGGER = logging.getLogger(__name__)
DEFAULTS = {'notify_services': [], 'public_url': '', 'check_local_host': True}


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
        self.hass.bus.async_listen_once(EVENT_HOMEASSISTANT_STARTED, self.tick)

        async def recover(call):
            echo = call.data['echo_show']
            if echo not in self.sensors:
                raise ServiceValidationError('Register this Echo Show first.')
            await self.request(echo)

        self.hass.services.async_register(DOMAIN, 'recover_display', recover,
            schema=vol.Schema({vol.Required('echo_show'): str}))

        @websocket_api.websocket_command({vol.Required('type'): DOMAIN + '/recovery',
            vol.Optional('config'): dict, vol.Optional('retry'): str})
        @websocket_api.async_response
        async def manage(hass, connection, message):
            if not connection.user.is_admin:
                connection.send_error(message['id'], 'unauthorized', 'Administrator access required')
                return
            if 'config' in message:
                try:
                    self.config = validate_config(message['config'])
                except (ValueError, TypeError) as exc:
                    connection.send_error(message['id'], 'invalid_config', str(exc))
                    return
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
                'problem': self.problem, 'blocked': self.blocked, 'pending': self.pending})
        websocket_api.async_register_command(self.hass, manage)

    async def stop(self, event):
        if self.unsubscribe:
            self.unsubscribe()

    async def save(self):
        await self.store.async_save({'config': self.config, 'problem': self.problem, 'announced': self.announced, 'blocked': self.blocked, 'pending': self.pending})
        self.publish()

    def publish(self):
        self.hass.states.async_set(STATUS, 'paused' if self.problem or self.blocked else 'ready', {
            'friendly_name': 'Studio Panel Lab recovery protection',
            'problem': self.problem, 'paused_echoes': dict(self.blocked),
            'automatic_resume': 'Connection failures resume after two healthy checks; launch failures resume on a fresh dashboard check-in or Retry recovery.',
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

    async def block(self, echo, reason):
        self.pending.pop(echo, None)
        if echo not in self.blocked:
            self.blocked[echo] = reason
            await self.save()
            name = self.hass.states.get(echo)
            label = name.attributes.get('friendly_name', 'Echo Show') if name else 'Echo Show'
            await self.notify(label + ': ' + reason + ' Repeated launch requests are paused. A fresh dashboard check-in resumes automatically. You can also use Retry recovery in Studio Panel Lab Manager.')

    async def tick(self, event):
        await self.check()
        # A known connection outage is recoverable by silent probes. Do not
        # turn its in-flight launches into unrelated sticky launch failures.
        if self.problem and self.pending:
            self.pending.clear()
            await self.save()
        for echo in list(self.blocked):
            if echo in self.sensors and self.fresh(echo):
                self.blocked.pop(echo, None)
                await self.save()
        for echo, started in list(self.pending.items()):
            if self.fresh(echo, started) or (self.runtime.get('youtube') and self.runtime['youtube'].active(echo)):
                self.pending.pop(echo, None)
                await self.save()
            elif time.time() - started >= 45:
                await self.block(echo, 'Alexa was asked to open the skill, but no fresh dashboard check-in arrived within 45 seconds.')

    async def request(self, echo):
        async with self.launch_locks.setdefault(echo, asyncio.Lock()):
            youtube = self.runtime.get('youtube')
            if (youtube and youtube.active(echo)) or self.fresh(echo):
                return
            if not await self.check() or echo in self.blocked:
                return
            if echo in self.pending:
                if time.time() - self.pending[echo] >= 45:
                    await self.block(echo, 'Alexa did not return a fresh dashboard check-in after the last launch request.')
                return
            # Record before calling Alexa, so concurrent/repeating watchdogs cannot repeat it.
            self.pending[echo] = time.time()
            await self.save()
            try:
                await self.hass.services.async_call('media_player', 'play_media', {
                    'entity_id': echo, 'media': {'media_content_type': 'custom',
                                               'media_content_id': 'open studio panel lab'}}, blocking=True)
            except Exception:
                await self.block(echo, 'Home Assistant could not send the dashboard launch request to Alexa.')
