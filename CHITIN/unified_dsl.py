"""Versioned, bounded live proposal and energy forecast; no execution authority."""
from __future__ import annotations

import hashlib
import json
import dsl

VERSION='chitin.ooda.live-dsl.v2'
MAX_NODES=64
MAX_DEPTH=10
MAX_REPEAT=8
MAX_FUEL=128
MAX_BYTES=16384

PROGRAM={'op':'Seq','steps':[
    {'op':'Read','field':'energy','into':'energy'},
    {'op':'Read','field':'energy','into':'projected'},
    {'op':'Read','field':'observed_rate','into':'rate'},
    {'op':'Repeat','count':5,'body':{'op':'Add','into':'projected','from':'rate'}},
    {'op':'If','predicate':{'op':'lt','var':'projected','value':45.0},
     'then':{'op':'If','predicate':{'op':'is_legal','action':'RETREAT'},
             'then':{'op':'Propose','action':'RETREAT'},'else':{'op':'Propose','action':'MINE'}},
     'else':{'op':'Propose','action':'MINE'}},
    {'op':'Goal','metric':'actor_alive','operator':'status_equals','value':True,'horizon':5},
]}


def validate(program):
    try:
        encoded=json.dumps(program,ensure_ascii=False,allow_nan=False,separators=(',',':')).encode('utf-8')
    except (ValueError,TypeError,OverflowError,RecursionError) as exc:
        raise dsl.DSLReject('invalid program serialization') from exc
    if len(encoded)>MAX_BYTES: raise dsl.DSLReject('program size exceeded')
    count=0; found=set()
    def visit(node,depth,under_repeat=False):
        nonlocal count
        count+=1
        if count>MAX_NODES or depth>MAX_DEPTH or not isinstance(node,dict):
            raise dsl.DSLReject('AST bounds exceeded')
        op=node.get('op')
        if op=='Seq':
            dsl.exact(node,('op','steps'))
            if not isinstance(node['steps'],list) or not 1<=len(node['steps'])<=MAX_NODES:
                raise dsl.DSLReject('invalid sequence')
            found.add(op)
            for child in node['steps']:visit(child,depth+1,under_repeat)
        elif op=='Read':
            dsl.exact(node,('op','field','into'))
            if node['field'] not in ('tick','energy','health','observed_rate') or not dsl.identifier(node['into']):
                raise dsl.DSLReject('invalid field')
            if ((node['into']=='projected' and node['field']!='energy')
                    or (node['into']=='rate' and node['field']!='observed_rate')):
                raise dsl.DSLReject('invalid forecast input binding')
        elif op=='Add':
            dsl.exact(node,('op','into','from'))
            if not under_repeat or node['into']!='projected' or node['from']!='rate':
                raise dsl.DSLReject('invalid bounded accumulation')
        elif op=='Repeat':
            dsl.exact(node,('op','count','body'))
            if not isinstance(node['count'],int) or isinstance(node['count'],bool) or not 1<=node['count']<=MAX_REPEAT:
                raise dsl.DSLReject('invalid iteration bound')
            if node['body']!={'op':'Add','into':'projected','from':'rate'}:
                raise dsl.DSLReject('repeat requires one forecast update per tick')
            found.add(op);visit(node['body'],depth+1,True)
        elif op=='If':
            dsl.exact(node,('op','predicate','then','else'))
            pred=node['predicate']
            if not isinstance(pred,dict): raise dsl.DSLReject('invalid predicate')
            if pred.get('op')=='is_legal':
                dsl.exact(pred,('op','action'))
                if pred['action'] not in dsl.ACTIONS: raise dsl.DSLReject('invalid action')
            elif pred.get('op') in ('lt','ge'):
                dsl.exact(pred,('op','var','value'))
                if not dsl.identifier(pred['var']) or not dsl.number(pred['value']):
                    raise dsl.DSLReject('invalid comparison')
            else: raise dsl.DSLReject('unsupported predicate')
            found.add(op);visit(node['then'],depth+1,under_repeat);visit(node['else'],depth+1,under_repeat)
        elif op=='Propose':
            dsl.exact(node,('op','action'))
            if node['action'] not in dsl.ACTIONS: raise dsl.DSLReject('invalid action')
        elif op=='Goal':
            dsl.exact(node,('op','metric','operator','value','horizon'))
            n=node['horizon']
            if (node['metric']!='actor_alive' or node['operator']!='status_equals' or node['value'] is not True
                    or not isinstance(n,int) or isinstance(n,bool) or not 1<=n<=MAX_REPEAT):
                raise dsl.DSLReject('invalid bounded goal')
        else: raise dsl.DSLReject('unsupported operation')
    if not isinstance(program,dict) or program.get('op')!='Seq': raise dsl.DSLReject('root must be Seq')
    visit(program,1)
    if not {'Seq','If','Repeat'}<=found: raise dsl.DSLReject('missing control structure')


def evaluate(program,snapshot,observed_rate,*,fuel=MAX_FUEL):
    validate(program)
    tick,legal=dsl.observation(snapshot)
    snapshot_hash=hashlib.sha256(json.dumps(snapshot,sort_keys=True,separators=(',',':'),
                                ensure_ascii=False,allow_nan=False).encode('utf-8')).hexdigest()
    if not isinstance(fuel,int) or isinstance(fuel,bool) or not 1<=fuel<=MAX_FUEL:
        raise dsl.DSLReject('invalid global budget')
    if not dsl.number(observed_rate) or observed_rate<=0:
        return {'version':VERSION,'observation_hash':snapshot_hash,'status':'unresolved',
                'reason':'observed rate unknown or nonpositive','candidates':[],'goals':[],
                'executed':{'Seq':0,'If':0,'Repeat':0},'fuel_used':0}
    remaining=fuel; variables={}; candidates=[];goals=[]
    visited={'Seq':0,'If':0,'Repeat':0};updates=0;forecast_reads=0;rate_reads=0
    def charge():
        nonlocal remaining
        remaining-=1
        if remaining<0:raise dsl.DSLReject('global execution budget exceeded')
    def execute(node):
        nonlocal updates,forecast_reads,rate_reads
        charge();op=node['op']
        if op=='Seq':
            visited[op]+=1
            for child in node['steps']:execute(child)
        elif op=='Read':
            if node['into']=='projected':
                forecast_reads+=1
                if forecast_reads!=1 or updates:
                    raise dsl.DSLReject('forecast must be initialized once before the loop')
            if node['into']=='rate':
                rate_reads+=1
                if rate_reads!=1 or updates:
                    raise dsl.DSLReject('rate must be bound once before the loop')
            variables[node['into']]=observed_rate if node['field']=='observed_rate' else snapshot.get(node['field'],dsl.UNKNOWN)
        elif op=='Repeat':
            visited[op]+=1
            for _ in range(node['count']):execute(node['body'])
        elif op=='Add':
            left=variables.get(node['into'],dsl.UNKNOWN);right=variables.get(node['from'],dsl.UNKNOWN)
            if left is dsl.UNKNOWN or right is dsl.UNKNOWN:raise LookupError('unknown accumulation')
            result=left+right
            if not dsl.number(result):raise dsl.DSLReject('nonfinite accumulation')
            variables[node['into']]=result;updates+=1
        elif op=='If':
            visited[op]+=1;charge();pred=node['predicate']
            if pred['op']=='is_legal':test=pred['action'] in legal
            else:
                value=variables.get(pred['var'],dsl.UNKNOWN)
                if value is dsl.UNKNOWN:raise LookupError('unknown predicate')
                if not dsl.number(value):raise dsl.DSLReject('predicate type mismatch')
                test=value<pred['value'] if pred['op']=='lt' else value>=pred['value']
            execute(node['then'] if test else node['else'])
        elif op=='Propose':
            if node['action'] not in legal:raise dsl.DSLReject('action not legal')
            candidates.append(node['action'])
        elif op=='Goal':
            goals.append({'metric':node['metric'],'operator':node['operator'],'expected':True,
                'actor_uid':snapshot['actor_uid'],'seed':snapshot['seed'],'episode':snapshot['episode'],
                'observation_hash':snapshot_hash,'knowledge_cutoff_tick':tick,
                'deadline_tick':tick+node['horizon'],'probability':None})
    try:execute(program)
    except LookupError:
        return {'version':VERSION,'observation_hash':snapshot_hash,'status':'unresolved',
                'reason':'unknown input','candidates':[],'goals':[],
                'executed':visited,'fuel_used':fuel-remaining}
    if (not all(visited.values()) or visited['Repeat']!=1 or forecast_reads!=1 or rate_reads!=1
            or len(candidates)!=1 or len(goals)!=1 or updates<1
            or goals[0]['deadline_tick']!=tick+updates):
        raise dsl.DSLReject('forecast horizon or outputs do not match executed updates')
    projected=variables.get('projected',dsl.UNKNOWN)
    if projected is dsl.UNKNOWN or not dsl.number(projected): raise dsl.DSLReject('missing forecast')
    return {'version':VERSION,'observation_hash':snapshot_hash,'status':'proposed',
            'reason':'no external execution authority','candidates':candidates,'goals':goals,
            'executed':visited,'fuel_used':fuel-remaining,'forecast_horizon':updates,
            'predicted_energy':max(0.0,min(100.0,projected))}
