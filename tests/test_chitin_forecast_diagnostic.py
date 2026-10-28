import importlib.util
import sys
import types
import unittest
from pathlib import Path

path=Path(__file__).resolve().parents[1]/'CHITIN'/'lab'/'forecast_diagnostic'/'diagnostic.py'
spec=importlib.util.spec_from_file_location('forecast_diagnostic_test',path)
diagnostic=importlib.util.module_from_spec(spec)
sys.modules[spec.name]=diagnostic
spec.loader.exec_module(diagnostic)


class TestTracker(unittest.TestCase):
    def test_outcome_only_at_50_ticks_and_correct_uid(self):
        t=diagnostic.Tracker()
        t.observe(3,4,100,80,'MINE',True,'Scarcity')
        t.finish_tick(3,149,{4:types.SimpleNamespace(energy=60)},'Scarcity')
        self.assertEqual(len(t.records),0)
        t.finish_tick(3,150,{4:types.SimpleNamespace(energy=60)},'Siege')
        self.assertEqual(t.records[0]['event'],'observed')
        self.assertEqual(t.records[0]['energy'],60)
        self.assertEqual(t.records[0]['target_mode'],'Siege')

    def test_uid_and_epoch_isolation(self):
        t=diagnostic.Tracker()
        t.observe(1,3,10,85,'BUILD',True,'Scarcity')
        t.observe(1,4,10,70,'MINE',True,'Scarcity')
        t.observe(2,3,10,75,'MINE',True,'Siege')
        t.die(1,3,20)
        self.assertEqual(len(t.records),1)
        self.assertEqual((t.records[0]['event'],t.records[0]['epoch'],t.records[0]['uid']),('death',1,3))
        self.assertEqual(len(t.pending),2)
        t.censor_epoch(1,22)
        self.assertEqual(t.records[-1]['event'],'epoch_censored')
        self.assertEqual(t.pending[0]['epoch'],2)
        t.censor_remaining(30)
        self.assertEqual(t.records[-1]['event'],'cutoff_censored')

    def test_overlapping_forecasts_are_not_overwritten(self):
        t=diagnostic.Tracker()
        t.observe(1,7,100,80,'BUILD',True,'Scarcity')
        t.birth(1,7,100,True)
        t.observe(1,7,110,65,'MINE',True,'Scarcity')
        self.assertEqual(len(t.pending),2)
        self.assertTrue(t.pending[0]['build_executed'])
        t.finish_tick(1,150,{7:types.SimpleNamespace(energy=53)},'Scarcity')
        self.assertEqual(len(t.records),1)
        self.assertEqual(t.pending[0]['target_tick'],160)

    def test_missing_uid_is_censored_not_death(self):
        t=diagnostic.Tracker()
        t.observe(1,7,1,80,'MINE',True,'Siege')
        t.finish_tick(1,51,{},'Siege')
        self.assertEqual(t.records[0]['event'],'missing_censored')

    def test_ineligible_updates_history_without_creating_forecast(self):
        t=diagnostic.Tracker()
        t.observe(1,7,10,90,'MINE',False,'Siege')
        self.assertEqual(len(t.pending),0)
        t.observe(1,7,20,80,'BUILD',True,'Siege')
        self.assertTrue(t.pending[0]['history_available'])
        self.assertAlmostEqual(t.pending[0]['candidate'],27.4)

    def test_action_aware_baseline_accounts_for_build_split(self):
        t=diagnostic.Tracker()
        t.observe(1,1,20,80,'BUILD',True,'Siege')
        t.observe(1,2,20,80,'MINE',True,'Siege')
        self.assertAlmostEqual(t.pending[0]['action_aware'],37.4)
        self.assertAlmostEqual(t.pending[0]['candidate'],37.4)
        self.assertEqual(t.pending[1]['action_aware'],80)
        self.assertEqual(t.pending[1]['candidate'],80)

    def test_observer_does_not_change_actions_trace_or_rng(self):
        a,_=diagnostic.prepare_world(9350,1,'Scarcity',observed=False,episode_ticks=300)
        b,_=diagnostic.prepare_world(9350,1,'Scarcity',observed=True,episode_ticks=300)
        for _ in range(180):
            a.step();b.step()
        self.assertEqual(a.rng.getstate(),b.rng.getstate())
        self.assertEqual(a.tie_rng.getstate(),b.tie_rng.getstate())
        self.assertEqual(a.snapshot(),b.snapshot())
        self.assertEqual([(x.uid,x.action,x.target,x.trace) for x in a.agents],
                         [(x.uid,x.action,x.target,x.trace) for x in b.agents])


if __name__=='__main__':
    unittest.main()
