"""Persistent external YouTube hold with explicit return and optional room vacancy."""
from __future__ import annotations
import asyncio
import json
import logging
import re
import time
import urllib.parse
import urllib.request
from datetime import timedelta
from pathlib import Path
from homeassistant.core import callback
from homeassistant.helpers.event import async_track_state_change_event, async_track_time_interval
from homeassistant.helpers.storage import Store

_LOGGER = logging.getLogger(__name__)
EMPTY_SECONDS = 510

def youtube_video(query):
    """Resolve a public search to a watch URL; never return an arbitrary host."""
    if not query:
        return 'https://www.youtube.com/'
    url = 'https://www.youtube.com/results?search_query=' + urllib.parse.quote(query)
    req = urllib.request.Request(url, headers={'User-Agent':'Mozilla/5.0','Accept-Language':'en-GB,en;q=0.9'})
    with urllib.request.urlopen(req, timeout=5) as response:
        html = response.read(3000000).decode('utf-8', errors='replace')
    match = re.search(r'(?:var\s+ytInitialData\s*=|window\["ytInitialData"\]\s*=)\s*', html)
    if not match:
        raise ValueError('YouTube search is currently unavailable. Please try again.')
    data, _ = json.JSONDecoder().raw_decode(html[match.end():])
    # Restrict lookup to organic search contents; exclude ads, suggested shelves and Shorts.
    contents = data.get('contents',{}).get('twoColumnSearchResultsRenderer',{}).get('primaryContents',{}).get('sectionListRenderer',{}).get('contents',[])
    for section in contents:
        for item in section.get('itemSectionRenderer',{}).get('contents',[]):
            video = item.get('videoRenderer',{})
            video_id = video.get('videoId','')
            if re.fullmatch(r'[A-Za-z0-9_-]{11}', video_id):
                return 'https://www.youtube.com/watch?v=' + video_id + '&autoplay=1'
    raise ValueError('I could not find a playable YouTube result for that title.')

class YoutubeSessions:
    def __init__(self, hass, runtime):
        self.hass, self.runtime = hass, runtime
        self.store = Store(hass, 1, 'studio_panel_lab.youtube_sessions')
        self.config = {}
        self.sessions = {}
        self.clear_since = {}
        self.locks = {}
        self.retry_after = {}

    async def setup(self):
        path = self.hass.config.path('studio_panel_lab_youtube.json')
        self.config = await self.hass.async_add_executor_job(lambda: json.loads(Path(path).read_text()) if Path(path).is_file() else {})
        registered = set(self.runtime['echo_bindings'].values())
        self.config = {e:self.config.get(e, {'sensors':[], 'recovery':None}) for e in registered}
        saved = await self.store.async_load() or {}
        self.sessions = {e:v for e,v in saved.items() if e in self.config and e in self.runtime['echo_bindings'].values()}
        for echo in self.config:
            self.locks[echo] = asyncio.Lock()
            self.publish(echo)
        sensors = sorted({e for c in self.config.values() for e in c['sensors']})
        if sensors:
            async_track_state_change_event(self.hass, sensors, self.state_changed)
        async_track_time_interval(self.hass, self.tick, timedelta(seconds=1))
        self.hass.bus.async_listen_once('homeassistant_started', self.started)

    def active(self, echo):
        return echo in self.sessions

    def sensor(self, echo):
        return 'sensor.studio_panel_lab_youtube_' + echo.split('.',1)[1]

    def all_clear(self, echo):
        sensors = self.config[echo]['sensors']
        return bool(sensors) and all(self.hass.states.is_state(e,'off') for e in sensors)

    @callback
    def publish(self, echo):
        self.hass.states.async_set(self.sensor(echo), 'active' if self.active(echo) else 'idle', {
            'friendly_name':'Studio Panel Lab YouTube ' + echo.split('.',1)[1],
            'presence_sensors':self.config[echo]['sensors'],
            'empty_seconds_required':EMPTY_SECONDS,
            'query':self.sessions.get(echo,{}).get('query',''),
            'all_sensors_clear':self.all_clear(echo),
        })

    async def started(self, event):
        for echo in self.sessions:
            await self.disable_recovery(echo)
            self.track_empty(echo)

    async def disable_recovery(self, echo):
        automation = self.config[echo].get('recovery')
        if not automation:
            return
        await self.hass.services.async_call('automation','turn_off',{'entity_id':automation,'stop_actions':True},blocking=True)

    async def start(self, echo, query):
        if echo not in self.runtime['echo_bindings'].values():
            raise ValueError('Register this Echo in Studio Panel Lab first.')
        if echo not in self.config:
            self.config[echo] = {'sensors':[], 'recovery':None}
            self.locks[echo] = asyncio.Lock()
        if not isinstance(query,str) or len(query)>100 or any(ord(c)<32 for c in query):
            raise ValueError('Please give a YouTube title of up to 100 characters.')
        query = query.strip()
        url = await self.hass.async_add_executor_job(youtube_video,query)
        async with self.locks[echo]:
            old = self.sessions.get(echo)
            self.sessions[echo] = {'query':query,'resume_recovery':old.get('resume_recovery',False) if old else bool(self.config[echo].get('recovery') and self.hass.states.is_state(self.config[echo]['recovery'],'on'))}
            # Persist and stop running watchdog actions before the external page is opened.
            await self.store.async_save(self.sessions)
            try:
                await self.disable_recovery(echo)
            except Exception:
                if old is None: self.sessions.pop(echo,None)
                else: self.sessions[echo]=old
                await self.store.async_save(self.sessions)
                self.publish(echo)
                raise
            doorbell = self.runtime.get('doorbell')
            if doorbell:
                task = doorbell.tasks.pop(echo,None)
                if task:
                    task.cancel()
                    await asyncio.gather(task,return_exceptions=True)
                doorbell.active.pop(echo,None)
            self.clear_since.pop(echo,None)
            self.retry_after.pop(echo,None)
            fingerprint = next(f for f,e in self.runtime['echo_bindings'].items() if e == echo)
            sensor = self.runtime['display_bindings'][fingerprint]
            self.runtime['page_requests'].pop(sensor,None)
            self.runtime['layout_requests'].pop(sensor,None)
            self.track_empty(echo)
            self.publish(echo)
        return {'url':url,'query':query,'active':True,'empty_seconds':EMPTY_SECONDS}

    async def manual_return(self, echo):
        """Release a hold only after an explicit dashboard launch on that same Echo."""
        if echo not in self.locks or not self.active(echo):
            return {'active':False}
        async with self.locks[echo]:
            saved = self.sessions.pop(echo,None)
            self.clear_since.pop(echo,None)
            self.retry_after.pop(echo,None)
            await self.store.async_save(self.sessions)
            self.publish(echo)
            if saved and saved.get('resume_recovery') and self.config[echo].get('recovery'):
                await self.hass.services.async_call('automation','turn_on',{'entity_id':self.config[echo]['recovery']},blocking=True)
            return {'active':False}

    @callback
    def track_empty(self, echo):
        if self.all_clear(echo): self.clear_since.setdefault(echo,time.monotonic())
        else: self.clear_since.pop(echo,None)

    @callback
    def state_changed(self, event):
        for echo in self.sessions:
            if event.data['entity_id'] in self.config[echo]['sensors']:
                self.track_empty(echo)
                self.publish(echo)

    async def tick(self, now):
        for echo in list(self.sessions):
            self.track_empty(echo)
            since = self.clear_since.get(echo)
            if since is not None and time.monotonic()-since>=EMPTY_SECONDS and time.monotonic()>=self.retry_after.get(echo,0):
                if not self.locks[echo].locked():
                    await self.finish(echo)

    async def finish(self, echo):
        async with self.locks[echo]:
            since = self.clear_since.get(echo)
            if not self.active(echo) or not self.all_clear(echo) or since is None or time.monotonic()-since<EMPTY_SECONDS:
                return
            saved = self.sessions[echo]
            try:
                # Opening the skill replaces the external YouTube page. Keep the hold until sent.
                await self.hass.services.async_call('media_player','play_media',{'entity_id':echo,'media':{'media_content_type':'custom','media_content_id':'open studio panel lab'}},blocking=True)
            except Exception:
                self.retry_after[echo]=time.monotonic()+30
                _LOGGER.warning('YouTube vacancy return failed for %s; keeping the recovery hold',echo)
                return
            self.sessions.pop(echo,None)
            self.clear_since.pop(echo,None)
            await self.store.async_save(self.sessions)
            self.publish(echo)
            if saved.get('resume_recovery'):
                await self.hass.services.async_call('automation','turn_on',{'entity_id':self.config[echo]['recovery']},blocking=True)
            _LOGGER.info('YouTube ended after all room sensors stayed clear for 510 seconds: %s',echo)
