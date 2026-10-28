"""Bounded, deterministic proposals over one observation; no execution authority."""
from __future__ import annotations

import json
import hashlib
import math
import re

VERSION = 'chitin.ooda.typed-dsl.v1'
ACTIONS = ('MINE','BUILD','ATTACK','RETREAT','GUARD','FLANK','RAID','ESCORT')
FIELDS = ('tick','energy','health','observed_node.amount')
MAX_AST_NODES = 64
MAX_DEPTH = 10
MAX_ITERATIONS = 8
MAX_FUEL = 128
MAX_OUTPUT = 8
MAX_PROGRAM_BYTES = 16384
UNKNOWN = object()


class DSLReject(ValueError):
    """Unsupported, invalid or exhausted bounded program."""


def number(value):
    if not isinstance(value,(int,float)) or isinstance(value,bool):
        return False
    try:
        return math.isfinite(value)
    except OverflowError:
        return False


def exact(node, keys):
    if not isinstance(node,dict) or set(node) != set(keys):
        raise DSLReject('invalid node fields')


def identifier(value):
    return isinstance(value,str) and re.fullmatch(r'[a-z][a-z0-9_]{0,31}',value) is not None


def validate(program):
    """Validate every branch, including branches that would not run."""
    try:
        encoded=json.dumps(program,ensure_ascii=False,allow_nan=False,separators=(',',':')).encode('utf-8')
    except (ValueError,TypeError,OverflowError,RecursionError) as exc:
        raise DSLReject('invalid program serialization') from exc
    if len(encoded)>MAX_PROGRAM_BYTES:
        raise DSLReject('program size exceeded')
    count=0
    found=set()

    def visit(node,depth):
        nonlocal count
        count+=1
        if count>MAX_AST_NODES or depth>MAX_DEPTH or not isinstance(node,dict):
            raise DSLReject('AST size or depth exceeded')
        op=node.get('op')
        if op=='Seq':
            exact(node,('op','steps'))
            if not isinstance(node['steps'],list) or not 1<=len(node['steps'])<=MAX_AST_NODES:
                raise DSLReject('invalid sequence')
            found.add(op)
            for child in node['steps']:visit(child,depth+1)
        elif op=='If':
            exact(node,('op','predicate','then','else'))
            pred=node['predicate']
            if not isinstance(pred,dict):raise DSLReject('invalid predicate')
            if pred.get('op')=='is_legal':
                exact(pred,('op','action'))
                if pred['action'] not in ACTIONS:raise DSLReject('unsupported action')
            elif pred.get('op') in ('ge','lt'):
                exact(pred,('op','var','value'))
                if not identifier(pred['var']) or not number(pred['value']):raise DSLReject('invalid numeric predicate')
            else:raise DSLReject('unsupported predicate')
            found.add(op)
            visit(node['then'],depth+1);visit(node['else'],depth+1)
        elif op=='Repeat':
            exact(node,('op','count','body'))
            n=node['count']
            if not isinstance(n,int) or isinstance(n,bool) or not 1<=n<=MAX_ITERATIONS:
                raise DSLReject('invalid iteration bound')
            found.add(op);visit(node['body'],depth+1)
        elif op=='Read':
            exact(node,('op','field','into'))
            if node['field'] not in FIELDS or not identifier(node['into']):raise DSLReject('unavailable field or variable')
        elif op=='Propose':
            exact(node,('op','action'))
            if node['action'] not in ACTIONS:raise DSLReject('unsupported action')
        elif op=='Goal':
            exact(node,('op','metric','operator','value','horizon'))
            n=node['horizon']
            if (node['metric']!='actor_alive' or node['operator']!='status_equals' or node['value'] is not True
                    or not isinstance(n,int) or isinstance(n,bool) or not 1<=n<=100):
                raise DSLReject('unsupported goal or missing bounded deadline')
        else:raise DSLReject('unsupported operation')

    if not isinstance(program,dict) or program.get('op')!='Seq':raise DSLReject('root must be Seq')
    visit(program,1)
    if not {'Seq','If','Repeat'} <= found:raise DSLReject('program requires sequence, branch and finite iteration')
    return count


def observation(snapshot):
    """Reject future/extra schema fields; missing whitelisted facts stay unknown."""
    allowed={'seed','episode','tick','knowledge_cutoff_tick','actor_uid','model_version',
             'runtime_sha256','legal_actions','energy','health','observed_node','observation_scope'}
    required={'seed','episode','tick','knowledge_cutoff_tick','actor_uid','model_version',
              'runtime_sha256','legal_actions','observation_scope'}
    if not isinstance(snapshot,dict) or set(snapshot)-allowed or not required<=set(snapshot):
        raise DSLReject('observation schema')
    try:
        if len(json.dumps(snapshot,ensure_ascii=False,allow_nan=False,separators=(',',':')).encode('utf-8'))>MAX_PROGRAM_BYTES:
            raise DSLReject('observation size exceeded')
    except (ValueError,TypeError,OverflowError,RecursionError) as exc:
        raise DSLReject('invalid observation serialization') from exc
    tick=snapshot.get('tick');cutoff=snapshot.get('knowledge_cutoff_tick')
    if (not isinstance(tick,int) or isinstance(tick,bool) or tick<0 or not isinstance(cutoff,int)
            or isinstance(cutoff,bool) or cutoff!=tick):raise DSLReject('invalid knowledge cutoff')
    legal=snapshot.get('legal_actions')
    if (not isinstance(legal,list) or not legal or len(legal)>len(ACTIONS)
            or any(not isinstance(a,str) or a not in ACTIONS for a in legal)
            or len(set(legal))!=len(legal)):
        raise DSLReject('invalid observed action set')
    for name in ('energy','health'):
        if name in snapshot and not number(snapshot[name]):raise DSLReject('invalid numeric observation')
    for name in ('seed','episode','actor_uid'):
        if name in snapshot and (not isinstance(snapshot[name],int) or isinstance(snapshot[name],bool)
                or snapshot[name] < (0 if name=='seed' else 1)):
            raise DSLReject('invalid metadata')
    if 'seed' in snapshot and snapshot['seed']>=2**32:raise DSLReject('invalid seed')
    if 'model_version' in snapshot and (not isinstance(snapshot['model_version'],str) or len(snapshot['model_version'])>128):
        raise DSLReject('invalid model version')
    if 'observation_scope' in snapshot and snapshot['observation_scope']!='one actor, one decision; not a complete world ledger':
        raise DSLReject('invalid observation scope')
    if 'runtime_sha256' in snapshot:
        hashes=snapshot['runtime_sha256']
        if (not isinstance(hashes,dict) or set(hashes)!={'imperial','battle'}
                or any(not isinstance(x,str) or len(x)!=64 or any(c not in '0123456789abcdef' for c in x)
                       for x in hashes.values())):
            raise DSLReject('invalid runtime hashes')
    node=snapshot.get('observed_node',None)
    if node is not None and (not isinstance(node,dict) or set(node)!={'x','y','amount'}
                             or any(not number(node[k]) for k in ('x','y','amount')) or node['amount']<0):
        raise DSLReject('invalid observed node')
    return tick,tuple(legal)


def evaluate(program,snapshot,*,fuel=MAX_FUEL):
    """All output is tentative until the entire bounded program completes."""
    validate(program)
    tick,legal=observation(snapshot)
    snapshot_hash=hashlib.sha256(json.dumps(snapshot,sort_keys=True,separators=(',',':'),
                             ensure_ascii=False,allow_nan=False).encode('utf-8')).hexdigest()
    if not isinstance(fuel,int) or isinstance(fuel,bool) or not 1<=fuel<=MAX_FUEL:
        raise DSLReject('invalid global budget')
    remaining=fuel
    variables={}
    proposed=[]
    goals=[]
    visited={'Seq':0,'If':0,'Repeat':0}

    def charge():
        nonlocal remaining
        remaining-=1
        if remaining<0:raise DSLReject('global execution budget exceeded')

    def execute(node):
        charge();op=node['op']
        if op=='Seq':
            visited[op]+=1
            for child in node['steps']:execute(child)
        elif op=='Repeat':
            visited[op]+=1
            for _ in range(node['count']):execute(node['body'])
        elif op=='Read':
            field=node['field']
            if field=='observed_node.amount':
                value=(snapshot.get('observed_node') or {}).get('amount',UNKNOWN)
            else:value=snapshot.get(field,UNKNOWN)
            variables[node['into']]=value
        elif op=='If':
            visited[op]+=1;charge();pred=node['predicate']
            if pred['op']=='is_legal':test=pred['action'] in legal
            else:
                value=variables.get(pred['var'],UNKNOWN)
                if value is UNKNOWN:raise LookupError('unknown predicate')
                if not number(value):raise DSLReject('predicate type mismatch')
                test=value>=pred['value'] if pred['op']=='ge' else value<pred['value']
            execute(node['then'] if test else node['else'])
        elif op=='Propose':
            action=node['action']
            if action not in legal:raise DSLReject('proposed action not currently legal')
            if action not in proposed:proposed.append(action)
            if len(proposed)>MAX_OUTPUT:raise DSLReject('proposal cap exceeded')
        elif op=='Goal':
            goal={'metric':node['metric'],'operator':node['operator'],'expected':True,
                  'actor_uid':snapshot['actor_uid'],'seed':snapshot['seed'],'episode':snapshot['episode'],
                  'observation_hash':snapshot_hash,'knowledge_cutoff_tick':tick,
                  'deadline_tick':tick+node['horizon'],'probability':None}
            if goal not in goals:goals.append(goal)
            if len(goals)>MAX_OUTPUT:raise DSLReject('goal cap exceeded')

    try:
        execute(program)
    except LookupError:
        return {'version':VERSION,'observation_hash':snapshot_hash,'status':'unresolved','reason':'unknown predicate',
                'candidates':[],'goals':[],'executed':visited,'fuel_used':fuel-remaining}
    if not all(visited.values()):raise DSLReject('all three structures must execute before releasing output')
    if not proposed or not goals:raise DSLReject('candidate and measurable bounded goal required')
    return {'version':VERSION,'observation_hash':snapshot_hash,'status':'proposed','reason':'no execution authority',
            'candidates':proposed,'goals':goals,'executed':visited,'fuel_used':fuel-remaining}
