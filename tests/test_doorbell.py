"""Run with voluptuous installed; HA boundaries are replaced by small fakes."""
import ast
import asyncio
from contextlib import asynccontextmanager
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, Mock
import voluptuous as vol

source = Path(__file__).parents[1] / 'custom_components/studio_panel_lab/doorbell.py'
tree = ast.parse(source.read_text())
tree.body = [node for node in tree.body if not isinstance(node, ast.ImportFrom)
             or not node.module.startswith('homeassistant')]
commands = []
class Store:
    def __init__(self, *args):
        self.async_load = AsyncMock(return_value=None)
        self.async_save = AsyncMock()
class HomeAssistantError(Exception):
    pass
namespace = dict(callback=lambda f:f, EVENT_HOMEASSISTANT_STOP='stop', Store=Store,
    HomeAssistantError=HomeAssistantError, cv=SimpleNamespace(entity_id=str),
    async_track_state_change_event=Mock(return_value=Mock()),
    websocket_api=SimpleNamespace(websocket_command=lambda _:lambda f:f,
        async_response=lambda f:f, async_register_command=lambda h,f:commands.append(f)))
exec(compile(tree, str(source), 'exec'), namespace)
Doorbell = namespace['DoorbellTakeover']

# The Mac's bundled Python can be older than Home Assistant's Python runtime.
if not hasattr(asyncio, 'timeout'):
    @asynccontextmanager
    async def timeout(_):
        yield
    asyncio.timeout = timeout

class DoorbellTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.layout = {'camera':'camera.original', 'camera_rotation':'90',
                       'camera_dewarp':True, 'pages':[1,2], 'controls':[], 'scripts':[]}
        self.runtime = {'layouts':{'sensor.panel':self.layout}, 'page_requests':{}, 'layout_requests':{}}
        self.hass = SimpleNamespace(states=SimpleNamespace(get=lambda _:object()),
            services=SimpleNamespace(async_call=AsyncMock()), bus=SimpleNamespace(async_listen_once=Mock()),
            async_create_background_task=lambda coro,name:asyncio.create_task(coro))
        self.door = Doorbell(self.hass,self.runtime,{'media_player.echo':'sensor.panel'}, {'allow_camera_snapshot':True})
        self.config = dict(namespace['DEFAULTS'], enabled=True, trigger='binary_sensor.doorbell',
                           camera='camera.doorbell', targets=['media_player.echo'])
        self.door.config = self.config

    async def test_disabled_by_default_and_admin_only(self):
        door = Doorbell(self.hass,self.runtime,{}, {})
        self.assertFalse(door.config['enabled'])
        await door.setup()
        connection=SimpleNamespace(user=SimpleNamespace(is_admin=False),send_error=Mock(),send_result=Mock())
        await commands[-1](self.hass,connection,{'id':1,'config':self.config})
        connection.send_error.assert_called_once()
        door.store.async_save.assert_not_awaited()

    async def test_validation_rejects_unregistered_target_and_disabled_page(self):
        self.door.validate(self.config)
        for change in ({'targets':['media_player.other']},{'return_page':3},{'camera':'light.wrong'}, {'trigger':'sensor.wrong'}):
            with self.assertRaises(ValueError):self.door.validate(dict(self.config,**change))
        with self.assertRaises(vol.Invalid):namespace['SCHEMA'](dict(self.config,zoom=250))
        with self.assertRaises(vol.Invalid):namespace['SCHEMA'](dict(self.config,duration=0))

    async def test_existing_settings_migrate_to_ring_only(self):
        legacy = {k:v for k,v in self.config.items() if k not in {'ring_enabled','person_enabled','person_trigger'}}
        self.door.store.async_load.return_value = legacy
        await self.door.setup()
        self.assertTrue(self.door.config['ring_enabled'])
        self.assertFalse(self.door.config['person_enabled'])
        self.assertIsNone(self.door.config['person_trigger'])

    async def test_checkbox_combinations_route_only_selected_triggers(self):
        self.door.run = AsyncMock()
        for ring,person in [(True,False),(False,True),(True,True)]:
            self.door.config = dict(self.config, ring_enabled=ring, person_enabled=person,
                                    person_trigger='binary_sensor.person')
            self.door.validate(self.door.config)
            for entity,expected in [('binary_sensor.doorbell',ring),('binary_sensor.person',person),('binary_sensor.other',False)]:
                self.door.active.clear()
                self.door.changed(SimpleNamespace(data={'entity_id':entity,
                    'old_state':SimpleNamespace(state='off'),'new_state':SimpleNamespace(state='on')}))
                self.assertEqual(bool(self.door.active),expected,(ring,person,entity))
                await asyncio.gather(*self.door.tasks.values())
                self.door.tasks.clear()
        with self.assertRaises(ValueError):
            self.door.validate(dict(self.config,ring_enabled=False,person_enabled=False))

    async def test_person_only_needs_no_ring_entity_and_rejects_wrong_sensor(self):
        config=dict(self.config,ring_enabled=False,trigger=None,person_enabled=True,person_trigger='binary_sensor.person')
        self.door.validate(config)
        for person in (None,'sensor.wrong','event.motion'):
            with self.assertRaises(ValueError):self.door.validate(dict(config,person_trigger=person))

    async def test_person_attribute_reset_and_clear_do_not_trigger(self):
        self.door.config=dict(self.config,ring_enabled=False,person_enabled=True,person_trigger='binary_sensor.person')
        for old,new in [(None,'on'),('unknown','on'),('unavailable','on'),('on','on'),('on','off')]:
            self.door.changed(SimpleNamespace(data={'entity_id':'binary_sensor.person',
                'old_state':SimpleNamespace(state=old) if old else None,'new_state':SimpleNamespace(state=new)}))
        self.assertFalse(self.door.active)
        self.hass.services.async_call.assert_not_awaited()

    async def test_subscriptions_follow_selected_triggers(self):
        tracker=namespace['async_track_state_change_event']
        for ring,person,expected in [(True,False,['binary_sensor.doorbell']),
                (False,True,['binary_sensor.person']),(True,True,['binary_sensor.doorbell','binary_sensor.person'])]:
            self.door.config=dict(self.config,ring_enabled=ring,person_enabled=person,person_trigger='binary_sensor.person')
            tracker.reset_mock();self.door.listen()
            self.assertEqual(tracker.call_args.args[1],expected)
        self.door.config['enabled']=False;tracker.reset_mock();self.door.listen();tracker.assert_not_called()

    async def test_temporary_camera_is_scoped_and_layout_is_unchanged(self):
        self.door.active['media_player.echo']=self.config
        effective=self.door.layout('media_player.echo',self.layout)
        self.assertEqual(effective['camera_zoom'],125)
        self.assertEqual(effective['camera'],'camera.doorbell')
        self.assertEqual(self.layout['camera'],'camera.original')
        self.assertIs(self.door.layout('media_player.other',self.layout),self.layout)
        self.assertTrue(self.door.camera_allowed('camera.doorbell','auto',False))
        self.assertFalse(self.door.camera_allowed('camera.other','auto',False))
        self.assertFalse(self.door.camera_allowed('camera.doorbell','90',False))

    async def test_same_camera_preserves_existing_correction(self):
        self.door.active['media_player.echo']=dict(self.config,camera='camera.original')
        effective=self.door.layout('media_player.echo',self.layout)
        self.assertEqual(effective['camera_rotation'],'90')
        self.assertTrue(effective['camera_dewarp'])

    async def test_doorbell_preempts_youtube_and_still_returns(self):
        held = {'active': True}
        async def release(echo):
            self.assertEqual(echo, 'media_player.echo')
            held['active'] = False
        youtube = SimpleNamespace(active=lambda echo:held['active'], manual_return=AsyncMock(side_effect=release))
        self.runtime['youtube'] = youtube
        async def service(*args, **kwargs):
            self.assertFalse(held['active'], 'Release the video hold before requesting the camera')
        self.hass.services.async_call.side_effect = service
        config = dict(self.config, duration=0)
        self.door.active['media_player.echo'] = config
        await self.door.run('media_player.echo', config)
        youtube.manual_return.assert_awaited_once_with('media_player.echo')
        self.assertFalse(self.door.active)
        self.assertEqual(self.runtime['page_requests']['sensor.panel'][0], 0)
        self.assertEqual(self.hass.services.async_call.call_args.args[:2], ('studio_panel_lab', 'show_page'))

    async def test_ring_returns_after_open_failure(self):
        self.hass.services.async_call.side_effect=[HomeAssistantError(),None]
        config=dict(self.config,duration=0)
        self.door.active['media_player.echo']=config
        await self.door.run('media_player.echo',config)
        self.assertFalse(self.door.active)
        self.assertEqual(self.runtime['page_requests']['sensor.panel'][0],0)
        self.assertEqual(self.hass.services.async_call.call_args.args[:2],('studio_panel_lab','show_page'))

    async def test_second_ring_restarts_timer_without_early_return(self):
        # A very short duration verifies that a cancelled run cannot return an Echo early.
        self.config['duration']=0.04
        event=SimpleNamespace(data={'entity_id':'binary_sensor.doorbell','old_state':SimpleNamespace(state='off'),'new_state':SimpleNamespace(state='on')})
        self.door.changed(event)
        await asyncio.sleep(0.02)
        first=self.door.tasks['media_player.echo']
        self.door.changed(event)
        second=self.door.tasks['media_player.echo']
        await asyncio.sleep(0.025)
        self.assertTrue(first.done())
        self.assertIn('media_player.echo',self.door.active)
        self.assertEqual(self.hass.services.async_call.await_count,2)
        await second
        self.assertEqual(self.hass.services.async_call.await_count,3)
        self.assertFalse(self.door.tasks)

    async def test_person_then_ring_share_timer_and_return_once(self):
        self.config.update(person_enabled=True,person_trigger='binary_sensor.person',duration=0.04)
        event=lambda entity:SimpleNamespace(data={'entity_id':entity,
            'old_state':SimpleNamespace(state='off'),'new_state':SimpleNamespace(state='on')})
        self.door.changed(event('binary_sensor.person'))
        await asyncio.sleep(0.02)
        first=self.door.tasks['media_player.echo']
        self.door.changed(event('binary_sensor.doorbell'))
        second=self.door.tasks['media_player.echo']
        await asyncio.sleep(0.025)
        self.assertTrue(first.done())
        self.assertIn('media_player.echo',self.door.active)
        await second
        returns=[call for call in self.hass.services.async_call.call_args_list
                 if call.args[:2]==('studio_panel_lab','show_page')]
        self.assertEqual(len(returns),1)
        self.assertFalse(self.door.active)

    async def test_startup_and_attribute_updates_do_not_ring(self):
        for old,new in ((None,'on'),('unknown','on'),('on','on'),('on','off')):
            self.door.changed(SimpleNamespace(data={'old_state':SimpleNamespace(state=old) if old else None,
                                                   'new_state':SimpleNamespace(state=new)}))
        self.assertFalse(self.door.active)
        self.hass.services.async_call.assert_not_awaited()

    async def test_disabling_restores_active_display(self):
        await self.door.setup()
        self.door.active['media_player.echo']=self.config
        conn=SimpleNamespace(user=SimpleNamespace(is_admin=True),send_error=Mock(),send_result=Mock())
        await commands[-1](self.hass,conn,{'id':1,'config':dict(self.config,enabled=False)})
        self.assertFalse(self.door.active)
        self.assertFalse(self.door.config['enabled'])
        self.door.store.async_save.assert_awaited_once()
        self.assertEqual(self.hass.services.async_call.call_args.args[:2],('studio_panel_lab','show_page'))

if __name__=='__main__':unittest.main()
