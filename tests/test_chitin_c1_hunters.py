import contextlib
import importlib
import io
import json
import random
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "CHITIN"))

epoch_log = importlib.import_module("epoch_log")
hunter_policy = importlib.import_module("hunter_policy")
learned_empire = importlib.import_module("learned_empire")
local_empire = importlib.import_module("local_empire")
local_world = importlib.import_module("local_world")


def observe(
    tick=300,
    x=50.0,
    energy=80.0,
    health=70.0,
    metal=6.0,
    age=300,
    enemies=(),
    ore=(),
    hazards=(),
    build=False,
):
    """What a faction-0 hunter standing at (x, 30) is told by the local world."""
    legal = ["MINE", "RETREAT", "GUARD"]
    if build:
        legal.append("BUILD")
    if enemies:
        legal.extend(("ATTACK", "FLANK", "RAID"))
    return local_world.Observation(
        tick,
        7,
        0,
        x,
        30.0,
        energy,
        health,
        metal,
        age,
        0.0,
        "hunter",
        0.0,
        tuple(ore),
        tuple(enemies),
        (),
        tuple(hazards),
        tuple(legal),
    )


def prey(x=60.0, health=70.0, uid=21, trophic="forager"):
    return local_world.SeenAgent(uid, x, 30.0, health, 0.0, trophic)


class HunterRuleTests(unittest.TestCase):
    """Decisions of the C1 rule on hand-built observations (no simulation)."""

    def setUp(self):
        self.policy = hunter_policy.HunterPolicy()
        self.rng = random.Random(5)

    def decide(self, **what):
        decision = self.policy.select(observe(**what), (), self.rng)
        self.assertIn(decision.action, ("MINE", "RETREAT", "GUARD", "BUILD", "RAID"))
        return decision

    def test_pursues_visible_prey_at_raid_speed(self):
        decision = self.decide(enemies=(prey(x=60.0),))
        self.assertEqual(
            (decision.action, decision.target, decision.reason),
            ("RAID", (60.0, 30.0), "hunter: pursue"),
        )

    def test_holds_the_shield_in_contact_with_standing_prey(self):
        decision = self.decide(enemies=(prey(x=51.5),))
        self.assertEqual(
            (decision.action, decision.target, decision.reason),
            ("GUARD", (51.5, 30.0), "hunter: shielded melee"),
        )

    def test_leads_a_runner_and_keeps_raiding_in_contact(self):
        self.decide(tick=300, x=50.0, enemies=(prey(x=60.0),))
        chase = self.decide(tick=310, x=52.0, enemies=(prey(x=63.0),))
        self.assertEqual(chase.action, "RAID")
        self.assertAlmostEqual(chase.target[0], 63.0 + 0.3 * 12.0)
        contact = self.decide(tick=320, x=64.6, enemies=(prey(x=66.0),))
        self.assertEqual((contact.action, contact.reason), ("RAID", "hunter: pursue"))
        self.assertGreater(contact.target[0], 66.0)

    def test_avoids_a_close_fight_it_cannot_afford(self):
        decision = self.decide(health=25.0, enemies=(prey(x=55.0, health=70.0),))
        self.assertEqual(
            (decision.action, decision.reason),
            ("RETREAT", "hunter: avoid a losing fight"),
        )
        self.assertLess(decision.target[0], 50.0)

    def test_leaves_unaffordable_prey_alone_when_it_is_far(self):
        decision = self.decide(health=25.0, enemies=(prey(x=62.0, health=70.0),))
        self.assertEqual(
            (decision.action, decision.reason), ("RETREAT", "hunter: search")
        )

    def test_gives_up_a_chase_that_does_not_pay_and_returns_later(self):
        for tick in range(300, 371, 10):
            self.assertEqual(
                self.decide(tick=tick, enemies=(prey(),)).reason, "hunter: pursue"
            )
        given_up = self.decide(tick=380, enemies=(prey(),))
        self.assertEqual(given_up.reason, "hunter: search")
        self.assertEqual(self.policy.banned, {21: 480})
        again = self.decide(tick=481, enemies=(prey(),))
        self.assertEqual((again.action, again.reason), ("RAID", "hunter: pursue"))

    def test_observed_damage_keeps_the_chase_alive(self):
        health = 70.0
        for tick in range(300, 500, 10):
            health -= 1.0
            decision = self.decide(tick=tick, enemies=(prey(health=health),))
            self.assertEqual(decision.reason, "hunter: pursue")
        self.assertEqual(self.policy.banned, {})

    def test_follows_lost_prey_by_dead_reckoning(self):
        self.decide(tick=300, x=50.0, enemies=(prey(x=60.0),))
        self.decide(tick=310, x=52.0, enemies=(prey(x=63.0),))
        lost = self.decide(tick=320, x=55.0)
        self.assertEqual(
            (lost.action, lost.reason), ("RETREAT", "hunter: follow lost prey")
        )
        self.assertAlmostEqual(lost.target[0], 63.0 + 0.3 * 16.0)
        self.assertEqual(lost.target[1], 30.0)

    def test_collects_body_metal_first_when_young_and_unthreatened(self):
        ore = (local_world.SeenOre(52.0, 31.0, 14.0),)
        calm = self.decide(age=50, metal=1.0, ore=ore, enemies=(prey(x=60.0),))
        self.assertEqual(
            (calm.action, calm.target, calm.reason),
            ("MINE", (52.0, 31.0), "hunter: body metal"),
        )
        pressed = self.decide(age=50, metal=1.0, ore=ore, enemies=(prey(x=54.0),))
        self.assertEqual(pressed.reason, "hunter: pursue")

    def test_reproduces_when_legal_unless_an_enemy_is_within_reach(self):
        alone = self.decide(build=True)
        self.assertEqual(
            (alone.action, alone.target, alone.reason),
            ("BUILD", (50.0, 30.0), "hunter: reproduce"),
        )
        pressed = self.decide(build=True, enemies=(prey(x=52.0),))
        self.assertNotEqual(pressed.action, "BUILD")

    def test_the_hazard_reflex_comes_first(self):
        hazard = local_world.SeenHazard(51.0, 30.0, 3.0, "worm", False)
        decision = self.decide(hazards=(hazard,), enemies=(prey(x=51.5),))
        self.assertEqual(
            (decision.action, decision.reason), ("RETREAT", "visible hazard")
        )

    # ---- which prey: score = distance + 0.05 x health, lower is better ------------
    def test_prefers_a_forager_to_a_hunter_less_than_six_units_nearer(self):
        forager = prey(x=60.0, uid=21)  # 10 + 3.5
        decision = self.decide(
            enemies=(prey(x=56.0, uid=22, trophic="hunter"), forager)  # 6 + 3.5 + 6
        )
        self.assertEqual((decision.target, self.policy.target), ((60.0, 30.0), 21))
        self.policy = hunter_policy.HunterPolicy()
        decision = self.decide(
            enemies=(prey(x=53.0, uid=22, trophic="hunter"), forager)  # 3 + 3.5 + 6
        )
        self.assertEqual((decision.target, self.policy.target), ((53.0, 30.0), 22))

    def test_keeps_the_prey_it_is_committed_to(self):
        first = prey(x=60.0, uid=21)
        self.decide(tick=300, enemies=(first,))
        # a newcomer two units nearer: 11.5 against 13.5 - 3 for commitment
        decision = self.decide(tick=310, enemies=(first, prey(x=58.0, uid=22)))
        self.assertEqual((decision.target, self.policy.target), ((60.0, 30.0), 21))
        # four units nearer is enough: 9.5 against 10.5
        decision = self.decide(tick=320, enemies=(first, prey(x=56.0, uid=22)))
        self.assertEqual((decision.action, self.policy.target), ("RAID", 22))

    def test_equal_prey_are_separated_by_the_lower_uid(self):
        left, right = prey(x=40.0, uid=25), prey(x=60.0, uid=30)
        for enemies in ((left, right), (right, left)):
            self.policy = hunter_policy.HunterPolicy()
            decision = self.decide(enemies=enemies)
            self.assertEqual((decision.target, self.policy.target), ((40.0, 30.0), 25))

    def test_the_risk_estimate_separates_affordable_from_unaffordable_prey(self):
        # Health 40 leaves 20 above the floor. Prey stands until it is weaker than
        # 0.88 x 40 = 35.2, so it costs (health - 35.2) / 4.8 blows of 3.6 / 1.55
        # (forager) or 4.8 / 1.55 (hunter): the limits are 76.5 and 66.2.
        for trophic, affordable, too_costly in (
            ("forager", 76.0, 77.0),
            ("hunter", 66.0, 67.0),
        ):
            with self.subTest(trophic=trophic):
                self.policy = hunter_policy.HunterPolicy()
                target = prey(x=55.0, health=affordable, trophic=trophic)
                self.assertEqual(
                    self.decide(health=40.0, enemies=(target,)).reason, "hunter: pursue"
                )
                self.policy = hunter_policy.HunterPolicy()
                target = prey(x=55.0, health=too_costly, trophic=trophic)
                self.assertEqual(
                    self.decide(health=40.0, enemies=(target,)).reason,
                    "hunter: avoid a losing fight",
                )

    def test_the_constants_are_those_of_the_evaluated_rule(self):
        """The results quoted in the module's docstring were measured with these."""
        rule = hunter_policy
        self.assertEqual(
            (rule.FLEE_RATIO, rule.HEALTH_FLOOR, rule.GIVE_UP, rule.BAN),
            (0.88, 20.0, 70, 100),
        )
        self.assertEqual(
            (rule.LOST_TTL, rule.SIGHTING_TTL, rule.MY_HIT, rule.BODY_METAL),
            (40, 90, 4.8, 6.0),
        )
        self.assertEqual(rule.RAID_SPEED, 0.29 * 1.35)
        self.assertEqual(
            rule.HIT_ON_ME_SHIELDED, {"forager": 3.6 / 1.55, "hunter": 4.8 / 1.55}
        )


def world_with(hunter_factions, seed=77):
    return learned_empire.LearnedImperialWorld(
        seed=seed,
        auto=False,
        learning=False,
        policy=learned_empire.LearnedCombinedPolicy(
            1, 0, "mixed", hunter_factions=hunter_factions
        ),
    )


class OptInTests(unittest.TestCase):
    def test_the_rule_is_off_unless_factions_are_named(self):
        policy = learned_empire.LearnedCombinedPolicy()
        self.assertIsNone(policy.hunter)
        self.assertEqual(policy.hunter_factions, frozenset())
        self.assertIsNone(policy.card_label)
        world = world_with(())
        for _ in range(120):
            world.step()
        reasons = {a.trace.get("reason", "") for a in world.agents}
        self.assertFalse(any(reason.startswith("hunter:") for reason in reasons))

    def test_unknown_factions_are_refused(self):
        with self.assertRaises(ValueError):
            learned_empire.LearnedCombinedPolicy(1, 0, "mixed", hunter_factions=(6,))

    def test_only_the_named_factions_hunters_follow_the_rule(self):
        world = world_with((2,))
        seen = set()
        for _ in range(350):
            world.step()
            for agent in world.agents:
                reason = agent.trace.get("reason", "")
                chosen = agent.trophic == "hunter" and agent.faction == 2
                if reason.startswith("hunter:"):
                    self.assertTrue(chosen, (agent.faction, agent.trophic, reason))
                if chosen and reason:
                    self.assertTrue(
                        reason.startswith("hunter:") or reason == "visible hazard",
                        reason,
                    )
                    seen.add(reason)
        self.assertTrue(any(reason.startswith("hunter:") for reason in seen))
        self.assertEqual(
            epoch_log.epoch_record(world, "manual_epoch")["hunter_factions"], [2]
        )

    def test_the_rule_never_returns_an_illegal_action(self):
        world = world_with(tuple(range(6)), seed=4821)
        for _ in range(500):
            world.step()
            for agent in world.agents:
                self.assertNotEqual(agent.trace.get("reason"), "invalid policy result")

    def test_every_hunter_keeps_private_memory_and_its_label(self):
        world = world_with(tuple(range(6)), seed=4821)
        for _ in range(40):
            world.step()
        hunters = [a for a in world.agents if a.trophic == "hunter"]
        foragers = [a for a in world.agents if a.trophic == "forager"]
        self.assertGreaterEqual(len(hunters), 2)
        rules = [world._local_policies[a.uid].hunter for a in hunters]
        self.assertEqual(len({id(rule) for rule in rules}), len(rules))
        self.assertEqual(len({id(rule.track) for rule in rules}), len(rules))
        self.assertNotIn(id(world.policy.hunter), {id(rule) for rule in rules})
        for agent in hunters:
            self.assertEqual(world._local_policies[agent.uid].card_label, "C1 HUNTER")
        for agent in foragers:
            self.assertIsNone(world._local_policies[agent.uid].card_label)


class CardTests(unittest.TestCase):
    """What the unit card draws, with a pen that only records the text."""

    def test_the_card_names_the_rule_only_for_the_named_factions_hunters(self):
        world = world_with((2,))
        for _ in range(40):
            world.step()
        texts = []
        pen = SimpleNamespace(
            rect=lambda *args, **kwargs: None,
            text=lambda *args, **kwargs: texts.append(str(args[2])),
        )
        view = local_empire.EmpireView(pen)

        def card(agent):
            texts.clear()
            view._decision_card(agent, world, 1280, 800)
            return " | ".join(texts)

        hunters = [a for a in world.agents if a.trophic == "hunter"]
        named = [a for a in hunters if a.faction == 2]
        others = [a for a in hunters if a.faction != 2]
        foragers = [a for a in world.agents if a.trophic == "forager"]
        self.assertTrue(named and others and foragers)
        for agent in named:
            self.assertIn(f"#{agent.uid} / C1 HUNTER", card(agent))
        for agent in others + foragers:
            self.assertNotIn("C1 HUNTER", card(agent))


class WindowCase(unittest.TestCase):
    """One real window, never shown."""

    hunters = ()

    def setUp(self):
        import tkinter as tk

        try:
            self.root = tk.Tk()
        except tk.TclError as error:
            self.skipTest(f"no display: {error}")
        self.root.withdraw()
        self.app = learned_empire.LearnedEmpireApp(
            seed=42, max_agents=60, root=self.root, hunter_factions=self.hunters
        )
        self.cancel_timer()

    def cancel_timer(self):
        if self.app._after is not None:
            self.root.after_cancel(self.app._after)
            self.app._after = None

    def tearDown(self):
        self.cancel_timer()
        self.app.close()

    def export(self):
        with tempfile.TemporaryDirectory() as directory:
            path = str(Path(directory) / "export.json")
            with mock.patch("tkinter.filedialog.asksaveasfilename", return_value=path):
                self.app.export_json()
            return json.loads(Path(path).read_text(encoding="utf-8"))


class PlainWindowTests(WindowCase):
    def test_without_the_flag_neither_header_nor_export_mentions_the_rule(self):
        self.app.draw()
        self.assertNotIn("C1", self.app.metrics_label.cget("text"))
        self.assertNotIn("c1_hunter_factions", self.export())
        self.assertEqual(self.app._notice, "Experiment exported")


class WindowTests(WindowCase):
    """The flags reach the screen, the export and the log."""

    hunters = (0, 1, 2, 3, 4, 5)

    def test_an_export_says_which_hunters_followed_the_rule(self):
        self.assertEqual(self.export()["c1_hunter_factions"], [0, 1, 2, 3, 4, 5])

    def test_a_stopped_log_stays_in_the_header(self):
        app = self.app
        app.draw()
        self.assertNotIn("EPOCH LOG STOPPED", app.metrics_label.cget("text"))
        app.epoch_log_error = "PermissionError: [Errno 13] denied"
        app.draw()
        self.assertEqual(
            app.metrics_label.cget("text").splitlines()[-1],
            "EPOCH LOG STOPPED · PermissionError: [Errno 13] denied",
        )

    def test_header_names_the_rule_and_a_won_epoch_is_logged(self):
        app = self.app
        self.assertEqual(app.world.policy.hunter_factions, frozenset(range(6)))
        app.draw()
        self.assertIn("C1 HUNTERS ALL", app.metrics_label.cget("text"))
        with tempfile.TemporaryDirectory() as directory:
            app.epoch_log = epoch_log.EpochLog(directory)
            for _ in range(30):
                app.world.step()
            app.world.terminal_winner = 2
            app.world._imperial_done = True
            app.frame()
            self.cancel_timer()
            files = list(Path(directory).glob("chitin-epochs-*.jsonl"))
            self.assertEqual(len(files), 1)
            lines = files[0].read_text(encoding="utf-8").splitlines()
        self.assertEqual(len(lines), 1)
        self.assertIn('"outcome": "winner"', lines[0])
        self.assertIn('"hunter_factions": [0, 1, 2, 3, 4, 5]', lines[0])
        self.assertEqual(app.world.episode, 2)
        self.assertIn("WINS", app._notice)
        self.assertNotIn("EPOCH LOG STOPPED", app._notice)


class FlagTests(unittest.TestCase):
    def test_faction_lists_are_parsed(self):
        parse = learned_empire.parse_hunter_factions
        self.assertEqual(parse(""), ())
        self.assertEqual(parse(None), ())
        self.assertEqual(parse("all"), (0, 1, 2, 3, 4, 5))
        self.assertEqual(parse(" 3,0,3 "), (0, 3))
        for wrong in ("6", "x", "0,-1", "0;1"):
            with self.assertRaises(ValueError):
                parse(wrong)

    def test_headless_run_accepts_the_flag(self):
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            code = learned_empire.main(["--steps", "40", "--c1-hunters", "all"])
        self.assertEqual(code, 0)
        self.assertIn("tick 40", output.getvalue())

    def test_a_wrong_faction_list_is_a_usage_error(self):
        with contextlib.redirect_stderr(io.StringIO()):
            with self.assertRaises(SystemExit):
                learned_empire.main(["--steps", "5", "--c1-hunters", "9"])


if __name__ == "__main__":
    unittest.main()
