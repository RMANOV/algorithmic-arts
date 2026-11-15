from __future__ import annotations

import argparse
import math
import time
from dataclasses import dataclass, field
from pathlib import Path

from battle_evolution import *  # The experimental adapter runs the unchanged CHITIN model.

CORE_METAL = 4.0
BASE_REACH = 2.0
BASE_MIN_SPACING = 10.0
BASE_LINK_DISTANCE = 26.0
BASE_METAL_CAPACITY = 24.0
BASE_FOOD_CAPACITY = 12.0
FOOD_RATE = 0.2
FOOD_FREE_FLOOR = FOOD_CAPACITY * .25
TOTAL_FOOD_RESERVE_CAP = FOOD_CAPACITY * .05
MISSION_TIMEOUT = 1000
STALL_TICKS = 250


@dataclass
class Base:
    id: int
    owner: int
    x: float
    y: float
    core_metal: float = CORE_METAL
    metal_stock: float = 0.0
    food_stock: float = 0.0
    claims: dict = field(default_factory=dict)
    food_in_tick: int = -1
    food_out_tick: int = -1

    @property
    def available(self):
        return max(0.0, self.metal_stock - sum(self.claims.values()))


@dataclass
class ImperialFactionState:
    faction: int
    phase: str = 'ASSESS'
    goal: str = 'establish first base'
    target_node: object = None
    target_xy: tuple | None = None
    assigned_uid: int | None = None
    source_base_id: int | None = None
    claim_id: str | None = None
    created_tick: int = 0
    deadline: int = 0
    last_progress_tick: int = 0
    closest_distance: float = float('inf')
    reason: str = 'awaiting assessment'
    transitions: int = 0
    retries: int = 0
    retry_after: int = 0
    needs_successor: bool = False
    inherited_goal: str | None = None
    inherited_target: object = None
    inherited_phase: str | None = None
    inherited_worker_uid: int | None = None
    reported_first_action: bool = False


class ImperialWorld(BattleWorld):
    """Opt-in physical resource and faction-mission extension, never mutates the baseline class."""
    def __init__(self, *args, strategy='imperial', food_reserve=True, protect_last_reproducer=False, instinct_faction=None, **kwargs):
        if strategy not in ('imperial','optionality'):
            raise ValueError('unknown imperial strategy')
        self.strategy=strategy
        self.food_reserve_enabled=bool(food_reserve)
        self.protect_last_reproducer=bool(protect_last_reproducer)
        if instinct_faction is not None and instinct_faction not in range(6):
            raise ValueError('instinct faction must be between 0 and 5')
        self.instinct_faction=instinct_faction
        self.option_traces=deque(maxlen=120)
        self.mission_events=deque(maxlen=512)
        self._option_pending={}
        self._option_proposals={}
        self._agent_reports={}
        self.bases=[]
        self.imperial_states=[ImperialFactionState(i) for i in range(6)]
        self._in_native_step=False
        self._imperial_done=False
        self._next_base_id=1
        self._food_distribution_tick=-1
        self._node_reports={i:{} for i in range(6)}
        self.food_audit={}
        self.world_run_number=1
        self.recent_extinctions=[]
        self._world_started_at=time.perf_counter()
        super().__init__(*args, **kwargs)

    def metal_total(self):
        return super().metal_total()+sum(b.core_metal+b.metal_stock for b in self.bases)

    def _living(self, agent):
        return self._alive.get(agent.uid) is agent and agent.health>0

    def _active_base(self, base):
        return any(existing is base for existing in self.bases)

    def _near_base(self, agent, base):
        return self._living(agent) and agent.faction==base.owner and math.hypot(agent.x-base.x,agent.y-base.y)<=BASE_REACH

    def _safe(self, agent):
        threat=self._hazard_threat(agent)
        return agent.health>=35 and (not threat or threat[1]<=.65)

    def _valid_target(self, owner, node):
        if not any(n is node for n in self.nodes) or node.amount<=.05:
            return False
        if any(math.hypot(node.x-b.x,node.y-b.y)<BASE_MIN_SPACING for b in self.bases):
            return False
        friendly=[b for b in self.bases if b.owner==owner]
        return not friendly or min(math.hypot(node.x-b.x,node.y-b.y) for b in friendly)<=BASE_LINK_DISTANCE

    def found_base(self, agent, node):
        if (not self._living(agent) or not self._safe(agent) or agent.metal<CORE_METAL
                or not self._valid_target(agent.faction,node)
                or math.hypot(agent.x-node.x,agent.y-node.y)>BASE_REACH):
            return None
        before_metal=agent.metal
        agent.metal-=CORE_METAL
        base=Base(self._next_base_id,agent.faction,node.x,node.y)
        self._next_base_id+=1
        self.bases.append(base)
        self.stats['imperial_bases_founded']+=1
        self.mission_events.append({'tick':self.tick,'kind':'base_founded','faction':agent.faction,
            'uid':agent.uid,'base':base.id,'position':[agent.x,agent.y],
            'metal_before':before_metal,'metal_after':agent.metal,'core_metal':CORE_METAL})
        return base

    def deposit_metal(self,agent,base,amount):
        if not self._active_base(base) or not self._near_base(agent,base) or not math.isfinite(amount) or amount<=0:
            return 0.0
        moved=min(float(amount),agent.metal,BASE_METAL_CAPACITY-base.metal_stock)
        moved=max(0.0,moved)
        agent.metal-=moved; base.metal_stock+=moved
        self.stats['imperial_metal_deposited']+=moved
        if moved:
            self.mission_events.append({'tick':self.tick,'kind':'metal_deposit','faction':agent.faction,
                'uid':agent.uid,'base':base.id,'position':[agent.x,agent.y],'amount':moved})
        return moved

    def claim_metal(self,base,mission_id,amount):
        if (base not in self.bases or not mission_id or mission_id in base.claims
                or not math.isfinite(amount) or amount<=0 or amount>base.available+1e-9):
            return False
        base.claims[mission_id]=float(amount)
        return True

    def release_claim(self,base,mission_id):
        if not self._active_base(base):
            return 0.0
        return base.claims.pop(mission_id,0.0)

    def withdraw_metal(self,agent,base,amount,mission_id=None):
        if (base not in self.bases or not self._near_base(agent,base)
                or not math.isfinite(amount) or amount<=0):
            return 0.0
        available=base.claims.get(mission_id,0.0) if mission_id else base.available
        moved=max(0.0,min(float(amount),available,15.0-agent.metal))
        if mission_id and moved:
            base.claims[mission_id]-=moved
            if base.claims[mission_id]<1e-9:
                del base.claims[mission_id]
        base.metal_stock-=moved; agent.metal+=moved
        self.stats['imperial_metal_withdrawn']+=moved
        if moved:
            self.mission_events.append({'tick':self.tick,'kind':'metal_withdraw','faction':agent.faction,
                'uid':agent.uid,'base':base.id,'position':[agent.x,agent.y],'amount':moved,'claim':mission_id})
        return moved

    def _ecology_step(self):
        drought=self.mode in ('Scarcity','Siege')
        rate=.022 if drought else .080
        inoculum=.04 if drought else .08
        stock=sum(base.food_stock for base in self.bases)
        growth=min(max(0.0,FOOD_CAPACITY-self.nutrient-stock),
                   rate*self.nutrient*(1-self.nutrient/FOOD_CAPACITY)+inoculum)
        self.nutrient+=growth; self.stats['nutrient_growth']+=growth
        return growth

    def _deposit_foods(self):
        if self._food_distribution_tick==self.tick:
            return
        self._food_distribution_tick=self.tick
        if not self.food_reserve_enabled:
            return
        for base in sorted(self.bases,key=lambda b:((b.owner-self.tick)%6,b.id)):
            nearby=[a for a in self.agents if self._near_base(a,base)]
            if not nearby or any(a.energy<20 for a in nearby):
                continue
            if not any(a.energy>35 for a in nearby):
                continue
            available_free=max(0.0,self.nutrient-FOOD_FREE_FLOOR)
            reserve_capacity=max(0.0,TOTAL_FOOD_RESERVE_CAP-sum(b.food_stock for b in self.bases))
            amount=max(0.0,min(FOOD_RATE,available_free,reserve_capacity,BASE_FOOD_CAPACITY-base.food_stock))
            before=base.food_stock
            self.nutrient-=amount; base.food_stock+=amount
            base.food_in_tick=self.tick
            self.stats['imperial_food_reserved']+=amount
            if amount>0 and (before==0 or self.tick%20==0):
                self.mission_events.append({'tick':self.tick,'kind':'food_reserve_sample','faction':base.owner,
                    'base':base.id,'free_after':self.nutrient,'amount':amount,'stock_after':base.food_stock})

    def _metabolize(self,agent):
        self._deposit_foods()
        for base in self.bases:
            if base.owner!=agent.faction or base.food_out_tick==self.tick or not self._near_base(agent,base):
                continue
            hungry=sorted((a for a in self.agents if a.energy<20 and self._near_base(a,base)),
                          key=lambda a:(a.energy,a.uid))
            if hungry and hungry[0] is agent:
                amount=min(FOOD_RATE,base.food_stock,100-agent.energy)
                if amount>0:
                    base.food_stock-=amount; agent.energy+=amount; base.food_out_tick=self.tick
                    self.stats['nutrient_consumed']+=amount
                    self.stats['imperial_food_rationed']+=amount
                    self.mission_events.append({'tick':self.tick,'kind':'food_ration','faction':agent.faction,
                        'uid':agent.uid,'base':base.id,'position':[agent.x,agent.y],'amount':amount})
        return super()._metabolize(agent)

    def _abandon_extinct(self):
        living={a.faction for a in self.agents if self._living(a)}
        for base in list(self.bases):
            if base.owner in living:
                continue
            node=min(self.nodes,key=lambda n:math.hypot(n.x-base.x,n.y-base.y))
            node.amount+=base.core_metal+base.metal_stock
            node.capacity=max(node.capacity,node.amount)
            self.nutrient+=base.food_stock
            self.bases.remove(base)
            state=self.imperial_states[base.owner]
            state.phase='ABANDONED'; state.reason='faction extinct'; state.assigned_uid=None
            self.stats['imperial_bases_abandoned']+=1

    def _die(self,agent):
        if self._alive.get(agent.uid) is not agent:
            return super()._die(agent)
        self._option_proposals.pop(agent.uid,None)
        pending=self._option_pending.pop(agent.uid,None)
        if pending:
            pending['outcome']='death'; pending['outcome_tick']=self.tick
            self.option_traces.append(pending)
        self._agent_reports.pop(agent.uid,None)
        state=self.imperial_states[agent.faction]
        if state.assigned_uid==agent.uid:
            base=next((b for b in self.bases if b.id==state.source_base_id),None)
            if base and state.claim_id:
                self.release_claim(base,state.claim_id)
            state.inherited_goal=state.goal; state.inherited_target=state.target_node
            state.inherited_phase=state.phase; state.inherited_worker_uid=agent.uid
            self.mission_events.append({'tick':self.tick,'kind':'mission_worker_died','faction':agent.faction,
                'uid':agent.uid,'phase':state.phase,'goal':state.goal,
                'target_report':list(state.target_xy) if state.target_xy else None})
            state.assigned_uid=None; state.claim_id=None; state.needs_successor=True
            self.stats['imperial_assigned_worker_deaths']+=1
            state.phase='REPLAN'; state.reason='worker died; faction goal retained'
            state.transitions+=1
        super()._die(agent)
        self._abandon_extinct()

    def advance_episode(self):
        if self._in_native_step:
            return
        terminal=None
        if getattr(self,'episode',0):
            # Capture physical old-world state before clearing imperial assets.
            # The native reset appends snapshot exactly once; its snapshot call
            # receives this preserved record while the fresh world is provisioned.
            terminal=self.snapshot()
            terminal['stats']['birth_transitions_censored']=(
                terminal['stats'].get('birth_transitions_censored',0)+len(self.birth_transitions))
            self.bases.clear()
            self.imperial_states=[ImperialFactionState(i) for i in range(6)]
            self._imperial_done=False
            self._food_distribution_tick=-1
            self._node_reports={i:{} for i in range(6)}
            self._agent_reports={}
            self._option_pending={}
            self._option_proposals={}
            self.option_traces.clear()
            self.mission_events.clear()
        self._manual_terminal_snapshot=terminal
        try:
            super().advance_episode()
            self._assign_instinct_method()
        finally:
            self._manual_terminal_snapshot=None

    def step(self):
        if self._imperial_done:
            return
        food_start=self.nutrient+sum(b.food_stock for b in self.bases)
        growth_before=self.stats['nutrient_growth']; consumed_before=self.stats['nutrient_consumed']
        self._in_native_step=True
        try:
            super().step()
        finally:
            self._in_native_step=False
        self._abandon_extinct()
        self._instinct_operations()
        self._advance_missions()
        growth=self.stats['nutrient_growth']-growth_before
        consumed=self.stats['nutrient_consumed']-consumed_before
        food_end=self.nutrient+sum(b.food_stock for b in self.bases)
        residual=food_start+growth-food_end-consumed
        if not math.isclose(residual,0.0,rel_tol=1e-9,abs_tol=1e-7):
            raise AssertionError('imperial food flow drift')
        if food_end>FOOD_CAPACITY+1e-7 or abs(self.metal_total()-self.metal_initial)>1e-7:
            raise AssertionError('imperial resource invariant')
        if any(sum(b.claims.values())>b.metal_stock+1e-8 for b in self.bases):
            raise AssertionError('imperial overclaimed stock')
        self.food_audit={'start':food_start,'growth':growth,'consumption':consumed,'end':food_end,'residual':residual}
        if not self.agents:
            self._imperial_done=True

    def _assign_instinct_method(self):
        if self.instinct_faction is None:
            return
        focal=self.factions[self.instinct_faction]
        reflex=next((f for f in self.factions if f.method=='Reflex'),None)
        if reflex is not None and focal is not reflex:
            focal.method,reflex.method=reflex.method,focal.method
            focal.policy,reflex.policy=reflex.policy,focal.policy

    def _utility(self,agent,sensed):
        if agent.faction!=self.instinct_faction or self.command is None:
            return super()._utility(agent,sensed)
        # Reflex does not use command bias; this is a synchronous computation.
        command=self.command
        self.command=None
        try:
            return super()._utility(agent,sensed)
        finally:
            self.command=command

    def _target(self,agent,sensed,action):
        if agent.faction==self.instinct_faction:
            return self._local_target(agent,sensed,action)
        return super()._target(agent,sensed,action)

    def _instinct_operations(self):
        """Local threshold reactions only; no mission, route memory or forecast."""
        faction=self.instinct_faction
        if faction is None:
            return
        for agent in list(self.agents):
            if agent.faction!=faction or not self._living(agent) or not self._safe(agent):
                continue
            if any(other.faction!=faction for other in self._near(agent,12)):
                continue
            nearby=[b for b in self.bases if self._near_base(agent,b)]
            for base in nearby:
                if agent.metal>=10:
                    self.deposit_metal(agent,base,min(2.0,agent.metal-6.0))
                elif (agent.metal<6 and agent.age>=110 and agent.merit>=BIRTH_MERIT
                      and agent.energy>=66 and agent.health>=42):
                    self.withdraw_metal(agent,base,6.0-agent.metal)
            if agent.metal<CORE_METAL:
                continue
            # This is direct physical contact, not a full-map observation.
            local=[n for n in self.nodes if n.amount>.05
                   and math.hypot(n.x-agent.x,n.y-agent.y)<=BASE_REACH]
            if local:
                self.found_base(agent,min(local,key=lambda n:(math.hypot(n.x-agent.x,n.y-agent.y),n.x,n.y)))

    def _change(self,state,phase,reason):
        if state.phase!=phase or state.reason!=reason:
            state.phase=phase; state.reason=reason; state.transitions+=1

    def _release_state_claim(self,state):
        base=next((b for b in self.bases if b.id==state.source_base_id),None)
        if base and state.claim_id:
            self.release_claim(base,state.claim_id)
        state.claim_id=None

    def _mission_reset(self,state,reason):
        self._release_state_claim(state)
        if state.assigned_uid is not None:
            self._option_proposals.pop(state.assigned_uid,None)
            pending=self._option_pending.pop(state.assigned_uid,None)
            if pending:
                pending['outcome']='mission_censored'; pending['outcome_tick']=self.tick
                self.option_traces.append(pending)
        state.assigned_uid=None; state.target_node=None; state.target_xy=None; state.closest_distance=float('inf')
        state.retries+=1
        state.retry_after=self.tick+300
        self._change(state,'REPLAN' if state.retries<4 else 'PAUSED_EMERGENCY',reason)

    def _begin(self,state,phase,worker,target,reason):
        if state.needs_successor:
            compatible=(phase==state.inherited_phase or
                        (phase in ('ASSIGN','FOUND_NEXT') and state.inherited_phase in ('ASSIGN','FOUND_NEXT')))
            inherited=state.goal==state.inherited_goal and target is state.inherited_target and compatible
            key='imperial_inherited_reassignments' if inherited else 'imperial_replans_after_worker_death'
            self.stats[key]+=1
            self.mission_events.append({'tick':self.tick,'faction':state.faction,'kind':key,
                'old_uid':state.inherited_worker_uid,'new_uid':worker.uid,
                'old_goal':state.inherited_goal,'new_goal':state.goal,
                'old_phase':state.inherited_phase,'new_phase':phase,
                'same_target':target is state.inherited_target})
            state.needs_successor=False
            state.inherited_goal=None; state.inherited_target=None; state.inherited_phase=None
            state.inherited_worker_uid=None
        state.assigned_uid=worker.uid; state.target_node=target
        report=self._node_reports[state.faction].get(id(target))
        state.target_xy=(report[1],report[2]) if report else None
        state.created_tick=self.tick; state.deadline=self.tick+MISSION_TIMEOUT
        state.reported_first_action=False
        state.last_progress_tick=self.tick; state.closest_distance=float('inf')
        self.mission_events.append({'tick':self.tick,'kind':'mission_assignment','faction':state.faction,
            'uid':worker.uid,'phase':phase,'goal':state.goal,'position':[worker.x,worker.y],
            'target_report':list(state.target_xy) if state.target_xy else None})
        self._change(state,phase,reason)

    def _report_observation(self,agent,sensed):
        self._agent_reports[agent.uid]={'tick':self.tick,'eligible':self.eligible_indices(agent,sensed),
            'pressure':sensed.get('pressure',0),'hazard':bool(sensed.get('hazard') and sensed['hazard'][1]>.65),
            'near_enemy':bool(sensed.get('enemy') is not None and dist(agent,sensed['enemy'])<12)}
        previous=self._option_pending.get(agent.uid)
        if previous:
            current=[ACTIONS[i] for i in self._agent_reports[agent.uid]['eligible']]
            distance=math.hypot(agent.x-previous['target'][0],agent.y-previous['target'][1])
            if 'observed_next_eligible' not in previous:
                previous['observed_next_eligible']=current
                previous['observed_next_position']=[agent.x,agent.y]
                previous['next_distance_to_target']=distance
            if distance<=BASE_REACH:
                previous['outcome']='arrived_planned_coordinate'; previous['outcome_tick']=self.tick
                previous['arrival_position']=[agent.x,agent.y]
                previous['arrival_eligible']=current
                # Only report physical conditions observed now; alternative ore
                # destinations from earlier reports remain hypotheses.
                actual=[]
                if 'RETREAT' in current and not sensed.get('enemy') and not sensed.get('hazard'):
                    actual.append('legal_wait')
                food=sensed.get('food')
                if ('MINE' in current and food is not None and food.amount>.05 and agent.metal<15
                        and math.hypot(agent.x-food.x,agent.y-food.y)<1.35):
                    actual.append('mine_present_ore')
                for base in self.bases:
                    if not self._near_base(agent,base): continue
                    if agent.metal>0 and base.metal_stock<BASE_METAL_CAPACITY:
                        actual.append('deposit_carried_metal')
                    if agent.metal<15 and base.available>0:
                        actual.append('withdraw_available_metal')
                previous['arrival_physical_options']=sorted(set(actual))
                previous['arrival_evidence']={'energy':agent.energy,'carried_metal':agent.metal,
                    'observed_ore':({'x':food.x,'y':food.y,'amount':food.amount} if food else None),
                    'near_friendly_bases':[{'id':b.id,'metal_stock':b.metal_stock,'available':b.available}
                                           for b in self.bases if self._near_base(agent,b)]}
                self.option_traces.append(previous); del self._option_pending[agent.uid]
            elif self.tick-previous['executed_start_tick']>=STALL_TICKS:
                previous['outcome']='timeout_censored'; previous['outcome_tick']=self.tick
                self.option_traces.append(previous); del self._option_pending[agent.uid]
        node=sensed.get('food')
        if node is not None:
            self._node_reports[agent.faction][id(node)]=(node,node.x,node.y,node.amount,self.tick)

    def _candidate_nodes(self,owner,worker,require_site=True):
        # Faction reports contain only actual _sense selections, and expire after 80 ticks.
        reports=self._node_reports[owner]
        for key,entry in list(reports.items()):
            if self.tick-entry[4]>80:
                del reports[key]
        candidates=[]
        for node,x,y,amount,reported in reports.values():
            if amount<=.05:
                continue
            if require_site:
                if any(b.owner==owner and math.hypot(x-b.x,y-b.y)<BASE_MIN_SPACING for b in self.bases):
                    continue
                friendly=[b for b in self.bases if b.owner==owner]
                if friendly and min(math.hypot(x-b.x,y-b.y) for b in friendly)>BASE_LINK_DISTANCE:
                    continue
            candidates.append((math.hypot(x-worker.x,y-worker.y),x,y,node))
        candidates.sort(key=lambda item:item[:3])
        if self.strategy=='optionality':
            candidates=self._optionality_order(worker,candidates)
        return [item[3] for item in candidates]

    def _optionality_order(self,worker,candidates):
        report=self._agent_reports.get(worker.uid)
        if (not report or self.tick-report['tick']>80 or report['pressure']>0
                or report['hazard'] or report['near_enemy']):
            return []
        feasible=[]
        for distance,x,y,node in candidates:
            # A conservative geometric estimate, not evidence of the actual future path.
            route=distance
            state=self.imperial_states[worker.faction]
            source=next((b for b in self.bases if b.id==state.source_base_id),None)
            if source and source.available>=CORE_METAL:
                route=math.hypot(worker.x-source.x,worker.y-source.y)+math.hypot(source.x-x,source.y-y)
            remaining=worker.energy-route*(.055+.16/(.23*.7))
            if remaining<35:
                continue
            options={'legal_wait'} if 3 in report['eligible'] else set()
            if 0 in report['eligible'] and worker.metal<15:
                options.add('mine_reported_ore')
                cost_per_unit=.055+.16/(.23*.7)
                for other,ox,oy,amount,seen in self._node_reports[worker.faction].values():
                    if other is node or amount<=.05 or self.tick-seen>80:
                        continue
                    extra=math.hypot(ox-x,oy-y)
                    if BASE_REACH<extra<=6 and remaining-extra*cost_per_unit>=35:
                        options.add('distinct_observed_ore_destination')
                        break
            for base in self.bases:
                if base.owner!=worker.faction or math.hypot(base.x-x,base.y-y)>BASE_REACH:
                    continue
                if worker.metal>0 and base.metal_stock<BASE_METAL_CAPACITY:
                    options.add('deposit_carried_metal')
                if worker.metal<15 and base.available>0:
                    options.add('withdraw_available_metal')
            feasible.append((distance,x,y,node,frozenset(options),remaining))
        if not feasible:
            return []
        # Preserve a strict superset of concrete non-combat options; ties retain
        # the ordinary nearest-site rule. Ore destinations represent distinct known
        # resource opportunities, not extra indexed actions. No reward bonus is added.
        maximal=[item for item in feasible if not any(item[4] < other[4] for other in feasible)]
        best=min(maximal,key=lambda item:item[:3])
        self._option_proposals[worker.uid]={'uid':worker.uid,'faction':worker.faction,'selected_at':self.tick,'target':[best[1],best[2]],
            'estimated_options':sorted(best[4]),'estimated_energy_after_path':best[5],
            'estimate':'straight-line route, including stock waypoint; ignores obstacles and future state'}
        return [best[:4]]+[item[:4] for item in candidates if item[3] is not best[3]]

    def _advance_missions(self):
        for faction,state in enumerate(self.imperial_states):
            if faction==self.instinct_faction:
                state.assigned_uid=None; state.goal='local instinct reactions'
                if any(a.faction==faction and self._living(a) for a in self.agents):
                    self._change(state,'REFLEX','no faction mission or command targeting')
                else:
                    self._change(state,'ABANDONED','no living instinct faction members')
                continue
            living=[a for a in self.agents if a.faction==faction and self._living(a)]
            if not living:
                self._release_state_claim(state); state.assigned_uid=None
                self._change(state,'ABANDONED','no living faction members')
                continue
            friendly=[b for b in self.bases if b.owner==faction]
            hungry=any(a.energy<20 and any(self._near_base(a,b) and b.food_stock>0 for b in friendly) for a in living)
            if hungry:
                self._release_state_claim(state); state.assigned_uid=None
                self._change(state,'PAUSED_EMERGENCY','nearby member needs stored food')
                continue
            if state.phase=='PAUSED_EMERGENCY' and state.retries>=4:
                if self.tick<state.retry_after:
                    continue
                state.retries=0
                self._change(state,'REPLAN','retry cooldown elapsed')
            if len(friendly)>=2:
                self._release_state_claim(state); state.assigned_uid=None
                state.goal='maintain established bases'
                self._change(state,'MAINTAIN','two connected physical bases established')
                continue
            worker=next((a for a in living if a.uid==state.assigned_uid),None)
            if worker and (self.tick>=state.deadline or self.tick-state.last_progress_tick>=STALL_TICKS):
                self._mission_reset(state,'deadline or measurable progress timeout')
                continue
            if worker and not self._safe(worker):
                self._release_state_claim(state); state.assigned_uid=None
                self._change(state,'PAUSED_EMERGENCY','worker unsafe; goal retained')
                continue
            if state.phase=='FOUND_NEXT' and worker:
                node=state.target_node
                report=self._node_reports[faction].get(id(node)) if node else None
                if not report or self.tick-report[4]>80:
                    self._mission_reset(state,'expansion report expired')
                    continue
                state.target_xy=(report[1],report[2])
                d=math.hypot(worker.x-state.target_xy[0],worker.y-state.target_xy[1])
                if d<state.closest_distance-.5:
                    state.closest_distance=d; state.last_progress_tick=self.tick
                if d<=BASE_REACH and worker.metal>=CORE_METAL:
                    base=self.found_base(worker,node)
                    if base:
                        state.assigned_uid=None; state.target_node=None; state.retries=0
                        state.goal='maintain established bases'
                        self._change(state,'MAINTAIN','second physical base established')
                continue
            if state.phase=='ASSIGN' and worker:
                base=next((b for b in friendly if b.id==state.source_base_id),None)
                if base is None or state.claim_id not in base.claims:
                    self._mission_reset(state,'reserved stock unavailable'); continue
                d=math.hypot(worker.x-base.x,worker.y-base.y)
                if d<state.closest_distance-.5:
                    state.closest_distance=d; state.last_progress_tick=self.tick
                if d<=BASE_REACH:
                    moved=self.withdraw_metal(worker,base,CORE_METAL,state.claim_id)
                    if worker.metal>=CORE_METAL:
                        self._release_state_claim(state)
                        state.last_progress_tick=self.tick
                        state.closest_distance=float('inf')
                        self._change(state,'FOUND_NEXT',f'worker carries real metal; {moved:.2f} withdrawn from stock')
                continue
            if state.phase=='FOUND_FIRST' and worker:
                node=state.target_node
                report=self._node_reports[faction].get(id(node)) if node else None
                if not report or self.tick-report[4]>80:
                    self._mission_reset(state,'first site report expired'); continue
                state.target_xy=(report[1],report[2])
                d=math.hypot(worker.x-state.target_xy[0],worker.y-state.target_xy[1])
                if d<state.closest_distance-.5:
                    state.closest_distance=d; state.last_progress_tick=self.tick
                if d<=BASE_REACH and worker.metal>=CORE_METAL:
                    if self.found_base(worker,node):
                        state.assigned_uid=None; state.target_node=None; state.retries=0
                        state.goal='reserve metal for a connected expansion'
                        self._change(state,'SAVE','first physical base established')
                continue
            if state.phase in ('SECURE','DEPOSIT') and worker and friendly:
                base=friendly[0]
                if worker.metal>=CORE_METAL or state.phase=='DEPOSIT':
                    self._change(state,'DEPOSIT','return real carried metal to base')
                    d=math.hypot(worker.x-base.x,worker.y-base.y)
                    if d<state.closest_distance-.5:
                        state.closest_distance=d; state.last_progress_tick=self.tick
                    if d<=BASE_REACH:
                        moved=self.deposit_metal(worker,base,worker.metal)
                        if moved:
                            state.last_progress_tick=self.tick; state.assigned_uid=None
                            state.closest_distance=float('inf')
                            self._change(state,'SAVE','physical metal deposited')
                else:
                    node=state.target_node
                    report=self._node_reports[faction].get(id(node)) if node else None
                    if not report or self.tick-report[4]>80 or report[3]<=.05:
                        self._mission_reset(state,'resource report expired or depleted'); continue
                    state.target_xy=(report[1],report[2])
                    d=math.hypot(worker.x-state.target_xy[0],worker.y-state.target_xy[1])
                    if d<state.closest_distance-.5:
                        state.closest_distance=d; state.last_progress_tick=self.tick
                continue
            safe=[a for a in living if self._safe(a) and a.energy>35]
            if not safe:
                self._change(state,'PAUSED_EMERGENCY','no safe eligible worker'); continue
            if not friendly:
                worker=max(safe,key=lambda a:(a.metal,a.energy,-a.uid))
                candidates=self._candidate_nodes(faction,worker)
                if not candidates:
                    self._change(state,'PAUSED_EMERGENCY','no valid first site'); continue
                state.goal='establish first base'
                self._begin(state,'FOUND_FIRST',worker,candidates[0],'secure first site and pay four metal')
            else:
                base=friendly[0]; state.source_base_id=base.id
                if base.available>=CORE_METAL:
                    carriers=[a for a in safe if a.metal<=11]
                    if not carriers:
                        self._change(state,'PAUSED_EMERGENCY','no carrier with physical cargo capacity'); continue
                    worker=min(carriers,key=lambda a:(math.hypot(a.x-base.x,a.y-base.y),a.uid))
                    candidates=self._candidate_nodes(faction,worker)
                    if not candidates:
                        self._change(state,'PAUSED_EMERGENCY','no valid connected site'); continue
                    claim=f'{faction}:{self.tick}:{state.transitions}'
                    if not self.claim_metal(base,claim,CORE_METAL):
                        self._change(state,'REPLAN','stock claim unavailable'); continue
                    state.claim_id=claim; state.goal='found connected second base'
                    self._begin(state,'ASSIGN',worker,candidates[0],'claim stock and assign worker')
                else:
                    worker=max(safe,key=lambda a:(a.metal,a.energy,-a.uid))
                    candidates=self._candidate_nodes(faction,worker,require_site=False)
                    if not candidates:
                        self._change(state,'PAUSED_EMERGENCY','no fresh observed ore report'); continue
                    target=candidates[0]
                    state.goal='save metal at base for expansion'
                    self._begin(state,'SECURE',worker,target,'gather metal for the base')

    def _mission_proposal(self,agent,sensed,eligible):
        state=self.imperial_states[agent.faction]
        danger=((sensed.get('hazard') and sensed['hazard'][1]>.65)
                or sensed.get('pressure',0)>0
                or (agent.health<16 and sensed.get('enemy') is not None)
                or (sensed.get('enemy') is not None and dist(agent,sensed['enemy'])<12))
        if danger or not self._living(agent):
            return None
        if agent.energy<20 and 3 in eligible:
            # Only physically travel to a known friendly stock; no food is
            # transferred until the actual agent reaches a base and metabolizes.
            stocks=[b for b in self.bases if b.owner==agent.faction and b.food_stock>0]
            stocks.sort(key=lambda b:(math.hypot(agent.x-b.x,agent.y-b.y),b.id))
            if stocks:
                base=stocks[0]; distance=math.hypot(agent.x-base.x,agent.y-base.y)
                # Conservative gross movement+metabolic energy cost; no promise
                # of an obstacle-free path or survival en route.
                if BASE_REACH<distance<=25 and agent.energy-distance*(.055+.16/(.23*.7))>=0:
                    self.stats['imperial_food_navigation_decisions']+=1
                    self.mission_events.append({'tick':self.tick,'kind':'food_navigation','faction':agent.faction,
                        'uid':agent.uid,'position':[agent.x,agent.y],'base':base.id,'target':[base.x,base.y],
                        'energy':agent.energy,'action':'RETREAT','eligible':[ACTIONS[i] for i in eligible]})
                    return 3,(base.x,base.y),'imperial emergency · move to physical food reserve'
        if (state.assigned_uid!=agent.uid or not self._safe(agent) or agent.energy<=35):
            return None
        target=None
        if state.phase in ('FOUND_FIRST','FOUND_NEXT','SECURE') and state.target_node is not None:
            target=state.target_xy
        elif state.phase in ('ASSIGN','DEPOSIT'):
            base=next((b for b in self.bases if b.id==state.source_base_id),None)
            if base: target=(base.x,base.y)
        if target is None:
            return None
        index=0 if state.phase in ('FOUND_FIRST','SECURE') and agent.metal<CORE_METAL and 0 in eligible else 3
        if index not in eligible:
            return None
        if not state.reported_first_action:
            self.mission_events.append({'tick':self.tick,'kind':'mission_action','faction':agent.faction,
                'uid':agent.uid,'phase':state.phase,'action':ACTIONS[index],
                'position':[agent.x,agent.y],'target':list(target),
                'eligible':[ACTIONS[i] for i in eligible]})
            state.reported_first_action=True
        proposal=self._option_proposals.get(agent.uid)
        if proposal and list(target)==proposal['target']:
            self._option_proposals.pop(agent.uid,None)
            proposal['executed_start_tick']=self.tick
            self._option_pending[agent.uid]=proposal
        return index,target,'imperial '+state.phase.lower()+' · '+state.reason

    def territory(self):
        controlled={i:0 for i in range(6)}; contested=0
        for iy in range(7):
            for ix in range(10):
                x=(ix+.5)*10; y=(iy+.5)*62/7
                matches=[(math.hypot(b.x-x,b.y-y),b.owner) for b in self.bases
                         if math.hypot(b.x-x,b.y-y)<=14]
                if not matches: continue
                best=min(d for d,_ in matches)
                owners={owner for d,owner in matches if abs(d-best)<1e-9}
                if len(owners)==1: controlled[next(iter(owners))]+=1
                else: contested+=1
        return {'controlled':controlled,'contested':contested}

    def snapshot(self):
        terminal=getattr(self,'_manual_terminal_snapshot',None)
        if terminal is not None:
            return terminal
        result=super().snapshot()
        result['imperial']={'experimental':True,'strategy':self.strategy,'food_reserve_enabled':self.food_reserve_enabled,
          'protect_last_reproducer':self.protect_last_reproducer,'instinct_faction':self.instinct_faction,'done':self._imperial_done,
          'bases':[{'id':b.id,'owner':b.owner,'x':b.x,'y':b.y,'core_metal':b.core_metal,
                    'metal_stock':b.metal_stock,'food_stock':b.food_stock,'claims':dict(b.claims)} for b in self.bases],
          'missions':[{'faction':s.faction,'phase':s.phase,'goal':s.goal,'assigned_uid':s.assigned_uid,
                       'created_tick':s.created_tick,'deadline':s.deadline,'last_progress_tick':s.last_progress_tick,
                       'reason':s.reason,'transitions':s.transitions,'retries':s.retries} for s in self.imperial_states],
          'world_run_number':self.world_run_number,'recent_extinctions':list(self.recent_extinctions),
          'territory':self.territory(),'food_audit':dict(self.food_audit),'option_traces':list(self.option_traces),
          'mission_events':list(self.mission_events),
          'predictor_note':'native Lookahead is misspecified in stock-reserve ecology'}
        return result

    def export(self):
        result=super().export()
        result['config']['imperial_experimental']=True
        result['metadata']['imperial']='Summary only; no verified state restore. Native Lookahead ecology is misspecified.'
        return result

    def _choose(self,a,s):
        if self.forecaster: self.forecaster.before_decision(a)
        a.forecast={}
        f=self.factions[a.faction]; scores=self._utility(a,s)
        method=f.method
        eligible=self.eligible_indices(a,s)
        reason='realized costs, resources and local force balance'
        # Alarm reflex is absolute and identical for all policies.
        if s['hazard'] is not None and s['hazard'][1]>.65:
            index=3; reason='environment avoidance · '+s['hazard'][0]['kind']
        elif a.health<16 and s['enemy'] is not None:
            index=3; reason='survival override · low integrity'
        elif method=='Reflex':
            if 1 in eligible: index=1; reason='resource threshold → replicate'
            elif s['enemy'] and (a.trophic=='hunter' or dist(a,s['enemy'])<6):
                index=2 if a.health>s['enemy'].health*.88 else 3
                reason='local strength threshold'
            elif 0 in eligible: index=0; reason='ore gradient → harvest'
            else: index=3; reason='no reachable resource or opponent → wait'
        else:
            if method in ('UCB','Q-learning') and self.learning:
                p=self._learner(f,s['state'])
                if method=='UCB':
                    for i in eligible:
                        scores[i]=scores[i]*.34+p['mean'][i]+.75*math.sqrt(math.log(p['visits']+2)/(p['n'][i]+1))
                    reason='context UCB · reward + exploration bonus'
                else:
                    for i in eligible: scores[i]=scores[i]*.30+p['q'][i]
                    reason='context Q · delayed realized reward'
            elif method=='Opponent':
                observed=sum(f.opponent)-8
                concentration=max(f.opponent)/sum(f.opponent)
                if observed>=16 and concentration>.25 and s['enemy']:
                    predicted=max(range(8),key=lambda i:f.opponent[i])
                    if predicted in (0,1): scores[2]+=.65; scores[6]+=.8
                    elif predicted==2: scores[4]+=.9; scores[5]+=.5
                    elif predicted==3: scores[6]+=.7
                    elif predicted in (4,7): scores[5]+=.9
                    reason=f'opponent frequency model → {ACTIONS[predicted]}'
                    self.stats['opponent_predictions']+=1
                else: reason='uncertain opponent → diversified utility'
            elif method=='Lookahead': scores,reason=self._lookahead(a,s,scores)
            # Planning is a real cost. Recheck physical gates after it, including
            # the energy threshold for a birth at the edge of affordability.
            eligible=self.eligible_indices(a,s)
            if method in ('UCB','Q-learning') and self.learning and self.rng.random()<.10:
                index=self.rng.choice(eligible); reason+=' · explore'
            else:
                index=self._sample_best(eligible,lambda i:scores[i],True)
        if a.faction!=self.instinct_faction:
            self._report_observation(a,s)
        # Optional controlled experiment: preserve the native BUILD choice if
        # there is no other currently eligible living member of this faction.
        # This uses exact current own-faction eligibility, a broader information
        # contract than local _sense; it cannot supersede native emergency rules.
        last_reproducer=(a.faction!=self.instinct_faction and self.protect_last_reproducer and index==1 and 1 in eligible
            and not any(other is not a and other.faction==a.faction and self._living(other)
                        and self.birth_eligible(other) for other in self.agents))
        if last_reproducer:
            mission=None
            self.stats['imperial_last_reproducer_guards']+=1
            reason+=' · preserve native last-eligible BUILD'
        else:
            mission=None if a.faction==self.instinct_faction else self._mission_proposal(a,s,eligible)
        mission_target=None
        if mission is not None:
            index,mission_target,reason=mission
            a.forecast={}
        a.state=s['state']; a.chosen=index; a.action=ACTIONS[index]
        a.target=self._target(a,s,a.action)
        if mission_target is not None:
            a.target=mission_target
        elif method=='Lookahead' and 'predictive_target' in globals():
            a.target=predictive_target(self,a,s,a.action,a.target)
        if mission_target is None and index==3 and not s.get('enemy') and not s.get('hazard'):
            reason+=' · stationary wait'
        a.trace={'scores':{ACTIONS[i]:round(scores[i],3) for i in eligible},
                 'eligible':[ACTIONS[i] for i in eligible],
                 'reason':reason,'reward':round(a.last_reward,4),'method':method,
                 'context':a.state,'hazard_knowledge':'unknown relic outcome' if any(h['kind']=='relic' and a.faction not in h['knowledge'] for h in self.hazards) else 'observed local hazards','uncertainty':round(1-max(f.opponent)/sum(f.opponent),3)}
        if self.command and a.faction!=self.instinct_faction: a.trace['command']=self.command.status(a)
        if method=='Lookahead' and a.forecast:
            a.trace['forecast']=dict(a.forecast)
        a.next_decision=self.tick+8+self.rng.randrange(5)
        f.decisions+=1; self.stats['decisions']+=1
        a.decision_id=self.stats['decisions']
        f.decisions_by_action[a.action]=f.decisions_by_action.get(a.action,0)+1
        if self.forecaster:
            self.forecaster.note_decision(a)
            if method=='Lookahead' and a.forecast:
                self.forecaster.record(a,a.forecast)
                self.forecaster.record_validation(a,a.forecast)
        for e in s['enemies']:
            # Many teammates seeing one decision is one observation, not many
            # independent confirmations of predictability.
            if e.decision_id and f.observed_decisions.get(e.uid)!=e.decision_id:
                f.opponent[ACTIONS.index(e.action)]+=1
                f.observed_decisions[e.uid]=e.decision_id
                self.stats['unique_opponent_observations']+=1
        if len(f.observed_decisions)>self.max_agents*2:
            f.observed_decisions={uid:serial for uid,serial in f.observed_decisions.items() if uid in self._alive}
        # Bounded leaky statistics continue adapting after a regime shift.
        if sum(f.opponent)>240:
            f.opponent=[1+(v-1)*.65 for v in f.opponent]



class ImperialView(BattleView):
    def draw(self, world, w, h, focus_uid=None, overlay=True, visual_tick=None):
        ink = self.ink
        ink.begin()
        ink.layer = 'terrain'
        self.hitboxes.clear()
        w, h = max(400, w), max(300, h)
        t = world.tick if visual_tick is None else visual_tick
        scale = min((w-64)/WORLD_W, (h-220)/WORLD_H)
        self.geometry = ((w-WORLD_W*scale)/2, 122, scale)
        # Slow visual lenses explain different real model layers without mutating it.
        self.lens = ('ECOSYSTEM', 'COMMAND / CONTROL', 'TACTICAL INTENT', 'FEEDBACK', 'GENEALOGY')[int(t//300) % 5]
        command = getattr(world, 'command', None)
        self.command_status = ({a.uid: command.status(a) for a in world.agents}
                               if command is not None else {})
        ink.rect(0, 0, w, h, fill=VBG, outline='')
        self._terrain(world, t)
        ink.layer = 'hazards'
        for hazard in getattr(world, 'hazards', ()):
            self._hazard(hazard, t)
        ink.layer = 'nodes'
        for node in world.nodes:
            self._node(node, t)
        selected = next((a for a in world.agents if a.uid == focus_uid), None)
        if selected is None and world.agents:
            # A stable rotating observation, independent of model RNG.
            ordered = sorted(world.agents, key=lambda a: a.uid)
            selected = ordered[(int(t//210)*13) % len(ordered)]
        self.selected_uid = selected.uid if selected else None
        ink.layer = 'trails'
        for a in world.agents:
            self._trail(a, selected is a)
        ink.layer = 'command'
        self._command_links(world, selected, t)
        ink.layer = 'crabs'
        for a in world.agents:
            self._crab(a, world, t, selected is a)
        ink.layer = 'effects'
        self._effects(world, t)
        ink.layer = 'focus'
        if selected is not None:
            self._focus(selected, world, t)
        ink.layer = 'header'
        self._header(world, w, overlay)
        self._ecology_strip(world, w)
        ink.layer = 'hud'
        if overlay:
            self._ribbons(world, w, h)
            # Observation card is compact and alternates out in pure ecology lens.
            if selected is not None and (focus_uid is not None or self.lens != 'ECOSYSTEM'):
                self._decision_card(selected, world, w, h)
            self._events(world, w, h)
        else:
            ink.text(24, h-22, 'H  telemetry     F  fullscreen     SPACE  pause', 10, VMUTED)
        ink.layer = 'nodes'
        for base in world.bases:
            px,py=self.point(base.x,base.y)
            ink.circle(px,py,7,color=FACTION_COLORS[base.owner],fill='#101c25',width=2)
            ink.text(px,py,'+',9,FACTION_COLORS[base.owner],anchor='center',bold=True)
        ink.layer = 'header'
        label='IMPERIAL EXPERIMENT'
        if world.instinct_faction is not None:
            label+=' · INSTINCT '+world.factions[world.instinct_faction].name
        ink.text(28,68,label,9,'#b8d3e3',bold=True)
        ink.end()
        return {'world_box': (*self.geometry[:2], WORLD_W*scale, WORLD_H*scale),
                'selected_uid': self.selected_uid, 'lens': self.lens,
                'primitives': ink.command_count, 'hitboxes': dict(self.hitboxes)}


MAX_EXTINCTION_HISTORY = 3


def restart_after_extinction(world):
    """Return a fresh world and a truthful, bounded record; never restore old assets."""
    if not world._imperial_done or world.agents:
        raise ValueError('automatic restart requires an actually extinct world')
    stats=world.stats
    summary={'status':'extinct', 'world_run_number':world.world_run_number,
             'seed':world.seed, 'ticks':world.tick, 'episode':world.episode,
             'elapsed_seconds':round(max(0.0,time.perf_counter()-world._world_started_at),3),
             'final_population':len(world.agents), 'surviving_bases':len(world.bases),
             'strategy':world.strategy, 'food_reserve_enabled':world.food_reserve_enabled,
             'instinct_faction':world.instinct_faction,'protect_last_reproducer':world.protect_last_reproducer,
             'faction_goals':[{'faction':state.faction,'goal':state.goal,'phase':state.phase,
                               'reason':state.reason,'transitions':state.transitions,'retries':state.retries}
                              for state in world.imperial_states],
             'recent_mission_events':[dict(event) for event in list(world.mission_events)[-16:]],
             'counters':{key:stats.get(key,0) for key in ('deaths','starvation_ticks','starvation_deaths',
                            'births_forager','births_hunter','energy_spent','nutrient_consumed',
                            'imperial_inherited_reassignments','imperial_replans_after_worker_death')},
             'bases_founded':stats.get('imperial_bases_founded',0),
             'food_reserved':round(stats.get('imperial_food_reserved',0.0),6),
             'food_rationed':round(stats.get('imperial_food_rationed',0.0),6),
             'starvation_deaths':stats.get('starvation_deaths',0),
             'metal_initial':world.metal_initial, 'metal_final':world.metal_total(),
             'new_world':'fresh separate ecology; old goals, agents and bases are not inherited'}
    history=(list(world.recent_extinctions)+[summary])[-MAX_EXTINCTION_HISTORY:]
    fresh=ImperialWorld(seed=(world.seed+1)%(2**32),max_agents=world.max_agents,
                        episode_ticks=world.episode_ticks,auto=world.auto,
                        learning=world.learning,strategy=world.strategy,
                        food_reserve=world.food_reserve_enabled,
                        protect_last_reproducer=world.protect_last_reproducer,
                        instinct_faction=world.instinct_faction)
    fresh.world_run_number=world.world_run_number+1
    fresh.recent_extinctions=history
    return fresh


class ImperialApp(BattleApp):
    """Keep the native display running by starting a clearly separate world on extinction."""
    def frame(self):
        if (not self.closed and self.running and self._visible and not self.error
                and self.root.state()!='iconic' and self.world._imperial_done):
            old_seed=self.world.seed
            self.world=restart_after_extinction(self.world)
            self.focus_uid=None
            self.credit=0.0
            self._last=time.perf_counter()
            self._notice=f'WORLD {old_seed} EXTINCT  ·  NEW WORLD {self.world.seed}'
            self._notice_until=time.perf_counter()+15.0
        return super().frame()


def main(argv=None):
    parser=argparse.ArgumentParser(description='CHITIN opt-in imperial experiment')
    parser.add_argument('--seed',type=int,default=42)
    parser.add_argument('--strategy',choices=('imperial','optionality'),default='imperial')
    parser.add_argument('--no-food-reserve',action='store_true',help='same-world comparison without reserve transfers')
    parser.add_argument('--protect-last-reproducer',action='store_true',help='opt-in own-faction BUILD safeguard experiment')
    parser.add_argument('--instinct-faction',type=int,choices=range(6),help='0–5: local Reflex competitor, without faction missions or command targeting')
    parser.add_argument('--steps',type=int,default=0,help='headless simulation, 0 opens native GUI')
    parser.add_argument('--export',type=Path,help='non-resumable observed summary')
    args=parser.parse_args(argv)
    if args.steps:
        world=ImperialWorld(seed=args.seed,max_agents=60,strategy=args.strategy,food_reserve=not args.no_food_reserve,protect_last_reproducer=args.protect_last_reproducer,instinct_faction=args.instinct_faction)
        for _ in range(args.steps):
            world.step()
            if world._imperial_done: break
        if args.export:
            import json
            args.export.write_text(json.dumps(world.export(),ensure_ascii=False,indent=2),encoding='utf-8')
        print('tick',world.tick,'bases',len(world.bases),'food_residual',world.food_audit.get('residual'))
        return 0
    import battle_evolution as base_model
    from functools import partial
    base_model.BattleWorld=partial(ImperialWorld,strategy=args.strategy,food_reserve=not args.no_food_reserve,protect_last_reproducer=args.protect_last_reproducer,instinct_faction=args.instinct_faction)
    app=ImperialApp(seed=args.seed,max_agents=60)
    app.view=ImperialView(app.ink)
    original_draw=app.draw
    def draw():
        original_draw()
        uid=app.view.selected_uid
        selected=next((a for a in app.world.agents if a.uid==uid),None)
        if selected:
            state=app.world.imperial_states[selected.faction]
            bases=[b for b in app.world.bases if b.owner==selected.faction]
            title=(f'CHITIN — IMPERIAL EXPERIMENT [{app.world.strategy}] | {state.phase}: {state.reason} | '
                   f'metal {sum(b.metal_stock for b in bases):.1f} food {sum(b.food_stock for b in bases):.1f}')
        else:
            title='CHITIN — IMPERIAL EXPERIMENT | no living organisms'
        if app.world.instinct_faction is not None:
            title+=f' | INSTINCT FACTION {app.world.instinct_faction}'
        if app.world.recent_extinctions:
            previous=app.world.recent_extinctions[-1]
            title+=f" | world {previous['seed']} extinct → fresh {app.world.seed}"
        if app.root.title()!=title: app.root.title(title)
    app.draw=draw
    app.run()
    return 0


if __name__=='__main__':
    raise SystemExit(main())
