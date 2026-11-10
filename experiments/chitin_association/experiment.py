"""Bounded CHITIN association experiments on SHA-verified Windows physics.

Only explicit CLI execution creates worlds. Results must be outside this tree.
"""
from __future__ import annotations
import argparse
from collections import Counter, defaultdict, deque
from dataclasses import replace
import gzip
import hashlib
import json
import math
from pathlib import Path
import random
import resource
import statistics
import subprocess
import sys
import time

HERE = Path(__file__).resolve().parent
REFERENCE = HERE / 'reference_windows'
sys.path.insert(0, str(REFERENCE))
import battle_evolution as engine
import local_world as local
import context_filter as context

SCENARIOS = ('open', 'corridor', 'dispersed', 'threat')
PAIR_GEOMETRIES = ('head_on', 'oblique', 'corridor', 'wall', 'same_goal')
COORD_ARMS = ('A0', 'A1', 'A2', 'A1_alignment')
PAIR_ARMS = ('D0', 'D1', 'D_no_separation')


def canonical(obj):
    return json.dumps(obj, sort_keys=True, ensure_ascii=False, separators=(',', ':'), allow_nan=False)


def digest(obj):
    return hashlib.sha256(canonical(obj).encode()).hexdigest()


def write(path, obj):
    Path(path).write_text(json.dumps(obj, ensure_ascii=False, indent=2, allow_nan=False) + '\n')


def event_seed(seed, tick, domain, *ids):
    return int.from_bytes(hashlib.sha256(canonical([seed, tick, domain, *ids]).encode()).digest()[:8], 'big')


def norm(x, y):
    d = math.hypot(x, y)
    return (x / d, y / d) if d > 1e-12 else (0., 0.)


class Coordination(context.ContextPolicy):
    """Change target steering only; native action and physical costs survive."""
    def __init__(self, arm):
        super().__init__(faction=0, predictor_on=False, selector_on=False, pure=True)
        self.arm = arm
        self.previous_allies = {}

    def select(self, obs, memory, rng):
        chosen = super().select(obs, memory, rng)
        before = self.previous_allies
        self.previous_allies = {a.uid: (obs.tick, a.x, a.y) for a in obs.allies}
        if obs.faction != 0 or self.arm == 'A0' or chosen.action in ('BUILD', 'RETREAT') or not obs.allies:
            return chosen
        distances = [math.hypot(a.x - obs.x, a.y - obs.y) for a in obs.allies]
        crowded = min(distances) < 1.8
        obstructed = any(h.kind == 'mountain' and math.hypot(obs.x-h.x, obs.y-h.y) < h.radius+4 for h in obs.hazards)
        # The gate sees only current, immutable local observation. Cohesion is
        # warranted by observed threat; foraging alone does not imply group need.
        active = self.arm != 'A2' or (bool(obs.enemies) and not crowded and not obstructed)
        if not active:
            return chosen
        cx = statistics.fmean(a.x for a in obs.allies)
        cy = statistics.fmean(a.y for a in obs.allies)
        gx, gy = norm(chosen.target[0]-obs.x, chosen.target[1]-obs.y)
        ax, ay = norm(cx-obs.x, cy-obs.y)
        vx, vy = gx+.35*ax, gy+.35*ay
        if self.arm == 'A1_alignment':
            velocities = [(a.x-before[a.uid][1], a.y-before[a.uid][2]) for a in obs.allies
                          if a.uid in before and obs.tick > before[a.uid][0]]
            if velocities:
                ux, uy = norm(statistics.fmean(v[0] for v in velocities), statistics.fmean(v[1] for v in velocities))
                vx += .20*ux
                vy += .20*uy
        ux, uy = norm(vx, vy)
        distance = math.hypot(chosen.target[0]-obs.x, chosen.target[1]-obs.y)
        target = (engine.clamp(obs.x+ux*distance, 1, 99), engine.clamp(obs.y+uy*distance, 1, 61))
        return replace(chosen, target=target, reason=chosen.reason+'; '+self.arm+' steering')


class InstrumentedWorld(context.ContextWorld):
    def __init__(self, *args, **kwargs):
        self.motion = Counter()
        self.last_progress = defaultdict(lambda: deque(maxlen=12))
        self.action_rows = []
        self.motion_rows = []
        super().__init__(*args, **kwargs)

    def _environment(self):
        saved = self.rng
        self.rng = random.Random(event_seed(self.seed, self.tick, 'environment'))
        try:
            super()._environment()
        finally:
            self.rng = saved

    def _hazard_step(self):
        saved = self.rng
        self.rng = random.Random(event_seed(self.seed, self.tick, 'hazard'))
        try:
            super()._hazard_step()
        finally:
            self.rng = saved

    def _fight(self, a, b):
        saved = self.rng
        self.rng = random.Random(event_seed(self.seed, self.tick, 'encounter', *sorted((a.uid, b.uid))))
        try:
            return super()._fight(a, b)
        finally:
            self.rng = saved

    def _choose(self, a, observation):
        super()._choose(a, observation)
        if a.faction == 0:
            self.action_rows.append({'tick': self.tick, 'uid': a.uid, 'observed_at': observation.tick,
                'action': a.action, 'target': a.target, 'position': [a.x, a.y],
                'allies_seen': [b.uid for b in observation.allies], 'enemies_seen': [b.uid for b in observation.enemies],
                'reason': a.trace['reason'], 'known_action_propensity': None,
                'forecast_status': 'not_estimated', 'counterfactual_outcome': None})

    def _move(self, a):
        before = (a.x, a.y, a.energy)
        target = a.target
        olddist = math.hypot(a.x-target[0], a.y-target[1]) if target else 0.
        super()._move(a)
        if a.faction != 0:
            return
        moved = math.hypot(a.x-before[0], a.y-before[1])
        progress = olddist-math.hypot(a.x-target[0], a.y-target[1]) if target else 0.
        self.motion['distance'] += moved
        self.motion['movement_energy'] += before[2]-a.energy
        self.motion['positive_progress'] += max(0., progress)
        self.motion['movement_ticks'] += 1
        close = [b for b in self._near(a, .9) if b.faction == a.faction]
        self.motion['close_contact_ticks'] += bool(close)
        self.motion['no_progress_ticks'] += moved > .02 and progress < .02 and olddist > 1.35
        allies = [b for b in self._near(a, 18) if b.faction == a.faction]
        if allies:
            self.motion['nearest_distance_sum'] += min(engine.dist(a, b) for b in allies)
            self.motion['nearest_distance_count'] += 1
        self.motion_rows.append({'tick':self.tick,'uid':a.uid,'before':list(before),'after':[a.x,a.y,a.energy],
            'target':target,'close_contact':bool(close),'nearest_ally':min((engine.dist(a,b) for b in allies),default=None)})


def mountain(uid, x, y, radius=4.):
    return {'id': uid, 'kind': 'mountain', 'x': x, 'y': y, 'radius': radius, 'age': 40,
            'ttl': 100000, 'warning': False, 'heading': 0., 'phase': 0., 'knowledge': {}, 'touches': {}, '_polarity': 1}


def coordinate_world(seed, scenario, group, arm):
    w = InstrumentedWorld(seed=seed, max_agents=60, auto=False, learning=False,
                          episode_ticks=1000, policy=Coordination(arm))
    rng = random.Random(event_seed(seed, 0, 'setup', scenario, group))
    w.agents=[]; w._alive={}; w._grid={}; w.uid_counter=0; w.hazards=[]; w.nodes=[]
    w.bases=[]; w.reserve=180.; w.nutrient=engine.FOOD_CAPACITY; w.mode='Nugget rush'
    w.pending.clear(); w.records.clear(); w._last_snapshot.clear(); w._counters.clear()
    w._local_memory.clear(); w._local_rng.clear(); w._local_policies.clear()
    for faction in [0,1]:
        for n in range(group):
            x = 36 if faction == 0 else (48 if scenario == 'threat' else 64)
            y = 31+(n-(group-1)/2)*1.8
            a=w._new_crab(faction, x+rng.uniform(-.4,.4), y+rng.uniform(-.3,.3), trophic='forager')
            a.heading=0. if faction==0 else math.pi
            a.next_decision=0
    for i in range(24):
        if scenario=='dispersed': x,y=rng.uniform(18,82),rng.uniform(8,54)
        else: x,y=rng.uniform(44,56),rng.uniform(25,37)
        w.nodes.append(engine.Node(x,y,20.,20.,i%3,0.))
    if scenario=='corridor':
        w.hazards=[mountain(1,50,24.5,4.5),mountain(2,50,37.5,4.5)]
    w._rebuild_grid();w.metal_initial=w.metal_total();w.stats.clear()
    initial={'agents':[[a.uid,a.faction,a.x,a.y,a.energy,a.health,a.metal] for a in w.agents],
             'nodes':[[n.x,n.y,n.amount] for n in w.nodes], 'hazards':w.hazards, 'metal':w.metal_initial}
    return w,digest(initial)


def run_coordination(seed, scenario, group, arm, horizon, emit):
    w, fingerprint = coordinate_world(seed,scenario,group,arm)
    cpu, wall = time.process_time(),time.perf_counter()
    founders={a.uid for a in w.agents if a.faction==0}
    initial_energy=sum(a.energy for a in w.agents if a.faction==0)
    for _ in range(horizon):
        if w._imperial_done:break
        w.step()
    w.cutoff('horizon_or_absorbing_terminal')
    final=[a for a in w.agents if a.faction==0]
    row={'experiment':'coordination','seed':seed,'scenario':scenario,'group':group,'arm':arm,
         'initial_hash':fingerprint,'horizon':horizon,'ticks':w.tick,'initial_founders':sorted(founders),
         'surviving_founders':[a.uid for a in final if a.uid in founders], 'population':len(final),
         'survival':sum(a.uid in founders for a in final)/group, 'births':w.factions[0].births,
         'mined':sum(w._counters.get(uid,{}).get('mined',0.) for uid in founders),
         'metal_error':w.metal_total()-w.metal_initial,'food_error':w.food_audit.get('residual',0.),
         'motion':dict(w.motion),'decisions':len(w.action_rows),'cpu_seconds':time.process_time()-cpu,
         'wall_seconds':time.perf_counter()-wall,'initial_energy':initial_energy,
         'final_energy':sum(a.energy for a in final),'final_health':sum(a.health for a in final),
         'remaining_ore':sum(n.amount for n in w.nodes),'endpoint_censored':False,
         'remaining_reserve':w.reserve,'initial_metal':w.metal_initial,
         'base_metal':sum(b.core_metal+b.metal_stock for b in w.bases),
         'termination':'absorbing' if w._imperial_done else 'cutoff'}
    emit({'type':'coordination_trace', 'key':[seed,scenario,group,arm], 'decisions':w.action_rows,
          'intervals':w.records,'motion':w.motion_rows,'final_agents':[{'uid':a.uid,'faction':a.faction,'health':a.health,'energy':a.energy,'metal':a.metal,'position':[a.x,a.y]} for a in w.agents]})
    return row


class PairWorld(engine.BattleWorld):
    def _near(self,a,radius=16):
        if getattr(self, 'no_separation', False) and radius == .9:
            return []
        return super()._near(a,radius)


def pair_setup(seed, geometry, arm):
    w=PairWorld(seed=seed,max_agents=6,auto=False,learning=False)
    w.no_separation=arm=='D_no_separation'
    w.agents=[];w._alive={};w._grid={};w.nodes=[];w.hazards=[];w.uid_counter=0
    rng=random.Random(event_seed(seed,0,'pair',geometry));cx=rng.uniform(43,57);cy=rng.uniform(24,38)
    # No tuning on held-out geometry: oblique rotations and near-wall corridor
    # retain exact opposing goals but differ from development head-on geometry.
    angle=rng.uniform(-.6,.6) if geometry=='oblique' else 0.
    if geometry=='wall': cy=1.1
    ux,uy=math.cos(angle),math.sin(angle)
    positions=[(cx-5*ux,cy-5*uy),(cx+5*ux,cy+5*uy)]
    if seed%2: positions.reverse()
    for pos in positions:w._new_crab(0,*pos,trophic='forager')
    goals={w.agents[0].uid:positions[1],w.agents[1].uid:positions[0]}
    if geometry=='same_goal':goals={a.uid:(cx,cy) for a in w.agents}
    if geometry=='corridor':w.hazards=[mountain(1,cx,cy-5.4,4.),mountain(2,cx,cy+5.4,4.)]
    for a in w.agents:a.action='MINE';a.target=goals[a.uid]
    w._rebuild_grid();w.stats.clear()
    return w,goals,digest({'positions':positions,'goals':goals,'hazards':w.hazards})


def run_pair(seed, geometry, arm, horizon, emit):
    w,goals,fingerprint=pair_setup(seed,geometry,arm)
    initial={a.uid:math.dist((a.x,a.y),goals[a.uid]) for a in w.agents}
    history={a.uid:deque(maxlen=9) for a in w.agents};waypoints={};arrival={};rows=[];flips=Counter();blocked=Counter();triggers=Counter()
    previous_heading={};path=Counter();closest=100.;cpu,wall=time.process_time(),time.perf_counter()
    for tick in range(horizon):
        w.tick=tick
        order=list(w.agents);random.Random(event_seed(seed,tick,'turn_order')).shuffle(order)
        for a in order:
            goal=goals[a.uid];d=math.dist((a.x,a.y),goal);history[a.uid].append(d)
            close=[b for b in w._near(a,1.4) if b.faction==a.faction]
            stalled=len(history[a.uid])==9 and history[a.uid][0]-d<.1
            active=waypoints.get(a.uid)
            if active and (tick>=active[1] or math.dist((a.x,a.y),active[0])<.3):
                waypoints.pop(a.uid);active=None
            if arm=='D1' and not active and stalled and close and d>1.35:
                # One change: retain a local right-side waypoint for 16 ticks.
                # Both agents use the same relative rule; UID grants no priority.
                ux,uy=norm(goal[0]-a.x,goal[1]-a.y)
                target=(engine.clamp(a.x+ux*.7+uy*1.2,.5,99.5),engine.clamp(a.y+uy*.7-ux*1.2,.5,61.5))
                waypoints[a.uid]=(target,tick+16);active=waypoints[a.uid];triggers[a.uid]+=1
            a.target=active[0] if active else goal
            before=[a.x,a.y,a.energy];proposed=list(a.target);neighbors=[b.uid for b in w._near(a,.9)]
            native_before=w.stats['mountain_detours'];engine.BattleWorld._move(w,a)
            after=[a.x,a.y,a.energy];moved=math.dist(before[:2],after[:2]);path[a.uid]+=moved
            distance=math.dist(after[:2],goal);progress=d-distance
            if a.uid in previous_heading:
                delta=abs((a.heading-previous_heading[a.uid]+math.pi)%math.tau-math.pi)
                flips[a.uid]+=delta>math.pi/2
            previous_heading[a.uid]=a.heading
            blocked[a.uid]+=progress<.02 and d>1.35
            if distance<=.4:arrival.setdefault(a.uid,tick+1)
            rows.append({'tick':tick,'uid':a.uid,'goal':list(goal),'proposed_target':proposed,'before':before,'after':after,
                         'heading':a.heading,'separation_neighbors':neighbors,'mountain_projection':w.stats['mountain_detours']-native_before,
                         'progress':progress,'waypoint_active':bool(active)})
        closest=min(closest,engine.dist(*w.agents))
    emit({'type':'pair_trace','key':[seed,geometry,arm],'rows':rows})
    return {'experiment':'deadlock','seed':seed,'geometry':geometry,'arm':arm,'initial_hash':fingerprint,
            'horizon':horizon,'success_both':len(arrival)==2,'arrival':arrival,
            'final_distance':{a.uid:math.dist((a.x,a.y),goals[a.uid]) for a in w.agents},
            'initial_distance':initial,'spent_energy':{a.uid:80-a.energy for a in w.agents},'path':dict(path),
            'heading_flips':dict(flips),'blocked_ticks':dict(blocked),'triggers':dict(triggers),
            'min_gap':closest,'cpu_seconds':time.process_time()-cpu,'wall_seconds':time.perf_counter()-wall,
            'scope':'movement subsystem, fixed goals; no metabolism/combat/reproduction'}


def source_identity():
    repo=HERE.parents[1]
    status=subprocess.check_output(['git','-C',str(repo),'status','--porcelain'],text=True)
    commit=subprocess.check_output(['git','-C',str(repo),'rev-parse','HEAD'],text=True).strip()
    hashes={str(p.relative_to(repo)):hashlib.sha256(p.read_bytes()).hexdigest() for p in HERE.rglob('*') if p.is_file() and '__pycache__' not in p.parts}
    return {'commit':commit,'clean':not status.strip(),'hashes':hashes}


def execute(args):
    out=Path(args.output).resolve();repo=HERE.parents[1]
    if out==repo or repo in out.parents:raise ValueError('results must be outside worktree')
    out.mkdir(parents=True,exist_ok=False)
    config=json.loads(Path(args.protocol).read_text())
    identity=source_identity()
    if args.phase=='evaluation' and not identity['clean']:raise RuntimeError('evaluation requires clean committed tree')
    phase=config[args.phase];seeds=range(phase['seed_start'],phase['seed_start']+phase['n'])
    write(out/'freeze.json',{'source':identity,'protocol':config,'phase':args.phase,'argv':sys.argv,'created_utc':time.time()})
    limit=180 if args.phase=='development' else 2400
    resource.setrlimit(resource.RLIMIT_CPU,(limit,limit+5))
    resource.setrlimit(resource.RLIMIT_AS,(2*1024**3,2*1024**3))
    cpu,wall=time.process_time(),time.perf_counter();rows=[]
    with gzip.open(out/'raw.jsonl.gz','wt',encoding='utf-8') as raw:
        def emit(obj):raw.write(canonical(obj)+'\n')
        try:
            for seed in seeds:
                if args.experiment=='coordination':
                    for scenario in config['coordination']['scenarios']:
                        for group in config['coordination']['groups']:
                            for arm in COORD_ARMS:
                                row=run_coordination(seed,scenario,group,arm,config['coordination']['horizon'],emit);rows.append(row);emit({'type':'outcome','row':row})
                else:
                    geometries=config['deadlock']['development_geometries'] if args.phase=='development' else PAIR_GEOMETRIES
                    for geometry in geometries:
                        for arm in PAIR_ARMS:
                            row=run_pair(seed,geometry,arm,config['deadlock']['horizon'],emit);rows.append(row);emit({'type':'outcome','row':row})
                print(args.experiment,args.phase,'seed',seed,'rows',len(rows),flush=True)
        except BaseException as error:
            write(out/'invalid.json',{'error':repr(error),'completed_rows':len(rows)});raise
    write(out/'outcomes.json',rows)
    receipt={'status':'complete','rows':len(rows),'cpu_seconds':time.process_time()-cpu,'wall_seconds':time.perf_counter()-wall,
             'max_rss_kib':resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,'raw_sha256':hashlib.sha256((out/'raw.jsonl.gz').read_bytes()).hexdigest(),
             'storage_bytes':sum(p.stat().st_size for p in out.iterdir()),'source':identity,'api_calls':0,'api_cost':0}
    write(out/'receipt.json',receipt)


if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('--experiment',choices=['coordination','deadlock'],required=True)
    parser.add_argument('--phase',choices=['development','evaluation'],required=True);parser.add_argument('--protocol',required=True);parser.add_argument('--output',required=True)
    execute(parser.parse_args())
