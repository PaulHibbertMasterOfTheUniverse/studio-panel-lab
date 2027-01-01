import importlib.util,unittest
from types import SimpleNamespace
from pathlib import Path
p=Path(__file__).parents[1]/'custom_components/studio_panel_lab'
spec=importlib.util.spec_from_file_location('direct_voice',p/'direct_voice.py');m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m)
class TestDirect(unittest.TestCase):
 def setUp(self):
  self.states={'cover.curtains':SimpleNamespace(state='open',attributes={'friendly_name':'Dining room curtains'}),'light.office':SimpleNamespace(state='on',attributes={'friendly_name':'Office lights'})}
  self.settings={'entities':list(self.states),'aliases':{'cover.curtains':['Kitchen curtains']}}
 def plan(self,v,t):return m.plan(self.states,None,self.settings,v,t)
 def test_aliases(self):
  self.assertEqual(self.plan('close','kitchen curtains'),('cover','close_cover',{'entity_id':'cover.curtains'}))
  self.assertEqual(self.plan('open','Dining room curtains')[1],'open_cover')
 def test_allowlist(self):
  self.settings['entities']=['light.office']
  with self.assertRaises(ValueError):self.plan('open','Kitchen curtains')
 def test_ambiguity(self):
  self.settings['aliases']['light.office']=['Kitchen curtains']
  with self.assertRaises(ValueError):self.plan('open','Kitchen curtains')
 def test_percentage(self):
  self.assertEqual(self.plan('set','office lights to 50 percent')[2]['brightness_pct'],50)
  self.assertEqual(self.plan('set','kitchen curtains to 25%')[2]['position'],25)
  for v in ('-1','101'):
   with self.assertRaises(ValueError):self.plan('set','office lights to '+v+' percent')
 def test_short_brightness_only_changes_a_selected_light(self):
  self.settings['aliases']['light.office']=['desk lamp']
  self.assertEqual(self.plan('dim','desk lamp to 20 percent'),('light','turn_on',{'entity_id':'light.office','brightness_pct':20}))
  for domain in ('cover','climate','media_player','fan','switch'):
   entity=domain+'.test'
   self.states[entity]=SimpleNamespace(state='on',attributes={'friendly_name':'test '+domain})
   self.settings['entities'].append(entity)
   with self.assertRaises(ValueError):self.plan('dim','test '+domain+' to 20 percent')
  self.settings['entities'].remove('light.office')
  with self.assertRaises(ValueError):self.plan('dim','desk lamp to 20 percent')
 def test_unavailable(self):
  self.states['cover.curtains'].state='unavailable'
  with self.assertRaises(ValueError):self.plan('open','Kitchen curtains')
 def test_computed_alias_marker(self):
  registry=SimpleNamespace(async_get=lambda entity_id:SimpleNamespace(aliases=[object(), 'Dining curtains'] if entity_id=='cover.curtains' else [object()]))
  self.assertEqual(m.plan(self.states,registry,self.settings,'open','Dining curtains')[2]['entity_id'],'cover.curtains')
 def test_no_unsupported(self):
  for verb in ('unlock','disarm','delete','turn on'):
   with self.assertRaises(ValueError):self.plan(verb,'Kitchen curtains')
 def test_internal_name_marker(self):
  self.states['light.office'].attributes['friendly_name']=object()
  self.assertEqual(self.plan('open','Kitchen curtains')[1],'open_cover')
 def test_scripts(self):
  self.states['script.studio']=SimpleNamespace(state='off',attributes={'friendly_name':'Studio mode'})
  self.settings['entities'].append('script.studio')
  self.assertEqual(self.plan('activate','Studio mode')[:2],('script','turn_on'))
if __name__=='__main__':unittest.main()
