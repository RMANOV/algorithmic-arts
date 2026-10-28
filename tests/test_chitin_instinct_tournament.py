import sys,unittest,importlib.util
from pathlib import Path
root=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(root/'CHITIN'))
p=root/'CHITIN'/'lab'/'instinct_tournament'/'runner.py'
spec=importlib.util.spec_from_file_location('instinct_tournament_test',p)
module=importlib.util.module_from_spec(spec);sys.modules[spec.name]=module;spec.loader.exec_module(module)

class TournamentContractTests(unittest.TestCase):
    def test_paired_method_roles_match_for_all_instinct_positions(self):
        before=module.HORIZON;module.HORIZON=1
        try:
            for pos in range(6):
                planner=module.run_world('instinct',42,pos,'planner')
                instinct=module.run_world('instinct',42,pos,'instinct')
                self.assertEqual(planner['start_methods'],instinct['start_methods'])
                self.assertEqual(planner['start_methods'][pos],'Reflex')
                self.assertTrue(planner['horizon_censored'])
        finally:module.HORIZON=before

    def test_guard_role_swap_at_each_position(self):
        before=module.HORIZON;module.HORIZON=1
        try:
            for pos in range(6):
                off=module.run_world('guard',42,pos,'off')
                on=module.run_world('guard',42,pos,'on')
                self.assertEqual(off['start_methods'],on['start_methods'])
                self.assertEqual(on['start_methods'][pos],'Lookahead')
        finally:module.HORIZON=before

if __name__=='__main__':unittest.main()
