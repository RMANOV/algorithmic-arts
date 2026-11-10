"""Own-history empirical context filter over unchanged strict-local physics.

The short horizon is learned separately for each action from completed
decision intervals. Predictions average complete-interval totals directly;
no rate extrapolation repeats discrete BUILD costs or alters the own-mean
reference. Candidate outcomes are empirical hypotheses, never outcomes of unchosen actions. This
is a bounded context mixture, not a solved POMDP or a claim of Bayesian optimality.
"""
from __future__ import annotations

from collections import Counter, deque
import copy
from dataclasses import asdict, dataclass, replace
import math

import local_world as local
from lab.post_switch_ooda.experiment import RoutePolicy, entry_distance, retreat

HISTORY_LIMIT = 64
RESERVE = 76.0
BIRTH_CREDIT = 12.0
SHRINKAGE = 2.0


@dataclass(frozen=True)
class IntervalFeedback:
    uid: int
    decision_id: int
    start_tick: int
    end_tick: int
    action: str
    start_observation: local.Observation
    target: tuple[float, float]
    end_energy: float
    end_health: float
    mined: float
    flash_contacts: int
    outcome: str
    arrived: bool
    births: int
    end_position: tuple[float, float]


def utility(energy_delta, health_delta, mined, births):
    """Engineering proxy in energy/metal units; not reproductive fitness."""
    return energy_delta + mined + min(0.0, health_delta) + BIRTH_CREDIT * births


def _features(obs, target, horizon):
    warning = any(h.warning and entry_distance((obs.x, obs.y), target, h) is not None
                  for h in obs.hazards)
    return (math.hypot(obs.x-target[0], obs.y-target[1]) / max(1., horizon),
            warning, bool(obs.enemies), obs.energy, obs.health, obs.trophic)


class ContextPolicy:
    """Each actor receives a deep-copied instance with private completed history."""
    def __init__(self, faction=0, predictor_on=True, selector_on=True, pure=False,
                 enabled_after=0):
        self.faction = faction
        self.predictor_on = predictor_on
        self.selector_on = selector_on
        self.pure = pure
        self.enabled_after = enabled_after
        self.samples = deque(maxlen=HISTORY_LIMIT)
        self.owner_uid = None
        self.last_observed_id = -1
        self.reference = RoutePolicy(faction, False, False, pure=True)

    def observe_interval(self, feedback):
        if self.pure or not isinstance(feedback, IntervalFeedback) or feedback.outcome != 'observed':
            return False
        if self.owner_uid is None:
            self.owner_uid = feedback.uid
        if (feedback.uid != self.owner_uid or feedback.decision_id <= self.last_observed_id
                or feedback.start_observation.uid != feedback.uid
                or feedback.end_tick < feedback.start_tick):
            return False
        self.samples.append(feedback)
        self.last_observed_id = feedback.decision_id
        return True

    def horizon_estimate(self, action=None):
        rows = [s for s in self.samples if action is None or s.action == action]
        return (sum(s.end_tick-s.start_tick+1 for s in rows)/len(rows)
                if rows else None)

    @staticmethod
    def _unknown(count=0):
        return {'status':'unknown', 'count':count, 'supported':False,
                'effective_samples':0.,
                'energy_delta':None, 'health_delta':None, 'mined':None,
                'births':None, 'utility':None, 'arrival_probability':None,
                'uncertainty':None, 'context_weights':[], 'horizon_estimate':None}

    def predict(self, obs, action, target, *, filtered=True, last=False):
        rows = [s for s in self.samples if s.action == action and s.uid == obs.uid]
        if not rows:
            return self._unknown()
        if last:
            rows = rows[-1:]
        horizon = self.horizon_estimate(action)
        current = _features(obs, target, horizon)
        weights = []
        for sample in rows:
            old = _features(sample.start_observation, sample.target,
                            sample.end_tick-sample.start_tick+1)
            weight = 1.0
            if filtered:
                weight /= 1.0 + ((current[0]-old[0])/.25)**2
                weight *= 1.0 if current[1] == old[1] else .1
                weight *= 1.0 if current[2] == old[2] else .1
                weight /= 1.0 + abs(current[3]-old[3])/20. + abs(current[4]-old[4])/20.
                weight *= 1.0 if current[5] == old[5] else .1
            weights.append(weight)
        total = sum(weights)
        normalized = [w/total for w in weights]
        values = []
        for sample in rows:
            values.append({'energy_delta':sample.end_energy-sample.start_observation.energy,
                'health_delta':sample.end_health-sample.start_observation.health,
                'mined':sample.mined, 'births':float(sample.births),
                'arrival_probability':float(sample.arrived)})
        # Score each actual interval before mixing: health-loss clipping is
        # nonlinear, so clipping the mixed health delta would erase real losses.
        for value in values:
            value['utility'] = utility(value['energy_delta'],value['health_delta'],
                                       value['mined'],value['births'])
        result = {'status':'observed_context' if filtered else 'own_mean',
                  'count':len(rows), 'supported':len(rows) >= 2,
                  'context_weights':normalized, 'horizon_estimate':horizon}
        for name in values[0]:
            own_mean = sum(v[name] for v in values)/len(values)
            if filtered:
                result[name] = (sum(w*v[name] for w,v in zip(weights,values))
                                + SHRINKAGE*own_mean)/(total+SHRINKAGE)
            else:
                result[name] = own_mean
        utilities = [v['utility'] for v in values]
        center = sum(w*v for w,v in zip(normalized,utilities))
        variance = sum(w*(v-center)**2 for w,v in zip(normalized,utilities))
        effective = 1./sum(w*w for w in normalized)
        result['effective_samples'] = effective
        result['uncertainty'] = math.sqrt(variance/max(1., effective))
        # Raw sample count cannot turn one relevant context into repeated evidence.
        if filtered and (total < .5 or effective < 2.):
            result['status'] = 'own_mean_fallback'
            result['supported'] = False
            for name in values[0]:
                result[name] = sum(v[name] for v in values)/len(values)
        if last:
            result['status'] = 'own_last'
        return result

    def _control(self, obs, memory, rng):
        visible = obs
        if obs.faction == self.faction and obs.energy < RESERVE:
            visible = replace(obs,legal_actions=tuple(a for a in obs.legal_actions if a!='BUILD'))
        return self.reference.select(visible, memory, rng)

    def select(self, obs, memory, rng):
        if self.owner_uid is None:
            self.owner_uid = obs.uid
        baseline = self._control(obs,memory,rng)
        candidates = [('baseline',baseline)]
        if not self.pure and 'MINE' in obs.legal_actions:
            for index, ore in enumerate(obs.ore):
                target = (ore.x,ore.y)
                if (baseline.action,baseline.target) != ('MINE',target):
                    candidates.append((f'ore:{index}',local.Decision('MINE',target,'context ore candidate')))
        if not self.pure and 'RETREAT' in obs.legal_actions and obs.hazards:
            h = min(obs.hazards,key=lambda h:(math.hypot(obs.x-h.x,obs.y-h.y),h.x,h.y))
            d = retreat(obs,h)
            if (baseline.action,baseline.target) != (d.action,d.target):
                candidates.append(('retreat',d))
        if not self.pure and 'BUILD' in obs.legal_actions and baseline.action != 'BUILD':
            candidates.append(('build',local.Decision('BUILD',(obs.x,obs.y),'context build candidate')))
        filtered, reference, last, zero = {}, {}, {}, {}
        if not self.pure and obs.faction == self.faction:
            for key,candidate in candidates:
                filtered[key] = self.predict(obs,candidate.action,candidate.target)
                reference[key] = self.predict(obs,candidate.action,candidate.target,filtered=False)
                last[key] = self.predict(obs,candidate.action,candidate.target,filtered=False,last=True)
                zero[key] = dict(self._unknown(), status='fixed_zero',energy_delta=0.,health_delta=0.,
                    mined=0.,births=0.,utility=0.,arrival_probability=0.)
        selected_key, selected = candidates[0]
        used = filtered if self.predictor_on else reference
        emergency = baseline.reason in ('visible hazard','visible enemy') or any(
            math.hypot(obs.x-e.x,obs.y-e.y)<3 or obs.health<e.health*.88 for e in obs.enemies)
        base = used.get('baseline',{})
        if (not self.pure and self.selector_on and obs.faction == self.faction
                and obs.tick > self.enabled_after and not emergency
                and base.get('supported')):
            upper = base['utility'] + 2*base['uncertainty']
            for key,candidate in candidates[1:]:
                estimate = used[key]
                if estimate['supported'] and estimate['utility']-2*estimate['uncertainty'] > upper:
                    selected_key,selected = key,candidate
                    upper = estimate['utility'] + 2*estimate['uncertainty']
        metadata = {'baseline_action':baseline.action,'baseline_target':list(baseline.target),
            'filtered_predictions':filtered,'reference_predictions':reference,
            'last_predictions':last,'zero_predictions':zero,'chosen_candidate':selected_key,
            'changed':(selected.action,selected.target)!=(baseline.action,baseline.target),
            'model_status':'observed' if base.get('supported') else 'unknown',
            'history_count':len(self.samples),
            'horizon_estimate':None if self.pure else self.horizon_estimate(),
            'context_weights':used.get(selected_key,{}).get('context_weights',[]),
            'candidate_actions':{key:d.action for key,d in candidates},
            'candidate_targets':{key:list(d.target) for key,d in candidates},
            'pure_reflex':self.pure,'experimental_enabled':obs.tick>self.enabled_after,
            'utility_definition':'energy_delta + mined + min(0,health_delta) + 12*births'}
        return local.Decision(selected.action,selected.target,selected.reason,metadata)


class ContextWorld(local.LocalWorld):
    """Observation/feedback adapter; movement, ecology and physical gates are inherited."""
    def __init__(self,*args,policy=None,**kwargs):
        self.records = []
        self.pending = {}
        self._last_snapshot = {}
        self._counters = {}
        self.matured_offspring = Counter()
        self.maturity_events = []
        self.birth_events = []
        self.deaths = Counter()
        self._maturity_seen = set()
        super().__init__(*args,policy=policy if policy is not None else ContextPolicy(),**kwargs)

    def _counter(self,actor):
        return self._counters.setdefault(actor.uid,{'mined':0.,'flash_contacts':0,'births':0})

    def _snapshot(self,actor):
        return dict(tick=self.tick,energy=actor.energy,health=actor.health,
                    position=(actor.x,actor.y),**self._counter(actor))

    def _settle(self,uid,snapshot,outcome):
        row = self.pending.pop(uid,None)
        if row is None:
            return
        if snapshot is None or snapshot['tick'] < row['start_tick']:
            outcome = 'missing_censored'
            snapshot = dict(tick=self.tick,energy=row['start_energy'],
                health=row['start_health'],position=(row['start_observation'].x,
                row['start_observation'].y),**row['start_counters'])
        start = row['start_counters']
        end = snapshot
        arrived = row['arrived'] or math.hypot(end['position'][0]-row['target'][0],
                                               end['position'][1]-row['target'][1]) <= 1.35
        feedback = IntervalFeedback(uid,row['decision_id'],row['start_tick'],end['tick'],
            row['action'],row['start_observation'],row['target'],end['energy'],end['health'],
            end['mined']-start['mined'],end['flash_contacts']-start['flash_contacts'],
            outcome,arrived,end['births']-start['births'],end['position'])
        policy = self._local_policies.get(uid)
        if policy is not None and outcome == 'observed':
            policy.observe_interval(feedback)
        record = asdict(feedback)
        record.update(faction=row['faction'],start_energy=row['start_energy'],
            start_health=row['start_health'],metadata=copy.deepcopy(row['metadata']))
        record['energy_delta'] = end['energy']-row['start_energy']
        record['health_delta'] = end['health']-row['start_health']
        record['utility'] = utility(record['energy_delta'],record['health_delta'],
                                    record['mined'],record['births'])
        self.records.append(record)

    def _choose(self,actor,observation):
        if actor.uid in self.pending:
            self._settle(actor.uid,self._last_snapshot.get(actor.uid),'observed')
        super()._choose(actor,observation)
        if actor.faction != self.policy.faction:
            return
        self.pending[actor.uid] = {'uid':actor.uid,'faction':actor.faction,
            'decision_id':actor.decision_id,'start_tick':self.tick,'action':actor.action,
            'target':actor.target,'start_observation':observation,
            'start_energy':actor.energy,'start_health':actor.health,
            'start_counters':dict(self._counter(actor)),'arrived':False,
            'metadata':copy.deepcopy(actor.forecast.get('local') or {})}

    def _mine(self,actor):
        before = actor.metal
        super()._mine(actor)
        self._counter(actor)['mined'] += max(0.,actor.metal-before)

    def _hazard_contact(self,actor):
        before = self.stats['flash_damage_ticks']
        super()._hazard_contact(actor)
        self._counter(actor)['flash_contacts'] += self.stats['flash_damage_ticks']-before

    def _build(self,actor):
        before = actor.births
        super()._build(actor)
        if actor.births > before:
            self._counter(actor)['births'] += actor.births-before
            born = [a for a in self.agents if a.parent == actor.uid and a.age == 0]
            self.birth_events.append({'tick':self.tick,'parent_uid':actor.uid,
                'faction':actor.faction,'children':[a.uid for a in born],
                'parent_is_descendant':actor.parent is not None})

    def _die(self,actor):
        alive = actor.uid in self._alive
        if alive:
            self.deaths[actor.faction] += 1
            if actor.uid in self.pending:
                self._settle(actor.uid,self._snapshot(actor),'death')
            elif actor.faction == self.policy.faction:
                self.records.append({'uid':actor.uid,'faction':actor.faction,
                    'decision_id':None,'start_tick':self.tick,'end_tick':self.tick,
                    'action':None,'target':None,'outcome':'death_before_first_choice',
                    'metadata':{},'energy_delta':None,'health_delta':None,
                    'mined':0.,'flash_contacts':0,'births':0,'arrived':False,'utility':None})
        super()._die(actor)
        if alive:
            self._last_snapshot.pop(actor.uid,None)
            self._counters.pop(actor.uid,None)

    def step(self):
        super().step()
        for actor in self.agents:
            if actor.uid not in self._alive:
                continue
            self._last_snapshot[actor.uid] = self._snapshot(actor)
            row = self.pending.get(actor.uid)
            if row is not None:
                row['arrived'] |= math.hypot(actor.x-row['target'][0],actor.y-row['target'][1])<=1.35
            if actor.parent is not None and actor.age >= 110 and actor.uid not in self._maturity_seen:
                self._maturity_seen.add(actor.uid)
                self.matured_offspring[actor.faction] += 1
                self.maturity_events.append({'uid':actor.uid,'parent_uid':actor.parent,
                    'faction':actor.faction,'tick':self.tick})

    def cutoff(self,reason='cutoff_censored'):
        for uid in list(self.pending):
            self._settle(uid,self._last_snapshot.get(uid),reason)

    def advance_episode(self):
        if hasattr(self,'pending'):
            self.cutoff('epoch_censored')
        super().advance_episode()
        self.pending.clear()
        self._last_snapshot.clear()
        self._counters.clear()


def main(argv=None):
    import argparse
    import json
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--seed',type=int,default=42)
    parser.add_argument('--steps',type=int,default=1000)
    args = parser.parse_args(argv)
    world = ContextWorld(seed=args.seed,auto=False,learning=False,episode_ticks=max(120,args.steps))
    while world.tick < args.steps and not world._imperial_done:
        world.step()
    world.cutoff()
    print(json.dumps({'tick':world.tick,'records':len(world.records),
        'matured_offspring':dict(world.matured_offspring),'experimental':True}))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
