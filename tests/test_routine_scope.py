"""The same spoken phrase never controls another Echo's room."""
import importlib.util
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock
import unittest
spec=importlib.util.spec_from_file_location('routine_scope',Path(__file__).parents[1]/'custom_components/studio_panel_lab/routines.py')
r=importlib.util.module_from_spec(spec);spec.loader.exec_module(r)
class ScopeTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.a={'phrase':'Chill out mode','echo_show':'media_player.a','steps':[{'entity_id':'script.a'}]}
        self.b={'phrase':'chill out mode','echo_show':'media_player.b','steps':[{'entity_id':'script.b'}]}
        self.routines={'a':self.a,'b':self.b,'legacy':{'phrase':'chill out mode','steps':[{'entity_id':'script.wrong'}]}}
    async def test_identical_phrase_selects_requesting_echo(self):
        self.assertIs(r.select_routine(self.routines,'  CHILL out mode ', 'media_player.a'),self.a)
        self.assertIs(r.select_routine(self.routines,'chill out mode', 'media_player.b'),self.b)
    async def test_unknown_room_never_falls_back_to_legacy_shared(self):
        self.assertIsNone(r.select_routine(self.routines,'chill out mode','media_player.other'))
    async def test_legacy_shared_routines_remain_usable(self):
        shared={'x':{'phrase':'shared routine','steps':[]}}
        self.assertEqual(r.select_routine(shared,'shared routine','media_player.b'),shared['x'])
    async def test_only_selected_room_actions_execute(self):
        call=AsyncMock();hass=SimpleNamespace(states=SimpleNamespace(get=lambda e:object()),services=SimpleNamespace(has_service=lambda *a:True,async_call=call))
        await r.execute_routine(hass,r.select_routine(self.routines,'chill out mode','media_player.b'),lambda step:('script','turn_on',{'entity_id':step['entity_id']}))
        call.assert_awaited_once_with('script','turn_on',{'entity_id':'script.b'},blocking=True)
    async def test_missing_action_prevents_partial_execution(self):
        call=AsyncMock();hass=SimpleNamespace(states=SimpleNamespace(get=lambda e:None),services=SimpleNamespace(has_service=lambda *a:True,async_call=call))
        with self.assertRaises(ValueError):await r.execute_routine(hass,self.a,lambda step:('script','turn_on',{'entity_id':step['entity_id']}))
        call.assert_not_called()
