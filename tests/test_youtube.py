import sys,types,unittest,asyncio,time
from unittest.mock import patch,AsyncMock
from pathlib import Path
for name in ['homeassistant','homeassistant.core','homeassistant.helpers','homeassistant.helpers.event','homeassistant.helpers.storage']:
    sys.modules.setdefault(name,types.ModuleType(name))
sys.modules['homeassistant.core'].callback=lambda f:f
sys.modules['homeassistant.helpers.event'].async_track_state_change_event=lambda *a:None
sys.modules['homeassistant.helpers.event'].async_track_time_interval=lambda *a:None
class Store:
    def __init__(self,*a): self.async_save=AsyncMock();self.async_load=AsyncMock(return_value={})
sys.modules['homeassistant.helpers.storage'].Store=Store
import importlib.util
spec=importlib.util.spec_from_file_location('youtube_sessions',Path(__file__).parents[1]/'custom_components/studio_panel_lab/youtube.py')
m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m)
class Tests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.values={'a':'off','b':'off','c':'off','automation.recovery':'on'}
        self.hass=types.SimpleNamespace(states=types.SimpleNamespace(is_state=lambda e,s:self.values.get(e)==s,async_set=lambda *a:None),services=types.SimpleNamespace(async_call=AsyncMock()),async_add_executor_job=AsyncMock(return_value='https://www.youtube.com/watch?v=abcdefghijk&autoplay=1'))
        self.runtime={'echo_bindings':{'fp':'media_player.test'},'display_bindings':{'fp':'sensor.test'},'page_requests':{},'layout_requests':{}}
        self.x=m.YoutubeSessions(self.hass,self.runtime);self.x.config={'media_player.test':{'sensors':['a','b','c'],'recovery':'automation.recovery'}};self.x.locks={'media_player.test':asyncio.Lock()};self.echo='media_player.test'
    async def test_starts_hold_and_disables_recovery(self):
        await self.x.start(self.echo,'Bluey');self.assertTrue(self.x.active(self.echo));self.hass.services.async_call.assert_awaited_with('automation','turn_off',{'entity_id':'automation.recovery','stop_actions':True},blocking=True)
    async def test_occupied_does_not_return(self):
        await self.x.start(self.echo,'Bluey');self.values['b']='on';self.x.clear_since[self.echo]=time.monotonic()-600;await self.x.tick(None);self.assertTrue(self.x.active(self.echo));self.assertNotIn(self.echo,self.x.clear_since)
    async def test_unknown_and_missing_block(self):
        for v in ['unknown','unavailable',None]:
            await self.x.start(self.echo,'Bluey');self.values['c']=v;self.x.clear_since[self.echo]=time.monotonic()-600;await self.x.tick(None);self.assertTrue(self.x.active(self.echo))
    async def test_return_after_510_and_restore_watchdog(self):
        await self.x.start(self.echo,'Bluey');self.x.clear_since[self.echo]=time.monotonic()-510;await self.x.tick(None);self.assertFalse(self.x.active(self.echo));self.assertTrue(any(c.args[:2]==('media_player','play_media') for c in self.hass.services.async_call.await_args_list));self.hass.services.async_call.assert_awaited_with('automation','turn_on',{'entity_id':'automation.recovery'},blocking=True)
    async def test_new_launch_resets_timer(self):
        await self.x.start(self.echo,'Bluey');self.x.clear_since[self.echo]=time.monotonic()-509;await self.x.start(self.echo,'Peppa');await self.x.tick(None);self.assertTrue(self.x.active(self.echo));self.assertLess(time.monotonic()-self.x.clear_since[self.echo],1)
    async def test_failed_return_keeps_hold(self):
        await self.x.start(self.echo,'Bluey');self.hass.services.async_call.side_effect=RuntimeError('offline');self.x.clear_since[self.echo]=time.monotonic()-600;await self.x.tick(None);self.assertTrue(self.x.active(self.echo));self.assertGreater(self.x.retry_after[self.echo],time.monotonic())
    async def test_previously_disabled_watchdog_stays_off(self):
        self.values['automation.recovery']='off';await self.x.start(self.echo,'Bluey');self.x.clear_since[self.echo]=time.monotonic()-600;await self.x.tick(None);self.assertFalse(any(c.args[:2]==('automation','turn_on') for c in self.hass.services.async_call.await_args_list))
    async def test_lookup_failure_does_not_create_hold(self):
        self.hass.async_add_executor_job.side_effect=ValueError('no results')
        with self.assertRaises(ValueError):await self.x.start(self.echo,'missing')
        self.assertFalse(self.x.active(self.echo));self.hass.services.async_call.assert_not_awaited()
class RestartTests(Tests):
    async def test_restored_hold_starts_fresh_observation_interval(self):
        import tempfile,json
        from unittest.mock import Mock
        with tempfile.TemporaryDirectory() as folder:
            p=Path(folder)/'youtube.json'
            p.write_text(json.dumps(self.x.config))
            self.hass.config=types.SimpleNamespace(path=lambda name:str(p))
            self.hass.bus=types.SimpleNamespace(async_listen_once=Mock())
            self.hass.async_add_executor_job=AsyncMock(side_effect=lambda fn,*args:fn(*args))
            self.x.store.async_load.return_value={self.echo:{'query':'Saved video','resume_recovery':True}}
            await self.x.setup()
            self.assertTrue(self.x.active(self.echo))
            self.assertNotIn(self.echo,self.x.clear_since)
            await self.x.started(None)
            self.assertLess(time.monotonic()-self.x.clear_since[self.echo],1)
            await self.x.tick(None)
            self.assertTrue(self.x.active(self.echo))
            self.hass.services.async_call.assert_awaited_with('automation','turn_off',{'entity_id':'automation.recovery','stop_actions':True},blocking=True)

class SearchTests(unittest.TestCase):
    def page(self,items):
        import json
        data={'contents':{'twoColumnSearchResultsRenderer':{'primaryContents':{'sectionListRenderer':{'contents':[{'itemSectionRenderer':{'contents':items}}]}}}}}
        return 'var ytInitialData = '+json.dumps(data)+';'
    def response(self,text):
        obj=unittest.mock.MagicMock();obj.__enter__.return_value.read.return_value=text.encode();return obj
    def test_organic_video_skips_ads(self):
        page=self.page([{'adSlotRenderer':{'videoRenderer':{'videoId':'advertvideo'}}},{'videoRenderer':{'videoId':'abcdefghijk'}}])
        with patch.object(m.urllib.request,'urlopen',return_value=self.response(page)):
            self.assertEqual(m.youtube_video('Bluey'),'https://www.youtube.com/watch?v=abcdefghijk&autoplay=1')
    def test_missing_or_invalid_results_fail(self):
        for page in ['consent screen',self.page([{'videoRenderer':{'videoId':'evil.example'}}])]:
            with patch.object(m.urllib.request,'urlopen',return_value=self.response(page)):
                with self.assertRaises(ValueError):m.youtube_video('Bluey')
    def test_home_needs_no_search(self):
        with patch.object(m.urllib.request,'urlopen') as fetch:
            self.assertEqual(m.youtube_video(''),'https://www.youtube.com/');fetch.assert_not_called()

class ManualTests(Tests):
    async def test_manual_default_never_auto_returns(self):
        self.x.config[self.echo]={'sensors':[],'recovery':None}
        await self.x.start(self.echo,'Bluey')
        self.x.clear_since[self.echo]=time.monotonic()-10000
        await self.x.tick(None)
        self.assertTrue(self.x.active(self.echo))
        self.hass.services.async_call.assert_not_awaited()
    async def test_manual_return_only_releases_addressed_echo(self):
        await self.x.start(self.echo,'Bluey')
        self.x.sessions['media_player.other']={'query':'Other'}
        await self.x.manual_return(self.echo)
        self.assertFalse(self.x.active(self.echo))
        self.assertTrue(self.x.active('media_player.other'))
    async def test_manual_return_no_hold_does_not_save(self):
        await self.x.manual_return(self.echo)
        self.x.store.async_save.assert_not_awaited()
if __name__=='__main__':unittest.main()
