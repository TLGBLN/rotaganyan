import json, math, collections as C, pathlib, csv, re, sys
import numpy as np
from scipy.optimize import minimize
from scipy.special import expit
from datetime import date
from functools import lru_cache
import argparse,hashlib
ap=argparse.ArgumentParser();ap.add_argument('root');ap.add_argument('target');ap.add_argument('model');ap.add_argument('--train',action='store_true');ap.add_argument('--context',action='store_true');ap.add_argument('--audit-results');args=ap.parse_args()
assert not args.context, 'Fixed eligibility policy'
TARGET=date.fromisoformat(args.target).isoformat()
ROOT=pathlib.Path(args.root); OUT=ROOT/'rota-final-denetim'; OUT.mkdir(exist_ok=True)
def rows(n):
 with (ROOT/(n+'.ndjson')).open(encoding='utf-8-sig') as f:
  for l in f:
   if l.strip(): yield json.loads(l)
def day(s):return str(s or '')[:10]
def dt(s):return date.fromisoformat(s).toordinal()
def avg(x,d=0):return float(np.mean(x)) if len(x) else d
def med(x,d=0):return float(np.median(x)) if len(x) else d
def num(x,d=0):
 try:
  v=float(x);return v if math.isfinite(v) else d
 except:return d
def group(xs,key):
 o=C.defaultdict(list)
 for x in xs:o[key(x)].append(x)
 return o
def horse(a):return str(a['tjkAtId']) if a.get('tjkAtId') else 'name:'+a['name'].upper()
def jockey(a):return re.sub(r'\s+',' ',str(a.get('jockey') or '').strip().upper())
def seconds(x):
 try:
  a,b,c=str(x).split('.');return int(a)*60+int(b)+int(c)/100
 except:return None
D={x['id']:x for n in ['gecmis_gunler','hedef_gunler'] for x in rows(n)}
R={x['id']:x for n in ['gecmis_kosular','hedef_kosular'] for x in rows(n)}
A=group((x for n in ['gecmis_atlar','hedef_atlar'] for x in rows(n) if not x.get('scratched',False)),lambda x:x['raceId'])
S={x['raceId']:x for x in rows('gecmis_sonuclar')}
audit=C.Counter()
def recorded_day(value):
 if not value:return None
 try:return date.fromisoformat(str(value)[:10]).isoformat()
 except (ValueError,TypeError):return None

def same_day(value,race_date):return recorded_day(value)==race_date
raw_acc=list(rows('gecmis_accurace'))
acc_dates={a['id']:day(a['date']) for a in raw_acc}
timely_acc=[]
for a in raw_acc:
 if same_day(a.get('fetchedAt'),day(a['date'])):timely_acc.append(a)
 else:audit['acc_excluded']+=1
AR=group(timely_acc,lambda x:x['raceId'])
SP=group(rows('gecmis_splits'),lambda x:x['accuraceRaceId'])
# Read only historical files; do not access other uploads, old models or target results.
assert all(day(D[R[k]['raceDayId']]['date'])<TARGET for k in S)
assert all(day(x['date'])<TARGET for xs in AR.values() for x in xs)
# Validate network individually against split times and official checkpoint distances.
NET={}
for x in rows('gecmis_network'):
 race_date=acc_dates.get(x['accuraceRaceId'])
 if not race_date or not same_day(x.get('createdAt'),race_date):
  audit['network_excluded']+=1
  continue
 key=(x['accuraceRaceId'],int(x['horseNumber'])); cp=x.get('cp') or []
 try:
  p={int(c['cp']):(float(c['kumSureMs']),float(c['toplamGercek'])) for c in cp if c.get('kumSureMs') is not None and c.get('toplamGercek') is not None}
  NET[key]=(p,num(x.get('toplamMesafe')))
 except (ValueError,TypeError,KeyError):pass
G=group((x for n in ['gecmis_galop','hedef_galop'] for x in rows(n)),lambda x:x['runnerId'])
byday=group(R.values(),lambda r:day(D[r['raceDayId']]['date']))
print('loaded',len(R),sum(map(len,A.values())),len(S),len(NET),flush=True)
# Each performance is measured on its own date using references available from previous dates only.
refs=C.defaultdict(list); grefs=C.defaultdict(list); hist=C.defaultdict(list); rating={}; counts=C.Counter(); jhist=C.defaultdict(list); stats=C.Counter()
def ctx(r):
 return (r['breed'],r['surface'],D[r['raceDayId']]['hipodromSlug'],int(r['distance']))
def keys(c):
 b,s,h,L=c;return [(b,s,h,L),(b,s,'*',L),(b,s,'*',int(round(L/400)*400)),(b,s,'*',0)]
def refkey(c):return [(0,)+keys(c)[0],(1,)+keys(c)[1],(2,)+keys(c)[2],(3,)+keys(c)[3]]
@lru_cache(maxsize=None)
def baseline(c,i):
 for k in refkey(c)[:2]:
  v=refs[(k,i)]
  if len(v)>=8:return med(v)
 breed,surface,hip,L=c
 v=[]
 for dist in range(max(100,L-200),L+201,50):
  v.extend(refs[((1,breed,surface,'*',dist),i)])
 return med(v) if len(v)>=8 else None
def measure(r,ats,s):
 L=int(r['distance']); c=ctx(r); n=len(ats);
 if L<1000:return {},None
 akey={x['id']:x for x in ats}; an={int(x['no']):x for x in ats}; out={}
 for ar in AR.get(r['id'],[]):
  if int(ar['length'])!=L or ar['ground']!={'KUM':'K','CIM':'Ç','SENTETIK':'S'}.get(r['surface']) or day(ar['date'])!=day(D[r['raceDayId']]['date']):continue
  tmp={}
  for sp in SP.get(ar['id'],[]):
   no=int(sp['horseNumber']); t=num(sp.get('finishTimeReal')); a=an.get(no)
   if not a or sp.get('runnerId')!=a['id'] or not 9<=L*1000/max(t,1)<=22:continue
   try:p={int(x['checkpoint']):float(x['timeReal']) for x in sp['checkpoints']}
   except:continue
   if not all(k in p for k in [400,L-600,L-400,L]) or p[L]!=t or any(v<=u for u,v in zip([0]+[p[k] for k in sorted(p)],[p[k] for k in sorted(p)])):continue
   # Official segments for timing relative to leader; actual path for speed where consistent.
   ds={k:float(k) for k in p}; real=False
   ne=None # SADE7 v1.0 uses nominal distance; Network requires independent validation
   if ne:
    q,total=ne
    if all(k in q and abs(q[k][0]-p[k])<=100 for k in [400,L-600,L-400,L]) and .95*L<=total<=1.25*L and abs(q[L][1]-total)<=2 and 0<q[400][1]<q[L-400][1]<total and q[L-600][1]<q[L-400][1]:
     ds={k:q[k][1] for k in [400,L-600,L-400,L]};real=True
   v=[ds[L]/t*1000,ds[400]/p[400]*1000,(ds[L]-ds[L-400])/(t-p[L-400])*1000,(ds[L-400]-ds[400])/(p[L-400]-p[400])*1000]
   if not all(8<=x<=24 for x in v):continue
   tmp[no]={'v':v,'t400':p[400],'t600':p[L-600],'finish':t,'real':real}
  if len(tmp)>len(out):out=tmp
 if len(out)<max(4,math.ceil(n*.7)):return {},None
 lead400=min(x['t400'] for x in out.values()); lead600=min(x['t600'] for x in out.values()); win=min(x['finish'] for x in out.values())
 # Historical field early speed uses official distance; horse speed path measured separately.
 pace=400000/lead400; bpace=baseline(c,4); pp=(math.log(pace/bpace)*100) if bpace else None
 mm=[med([x['v'][i] for x in out.values()]) for i in range(4)]
 bas=[baseline(c,i) for i in range(4)]
 for no,x in out.items():
  x['speed']=[100*math.log(v/b) if b else None for v,b in zip(x['v'],bas)]
  x['relative']=[100*math.log(v/m) for v,m in zip(x['v'],mm)]
  x['gapgain']=((x['t600']-lead600)-(x['finish']-win))/1000
  x['pos']=(sum(y['t400']<x['t400'] for y in out.values()))/max(1,len(out)-1)
  x['pace']=pp
 stats['acc_races']+=1; stats['acc_horses']+=len(out);stats['real_horses']+=sum(x['real'] for x in out.values())
 return out,(c,mm+[pace])
def weighted(h,d,field,half=90,prior=2):
 sw=sv=0.
 for x in h:
  v=x.get(field)
  if v is not None:
   w=2**(-(d-x['d'])/half);sw+=w;sv+=w*v
 return sv/(sw+prior),sw
def gkey(r,g,m):
 sp=g.get('splits') or {};return (r['breed'],str(sp.get('pist') or g.get('surface') or '?').upper(),str(g.get('track') or '?').upper(),m)
@lru_cache(maxsize=None)
def galopref(k):
 v=grefs[k];return med(v) if len(v)>=20 else None
def galop(r,a,d,last):
 gs=[];seen=set(); refsout=[]
 for g in G.get(a['id'],[]):
  gd=day(g.get('date'))
  if not gd or gd>=date.fromordinal(d).isoformat() or (last and dt(gd)<=last):continue
  if d-dt(gd)>60:continue
  sp=g.get('splits') or {}; times={int(k):seconds(v) for k,v in sp.items() if str(k).isdigit() and v};times={k:t for k,t in times.items() if t and 9<=k/t<=22}
  if not times:continue
  key=(gd,tuple(sorted(times.items())),str(g.get('form')))
  if key in seen:continue
  seen.add(key);m=max(times);v=m/times[m];k=gkey(r,g,m); refsout.append((k,v))
  ref=galopref(k); z=100*math.log(v/ref) if ref else None
  l=None
  if 400 in times:
   k4=gkey(r,g,400);v4=400/times[400]
   if m!=400:refsout.append((k4,v4))
   ref4=galopref(k4)
   if ref4:l=100*math.log(v4/ref4)
  gs.append((dt(gd),z,l,str(g.get('form') or '')))
 gs.sort(reverse=True,key=lambda x:x[0]);gs=gs[:4]
 return [avg([x[1] for x in gs if x[1] is not None]),avg([x[2] for x in gs if x[2] is not None]),math.log1p(len(gs)),float(bool(gs)),float(sum(x[3] in ('R','ÇR','HR') for x in gs)/max(1,len(gs)))],refsout,(sum(x[1] is not None for x in gs),sum(x[2] is not None for x in gs),sum(x[3] in ('R','ÇR','HR','HÇ','Ç') for x in gs))
names=['rating','rating_uncertainty','recent_form','surface_residual','track_residual','distance_residual','absolute_speed','early_speed','late_speed','late_gap_gain','front_position','pace_carry','pace_closing','jockey_30d','weight_rel','gate_rel','rest_log','unraced','recent_galop','galop_last400','galop_count','galop_present','galop_easy','galop_newhorse','newhorse_galop400','speed_available','context_count','distance_change','equipment_change','pressure_early','pressure_late','pressure_gain']
def context_capacity(h,d,s,hip,L):

 general=[]
 specific=[]

 for x in h:

  v=x.get('class_perf')

  if v is None:
   continue

  w=2**(-(d-x['d'])/90)
  general.append((v,w))

  if x['s']!=s:
   continue

  if abs(x['L']-L)>200:
   continue

  if x['hip']!=hip:
   w*=0.5

  specific.append((v,w))

 if not general or not specific:
  return 0.0

 base=sum(v*w for v,w in general)/sum(
  w for v,w in general
 )

 return sum(
  (v-base)*w for v,w in specific
 )/(sum(w for v,w in specific)+2)

import unicodedata

def norm_ground(v):

 v=str(v or '').lower().replace('\u0131','i')

 return ''.join(
  c for c in unicodedata.normalize('NFKD',v)
  if not unicodedata.combining(c)
 ).strip()

def ground_state(r):

 surface=norm_ground(r['surface'])

 labels={
  'kum':'kum',
  'cim':'cim',
  'sentetik':'sentetik'
 }

 label=labels.get(surface)

 valid={
  'normal','nemli','islak','sulu',
  'yumusak','biraz yumusak',
  'cok yumusak','agir',
  'biraz agir','cok agir'
 }

 conditions=D[r['raceDayId']].get(
  'surfaceConditions'
 ) or []

 for c in conditions:

  if norm_ground(c.get('label'))!=label:
   continue

  detail=norm_ground(c.get('detail'))
  detail=re.sub(r'[0-9.,]+','',detail).strip()

  if detail in valid:
   return detail

 return None

def ground_capacity(h,d,s,state):

 if state is None:
  return 0.0

 matched=[]
 other=[]

 for x in h:

  if x['s']!=s:
   continue

  v=x.get('class_perf')
  g=x.get('ground_state')

  if v is None or g is None:
   continue

  w=2**(-(d-x['d'])/90)

  if g==state:
   matched.append((v,w))
  else:
   other.append((v,w))

 if not matched or not other:
  return 0.0

 wm=sum(w for v,w in matched)
 wo=sum(w for v,w in other)

 a=sum(v*w for v,w in matched)/wm
 b=sum(v*w for v,w in other)/wo

 support=wm*wo/(wm+wo)

 return (a-b)*support/(support+2)

def valid_weight(a):

 w=num(a.get('weight'),0)

 return w if 40<=w<=75 else None

def field_weight(ats):

 ws=[valid_weight(a) for a in ats]

 if not ws or any(w is None for w in ws):
  return None

 return sum(ws)/len(ws)

def weight_change(a,h,wm):

 if not h or not a.get('tjkAtId'):
  return 0.0,0.0

 current=valid_weight(a)
 previous=h[-1].get('weight_kg')
 previous_rel=h[-1].get('weight_relative')

 if current is None or previous is None:
  return 0.0,0.0

 absolute=current-previous

 relative=(
  (current-wm)-previous_rel
  if wm is not None and previous_rel is not None
  else 0.0
 )

 return absolute,relative

def equipment_set(v):

 if not isinstance(v,str) or not v.strip():
  return None

 valid={
  'KG','K','DB','SK','SKG',
  'GKR','\u00d6G','SGKR','YP','BB'
 }

 codes={
  x.strip().upper()
  for x in v.split(',')
  if x.strip()
 }

 return codes if codes and codes<=valid else None

def equipment_features(a,h):

 if not h or not a.get('tjkAtId'):
  return (0,0,0,0)

 before=equipment_set(h[-1].get('gear'))
 after=equipment_set(a.get('equipment'))

 if before is None or after is None:
  return (0,0,0,0)

 added=after-before
 removed=before-after

 return (
  1,
  int(bool(added or removed)),
  int(bool(added) and not removed),
  int(bool(removed) and not added)
 )

def pair_profile(a,h,d):

 j=jockey(a)

 if not j or not a.get('tjkAtId'):
  return 0.0,0,0

 same=[]
 other=[]

 for x in h:

  v=x.get('pair_resid')
  old_j=x.get('jockey_name')

  if v is None or not old_j:
   continue

  age=d-x['d']

  if age<=0:
   continue

  w=2**(-age/90)

  if old_j==j:
   same.append((v,w))
  else:
   other.append((v,w))

 if not same:
  return 0.0,0,len(other)

 def estimate(rows):
  return sum(
   v*w for v,w in rows
  )/(sum(w for v,w in rows)+3)

 value=estimate(same)-estimate(other)

 return value,len(same),len(other)

def contextual(h,d,field,L,hip,state,half=90,prior=2):
 sw=sv=0.
 for t in h:
  v=t.get(field)
  if v is None:continue
  w=2**(-(d-t['d'])/half-abs(t['L']-L)/400)
  if t['hip']!=hip:w*=.75
  if state is not None and t.get('ground_state') is not None and t['ground_state']!=state:w*=.5
  sw+=w;sv+=w*v
 return sv/(sw+prior),sw

def eligible_history(h,s,L,state):
 same=[t for t in h if t['s']==s]
 near=[t for t in same if abs(t['L']-L)<=200]
 if state is not None:
  match=[t for t in near if t.get('ground_state')==state]
  unknown=[t for t in near if t.get('ground_state') is None]
  near=match or unknown or near
 return same,near

def filtered_rating(h):
 return sum(1.8*t['resid']/math.sqrt(1+i/5) for i,t in enumerate(h))

def features(r,ats,d):
 c=ctx(r); b,s,hip,L=c; n=len(ats); wm=avg([num(a.get('weight'),55) for a in ats]); ans=[]; details=[]; gr=[]; class_values=[]; context_values=[]; ground_values=[]; weight_values=[]; gear_values=[]; pair_values=[]
 pair_counts=[]
 weight_field=field_weight(ats)
 for a in ats:
  h=hist[horse(a)]; hs,near=eligible_history(h,s,L,ground_state(r)); track=[x for x in near if x['hip']==hip]; cap=h; base=rating.get(horse(a),0.);last=h[-1]['d'] if h else None
  form,_=weighted(cap[-3:],d,'resid',45,1); surf,_=weighted(hs,d,'resid',100,3); tr,_=weighted(track,d,'resid',120,4); dist,_=weighted(near,d,'resid',100,3)
  # Context deviations are differences from broad residual, avoiding duplicating baseline ability.
  broader,_=weighted(h,d,'resid',120,3)
  speed,ss=weighted(near,d,'speed',100,2); early,es=weighted(near,d,'early',90,2); late,ls=weighted(near,d,'late',90,2); gain,_=weighted(near,d,'gain',90,2); pos,_=weighted(near,d,'front',90,2)
  carry,_=weighted([x for x in near if x.get('pace',0) is not None and x['pace']>0 and x.get('front',0) is not None and x['front']>0.2],d,'late_rel',90,2)
  closing,_=weighted([x for x in near if x.get('pace',0) is not None and x['pace']>0 and x.get('front',0) is not None and x['front']<0],d,'gain',90,2)
  if args.context:
   st=ground_state(r)
   speed,ss=contextual(near,d,'speed',L,hip,st,100)
   early,es=contextual(near,d,'early',L,hip,st)
   late,ls=contextual(near,d,'late',L,hip,st)
   gain,_=contextual(near,d,'gain',L,hip,st)
   carry,_=contextual([x for x in near if x.get('pace') is not None and x['pace']>0 and x.get('front',0) is not None and x['front']>0.2],d,'late_rel',L,hip,st)
   closing,_=contextual([x for x in near if x.get('pace') is not None and x['pace']>0 and x.get('front',0) is not None and x['front']<0],d,'gain',L,hip,st)
  j=jhist[jockey(a)]; jj=[x for t,x in j if 0<d-t<=30]; j30=sum(jj)/(len(jj)+15)
  ga,rr,gv=galop(r,a,d,last);gr+=rr
  rest=d-last if last else 0; gate=num(a.get('startNo'),0); gear=float(bool(h and a.get('equipment')!=h[-1]['gear'] and a.get('equipment') is not None and h[-1]['gear'] is not None))
  v=[base,1/math.sqrt(1+counts[horse(a)]),form,surf-broader,tr-surf,dist-surf,speed,early,late,gain,pos,carry,closing,j30,num(a.get('weight'),wm)-wm,((gate-1)/max(1,n-1)-.5) if gate>0 else 0,math.log1p(rest),float(not h),*ga,ga[0]*float(not h),ga[1]*float(not h),float(ss>0),math.log1p(len(near)),(L-h[-1]['L'])/400 if h else 0,gear]
  cp,_=weighted(cap[-3:],d,'class_perf',45,1)
  class_values.append(cp)

  pair_value,pair_n,other_n=pair_profile(a,h,d)

  pair_values.append(pair_value)
  pair_counts.append((pair_n,other_n))
  gear_values.append(
   equipment_features(a,h)
  )
  weight_values.append(
   weight_change(a,h,weight_field)
  )
  ground_values.append(
   ground_capacity(
    h,d,s,ground_state(r)
   )
  )
  context_values.append(
   context_capacity(h,d,s,hip,L)
  )
  ans.append(v);details.append({'history':len(h),'same_surface':len(hs),'near_history':len(near),'capacity_history':len(cap),'capacity_fallback':False,'last_race':date.fromordinal(last).isoformat() if last else None,'early_history':sum(x.get('early') is not None for x in near),'late_history':sum(x.get('late') is not None for x in near),'recent_galop':int(round(math.expm1(ga[2]))),'early':early,'late':late,'gain':gain,'front':pos,'rating':base,'pace_carry':carry,'pace_closing':closing})
  # Validity metadata does not alter V3 features.
  has=lambda seq,f:any(t.get(f) is not None for t in seq)
  m=np.zeros(43,dtype=bool)
  m[[0,2,35]]=bool(cap)
  m[3]=bool(hs);m[4]=bool(track);m[5]=bool(near)
  m[6]=ss>0;m[7]=es>0;m[8]=ls>0;m[9]=has(near,'gain');m[10]=has(near,'front')
  m[11]=has([t for t in near if t.get('pace') is not None and t['pace']>0 and t.get('front') is not None and t['front']>0.2],'late_rel')
  m[12]=has([t for t in near if t.get('pace') is not None and t['pace']>0 and t.get('front') is not None and t['front']<0],'gain')
  m[13]=bool(jj);m[14]=valid_weight(a) is not None and weight_field is not None
  m[15]=gate>0;m[16]=bool(h);m[18]=gv[0]>0;m[19]=gv[1]>0
  m[22]=gv[2]>0 and gv[2]==details[-1]['recent_galop']
  m[27]=bool(h);m[29:32]=m[[7,8,9]];m[32:35]=m[[10,8,9]]
  m[36]=has([t for t in hs if abs(t['L']-L)<=200],'class_perf')
  st=ground_state(r);gh=[t for t in hs if t.get('class_perf') is not None and t.get('ground_state') is not None]
  m[37]=st is not None and any(t['ground_state']==st for t in gh) and any(t['ground_state']!=st for t in gh)
  m[38]=bool(h and a.get('tjkAtId') and valid_weight(a) is not None and h[-1].get('weight_kg') is not None)
  m[39]=m[38] and weight_field is not None and h[-1].get('weight_relative') is not None
  m[[28,40,41]]=bool(gear_values[-1][0]);m[42]=pair_n>0 and other_n>0
  details[-1]['valid43']=m.tolist();details[-1]['galop_valid_n']=max(gv[:2])
 X=np.asarray(ans,float); earlys=sorted(X[:,7],reverse=True);pressure=earlys[1] if n>=2 else 0
 X=np.column_stack((X,X[:,7]*pressure,X[:,8]*pressure,X[:,9]*pressure))
 assert X.shape[1]==len(names)
 X=np.column_stack((
  X,class_values,context_values,
  ground_values,weight_values,gear_values
 ))
 X=np.column_stack((X,pair_values))

 for detail,(pn,on) in zip(details,pair_counts):
  detail['pair_n']=pn
  detail['other_jockey_n']=on

 return X,details,gr,pressure
records=[]; targets=[]; SUPPORT={}
for dd,rs in sorted(byday.items()):
 if dd<'2026-07-01':continue
 if dd>TARGET:raise ValueError('Future program row')
 d=dt(dd); updates=[]; refsnew=[]; grnew=[]; baseline.cache_clear();galopref.cache_clear()
 if dd.endswith("-01"):print("day",dd,flush=True)
 for r in sorted(rs,key=lambda r:(r['raceDayId'],r['raceNo'])):
  ats=sorted(A.get(r['id'],[]),key=lambda a:a['no']);n=len(ats)
  if n<2:continue
  X,det,gr,pressure=features(r,ats,d);grnew+=gr
  if dd==TARGET:targets.append((r,ats,X,det,pressure));SUPPORT[r['id']]=det;continue
  s=S.get(r['id']);
  if not s:continue
  win=s.get('winnerNos') or [];order=[int(i) for i in (s.get('actualOrder') or [])];ns=[int(a['no']) for a in ats];
  if len(win)!=1 or int(win[0]) not in ns or not order or int(win[0])!=order[0] or n<4:continue
  if dd>='2026-08-01':
   records.append((dd,r['id'],X,ns.index(int(win[0]))))
   SUPPORT[r['id']]=det
  if not same_day(s.get('enteredAt'),dd):
   audit['result_updates_excluded']+=1
   continue
  obs,rr=measure(r,ats,s)
  if rr:refsnew.append(rr)
  # Updating a relative ability via pairwise results versus prior opponents. Nonfinishers do not update.
  known=[a for a in ats if int(a['no']) in order];
  if len(known)<2:continue
  pos={no:i for i,no in enumerate(order)}; old=np.array([rating.get(horse(a),0.) for a in known]);
  for i,a in enumerate(known):
   no=int(a['no']); actual=np.array([float(pos[no]<pos[int(b['no'])]) for b in known]); mask=np.arange(len(known))!=i
   expect=expit(old[i]-old); resid=avg((actual-expect)[mask]); k=horse(a); m=obs.get(no); c=ctx(r)
   event={'d':d,'s':c[1],'hip':c[2],'L':c[3],'resid':resid,'gear':a.get('equipment'),'speed':None,'early':None,'late':None,'gain':None,'front':None,'late_rel':None,'pace':None}
   opponents=old[mask]
   target=(float(actual[mask].sum())+.5)/len(known)
   lo=float(opponents.min())-12
   hi=float(opponents.max())+12

   for _ in range(26):
    mid=(lo+hi)/2
    if float(expit(mid-opponents).mean())<target:
     lo=mid
    else:
     hi=mid

   event['class_perf']=(lo+hi)/2

   event['ground_state']=ground_state(r)

   jname=jockey(a)

   previous_form,_=weighted(
    hist[k][-3:],d,'resid',45,1
   )

   previous_jockey=[
    value for t,value in jhist[jname]
    if 0<d-t<=30
   ]

   jockey_form=sum(previous_jockey)/(
    len(previous_jockey)+15
   )

   event['jockey_name']=jname

   event['pair_resid']=(
    resid-previous_form-jockey_form
    if jname and a.get('tjkAtId')
    else None
   )

   wk=valid_weight(a)
   wf=field_weight(ats)

   event['weight_kg']=wk
   event['weight_relative']=(
    wk-wf
    if wk is not None and wf is not None
    else None
   )

   if m:
    event.update(speed=m['speed'][0],early=m['speed'][1],late=m['speed'][2],gain=m['gapgain'],front=.5-m['pos'],late_rel=m['relative'][2],pace=m['pace'])
   updates.append((k,resid,event,jockey(a)))
 for k,resid,event,j in updates:
  # Rate updates decay with sample count, but cap early volatility.
  rating[k]=rating.get(k,0.)+1.8*resid/math.sqrt(1+counts[k]/5);counts[k]+=1;hist[k].append(event)
  if j:jhist[j].append((d,resid))
 for c,vs in refsnew:
  for k in refkey(c):
   for i,v in enumerate(vs):refs[(k,i)].append(v)
 for k,v in grnew:grefs[k].append(v)
print('records',len(records),'targets',len(targets),'stats',stats,flush=True)
# Fixed model: race conditional logistic, L2 penalty, within-race centering and training-only scaling.
def fit(rec,bounds=None):
 X=np.concatenate([x-x.mean(axis=0) for _,_,x,_ in rec]);sd=np.sqrt(np.mean(X**2,axis=0));sd=np.where(sd<1e-9,1,sd);X=X/sd; ends=np.cumsum([len(x) for _,_,x,_ in rec]);starts=np.r_[0,ends[:-1]]; yi=starts+np.array([i for _,_,_,i in rec]);n=len(rec)
 def obj(w):
  z=X@w; mx=np.maximum.reduceat(z,starts); zz=np.exp(z-np.repeat(mx,ends-starts)); sums=np.add.reduceat(zz,starts);p=zz/np.repeat(sums,ends-starts);loss=np.sum(mx+np.log(sums)-z[yi])/n+.015/2*(w@w);p[yi]-=1;return loss,X.T@p/n+.015*w
 sol=minimize(obj,np.zeros(X.shape[1]),jac=True,method='L-BFGS-B',bounds=bounds,options={'maxiter':250,'ftol':1e-12,'gtol':1e-8});print('fit',len(rec),sol.success,sol.fun,np.max(abs(sol.jac)),flush=True);return sol.x/sd

def pred(x,w):
 z=x@w;p=np.exp(z-z.max());return p/p.sum()
def score(rec,w):
 ranks=[];ll=[]
 for _,_,x,y in rec:
  p=pred(x,w);ranks.append(int(np.flatnonzero(np.argsort(-p,kind='stable')==y)[0])+1);ll.append(-math.log(p[y]))
 return {'n':len(ranks),'top1':sum(r<=1 for r in ranks),'top3':sum(r<=3 for r in ranks),'top4':sum(r<=4 for r in ranks),'logloss':avg(ll)}

forecast=json.loads((OUT/'ortak-tempo-tahminleri-zaman-kontrollu.json').read_text(encoding='utf8'))['forecasts']
def augment(x,rid):
 f=forecast.get(rid)
 if f and f.get('date')!=day(D[R[rid]['raceDayId']]['date']):raise ValueError('Tempo date mismatch')
 if not f:return np.column_stack([x,np.zeros((len(x),3))])
 p=f['pace']
 return np.column_stack([x,p*x[:,10],p*x[:,8],p*x[:,9]])













from itertools import product
from collections import defaultdict

def base(x,k):

 z=np.column_stack((
  augment(x[:,:32],k),
  x[:,32:37]
 ))

 z[:,28]=x[:,38]

 z=np.column_stack((
  z,x[:,39:41],x[:,41]
 ))

 assert z.shape[1]==43

 return z

def dataset(rec):
 return [(d,k,base(x,k),y) for d,k,x,y in rec]

# 10 independent outputs, not a sum of frozen V3 coefficients.
from datetime import datetime
from scipy.special import logsumexp
F=names+['forecast_pace_front','forecast_pace_late','forecast_pace_gain','class_capacity','context_capacity','ground_capacity','weight_change','relative_weight_change','equipment_added','equipment_removed','horse_jockey_fit']
GROUPS={'Kapasite':[0,2,35], 'Accurace':[6,7,8,9,11,12], 'Tempo_stil':[10,29,30,31,32,33,34], 'Pist_mesafe':[3,4,5,27,36,37], 'Jokey':[13,42], 'Kilo':[14,38,39], 'Galop':[18,19,22], 'Taki':[28,40,41], 'Kulvar':[15], 'Dinlenme':[16]}
OMIT=[1,17,20,21,23,24,25,26] # availability/counts and duplicate debut-gallop terms are not direct scores
assert sorted(sum(GROUPS.values(),[])+OMIT)==list(range(43))
THRESHOLD=.85 # prespecified absolute correlation for complete-link grouping
DEST=OUT/('sade7-'+datetime.now().strftime('%Y%m%d-%H%M%S-%f'));DEST.mkdir()
def save_report(name,rr):
 if not rr:return
 with (DEST/name).open('w',encoding='utf-8-sig',newline='') as f:
  wr=csv.DictWriter(f,fieldnames=list(rr[0]),delimiter=';');wr.writeheader();wr.writerows(rr)
def rank(z,y):return int(np.flatnonzero(np.argsort(-z,kind='stable')==y)[0])+1

def mask(k,x):
 m=np.array([t['valid43'] for t in SUPPORT[k]],bool)
 assert m.shape==x.shape
 if k not in forecast:m[:,32:35]=False
 return m

def center_valid(x,m):
 n=m.sum(axis=0);mean=np.divide(np.where(m,x,0.).sum(axis=0),n,out=np.zeros(x.shape[1]),where=n>0)
 return np.where(m,x-mean,0.)

def prepare(rec):
 return [(d,k,center_valid(x,mask(k,x)),mask(k,x),y) for d,k,x,y in rec]

def clusters(corr,ix):
 # Complete link: all members must agree with the orientation of the proposed cluster.
 out=[]
 for i in sorted(ix):
  done=False
  for g in out:
   sign=1 if corr[i,g[0][0]]>=0 else -1
   if all(sign*sj*corr[i,j]>=THRESHOLD for j,sj in g):
    g.append((i,sign));done=True;break
  if not done:out.append([(i,1)])
 return out

def compact(v,m,sd,groups):
 cols=[]
 for g in groups:
  ix=[i for i,s in g];sg=np.array([s for i,s in g]);ok=m[:,ix];n=ok.sum(axis=1)
  cols.append(np.divide((v[:,ix]/sd[ix]*sg).sum(axis=1),n,out=np.zeros(len(v)),where=n>0))
 return np.column_stack(cols)

def learn_groups(tr,period,cluster_rows):
 V=np.concatenate([v for d,k,v,m,y in tr]);M=np.concatenate([m for d,k,v,m,y in tr]);n=M.sum(axis=0)
 sd=np.sqrt(np.divide((V**2).sum(axis=0),n,out=np.zeros(43),where=n>0));sd=np.where(sd<1e-8,1.,sd)
 corr=np.eye(43)
 for i in range(43):
  for j in range(i):
   ok=M[:,i]&M[:,j]
   if ok.sum()<50:continue
   a,b=V[ok,i],V[ok,j]
   if a.std()>1e-9 and b.std()>1e-9:corr[i,j]=corr[j,i]=np.corrcoef(a,b)[0,1]
 specs=[]
 for name,ix in GROUPS.items():
  g=clusters(corr,ix)
  rec=[(d,k,compact(v,m,sd,g),y) for d,k,v,m,y in tr]
  w=fit(rec)
  for j,cc in enumerate(g):
   cluster_rows.append({'donem':period,'grup':name,'bilesen':j+1,'ozellikler':' + '.join(('+' if s>0 else '-')+F[i] for i,s in cc),'katsayi':float(w[j]),'egitim_kosu':len(tr)})
  specs.append((name,g,w))
 return sd,specs

def transform(rec,sd,specs,reliable):
 out=[]
 for d,k,v,m,y in rec:
  z=np.column_stack([compact(v,m,sd,g)@w for name,g,w in specs])
  # Each group is one output. No experience/availability bonus.
  if reliable:
   t=SUPPORT[k];n=np.array([a['history'] for a in t],float);g=np.array([a['galop_valid_n'] for a in t],float)
   z[:,0]*=n/(n+2.) # only damp the evidence towards neutral
   z[:,6]*=g/(g+2.)
  assert z.shape==(len(v),10) and np.isfinite(z).all()
  out.append((d,k,z,y))
 return out

def day_bootstrap(rec,old,new):
 by=C.defaultdict(list)
 for (d,_,_,_),a,b in zip(rec,old,new):by[d].append((int(b[0]<=4)-int(a[0]<=4),b[1]-a[1]))
 blocks=np.array([[len(v),sum(t[0] for t in v),sum(t[1] for t in v)] for v in by.values()]);rng=np.random.default_rng(20261202)
 draws=blocks[rng.integers(0,len(blocks),size=(2000,len(blocks)))].sum(axis=1)
 return np.quantile(draws[:,1:]/draws[:,:1],[.025,.975],axis=0)

# Prespecified order, no tuning on the test month.
ORDER=['Accurace','Pist_mesafe','Jokey','Tempo_stil','Galop','Kilo','Kapasite','Taki','Kulvar','Dinlenme']
assert set(ORDER)==set(GROUPS)
summary=[];detail=[];coef=[];cluster_rows=[];corr_rows=[];drop_rows=[]
def subset(rec,ix):return [(d,k,x[:,ix],y) for d,k,x,y in rec]
def evaluate(rec,w):
 return [(rank(x@w,y),float(logsumexp(x@w)-(x@w)[y])) for d,k,x,y in rec]
def metrics(rr):
 return [sum(r<=j for r,l in rr) for j in (1,3,4)]+[avg([l for r,l in rr])]
def deltas(va,old,rr):
 q=day_bootstrap(va,old,rr);a=metrics(old);b=metrics(rr)
 return dict(top1_fark=b[0]-a[0],top3_fark=b[1]-a[1],top4_fark=b[2]-a[2],ll_fark=round(b[3]-a[3],8),top4_kurtarilan=sum(x[0]>4>=y[0] for x,y in zip(old,rr)),top4_kaybedilen=sum(y[0]>4>=x[0] for x,y in zip(old,rr)),top4_ci_alt=round(100*q[0,0],4),top4_ci_ust=round(100*q[1,0],4),ll_ci_alt=round(q[0,1],8),ll_ci_ust=round(q[1,1],8))

ACTIVE=['Kapasite','Accurace','Tempo_stil','Jokey','Galop','Kulvar','Dinlenme']; IX=[list(GROUPS).index(n) for n in ACTIVE]
def fit7(tr,period):
 # All seven groups fitted jointly in a single likelihood, rather than separate
 # winner models followed by another calibration. Correlations are train-only.
 raw=prepare(tr)
 cl=[];sd,specs=learn_groups(raw,period,[])
 selected=[(name,g) for name,g,w in specs if name in ACTIVE]
 joint=[];bounds=[]
 for name,g in selected:
  for cluster in g:
   speed=[sign for ix,sign in cluster if ix==6]
   bounds.append((0.,None) if speed and speed[0]==1 else ((None,0.) if speed else (None,None)))
 for d,k,v,m,y in raw:
  x=np.column_stack([compact(v,m,sd,g) for name,g in selected]);joint.append((d,k,x,y))
 coef=fit(joint,bounds=bounds);new=[];at=0
 for name,g,w in specs:
  if name in ACTIVE:
   w=coef[at:at+len(g)];at+=len(g)
   for j,cc in enumerate(g):cl.append({'donem':period,'grup':name,'bilesen':j+1,'ozellikler':' + '.join(('+' if sign>0 else '-')+F[i] for i,sign in cc),'katsayi':float(w[j]),'egitim_kosu':len(tr)})
  else:w=np.zeros(len(g))
  new.append((name,g,w))
 assert at==len(coef)
 return sd,new,np.ones(7),tr,tr,cl
def get7(rec,sd,specs):return subset(transform(prepare(rec),sd,specs,False),IX)
def stat(rr):
 a=metrics(rr);return dict(n=len(rr),top1=a[0],top3=a[1],top4=a[2],logloss=a[3])
def extra(rec):return [center_valid(x,mask(k,x))[:,32:35] for d,k,x,y in rec]
def fit_tempo(rec,sd,specs,w):
 t=get7(rec,sd,specs);e=extra(rec);ids=[i for i,(_,k,_,_) in enumerate(rec) if k in forecast and np.any(e[i])]
 if len(ids)<30:return np.zeros(3),len(ids)
 scale=np.sqrt(np.mean(np.concatenate([e[i] for i in ids])**2,axis=0));scale=np.where(scale<1e-8,1.,scale)
 def obj(b):
  v=0.;g=np.zeros(3)
  for i in ids:
   x=t[i][2];y=t[i][3];a=e[i]/scale;z=x@w+a@b;p=np.exp(z-logsumexp(z));v+=logsumexp(z)-z[y];p[y]-=1;g+=a.T@p
  return v/len(ids)+.025*(b@b),g/len(ids)+.05*b
 opt=minimize(obj,np.zeros(3),jac=True,method='L-BFGS-B');assert opt.success
 return opt.x/scale,len(ids)
def eval_tempo(rec,sd,specs,w,b):return [(rank(z,y),float(logsumexp(z)-z[y])) for (_,_,x,y),e in zip(get7(rec,sd,specs),extra(rec)) for z in [x@w+e@b]]
def historical_diagnostics(period,rec,sd,specs,w):
 legs={}; bank=[]; rca=[]; by=C.defaultdict(list)
 for d,k,z,y in get7(rec,sd,specs):
  cc=z*w;l=cc.sum(axis=1);p=np.exp(l-logsumexp(l));o=np.argsort(-p,kind='stable');i,j=o[:2];pg=int(sum(cc[i]-cc[j]>.05));gap=float(p[i]/p[j]-1);flag=bool(p[i]>=.45 and gap>=.15 and pg>=2);rk=int(np.flatnonzero(o==y)[0])+1
  legs[k]=(p[o],rk,flag);by[R[k]['raceDayId']].append(k)
  bank.append(dict(donem=period,raceId=k,rank=rk,p=float(p[i]),relative=gap,positive_groups=pg,candidate=int(flag),correct=int(flag and rk==1)))
  if rk>4:
   ats=sorted(A[k],key=lambda a:a['no']);rca.append(dict(donem=period,raceId=k,kazanan=ats[y]['name'],sira=rk,karsilastirma=ats[o[3]]['name'],**{n:float(v) for n,v in zip(ACTIVE,cc[y]-cc[o[3]])}))
 windows=[]
 for dayid,ks in by.items():
  ks.sort(key=lambda k:int(R[k]['raceNo']));allnos=sorted(int(r['raceNo']) for r in byday[day(D[dayid]['date'])] if r['raceDayId']==dayid)
  if len(allnos)<6:continue
  # Research windows only: first and last six scheduled races, not official ticket identifiers.
  for start in sorted(set([allnos[0],allnos[-6]])):
   ids=[k for k in ks if start<=int(R[k]['raceNo'])<start+6]
   if len(ids)!=6 or [int(R[k]['raceNo']) for k in ids]!=list(range(start,start+6)):continue
   aa=[legs[k] for k in ids];forced=[a[2] for a in aa]
   if not any(forced):
    for cap in [480,960,2400]:windows.append(dict(donem=period,dayId=dayid,start=start,cap=cap,status='NO_CANDIDATE',columns=0,hit_legs=0,complete=0))
    continue
   lower=[1 if f else 2 for f in forced]
   for cap in [480,960,2400]:
    dp={1:(0.,())}
    for (p,rk,flag),low in zip(aa,lower):
     cum=np.cumsum(p);nxt={}
     for cols,(val,wd) in dp.items():
      for n in ([1] if flag else range(low,len(p)+1)):
       if cols*n>cap:break
       v=val+math.log(max(float(cum[n-1]),1e-300));old=nxt.get(cols*n)
       if old is None or v>old[0]:nxt[cols*n]=(v,wd+(n,))
     dp=nxt
    if not dp:
     windows.append(dict(donem=period,dayId=dayid,start=start,cap=cap,status='INFEASIBLE',columns=0,hit_legs=0,complete=0));continue
    cols,(v,widths)=max(dp.items(),key=lambda a:(a[1][0],-a[0]));assert math.prod(widths)==cols<=cap and all(w>=l for w,l in zip(widths,lower)) and [w==1 for w in widths]==forced
    lower=list(widths);hits=sum(rk<=n for (_,rk,_),n in zip(aa,widths))
    windows.append(dict(donem=period,dayId=dayid,start=start,cap=cap,status='SIMULATED',columns=cols,hit_legs=hits,complete=int(hits==6)))
 save_report('banko-'+period+'.csv',bank);save_report('rca-'+period+'.csv',rca);save_report('dagilim-'+period+'.csv',windows)
 print('BANKO_RESEARCH',period,sum(x['candidate'] for x in bank),sum(x['correct'] for x in bank),flush=True)
 for cap in [480,960,2400]:
  z=[x for x in windows if x['cap']==cap];a=[x for x in z if x['status']=='SIMULATED'];print('WINDOW_RESEARCH',period,cap,len(z),len(a),sum(x['complete'] for x in a),flush=True)

if args.train:
 tr=dataset(records);report=[];ranks=[]
 for period,start,end in [('Ekim','2026-10-01','2026-11-01'),('Kasim','2026-11-01',TARGET)]:
  train=[t for t in tr if t[0]<start];test=[t for t in tr if start<=t[0]<end]
  if not train or not test:continue
  sd,specs,w,first,second,cl=fit7(train,period);rr=evaluate(get7(test,sd,specs),w);beta,n=np.zeros(3),sum(k in forecast for _,k,_,_ in second)
  for name,ev in [('JOINT7',rr)]:
   report.append(dict(donem=period,context=args.context,model=name,**stat(ev),tempo_train_n=n,tempo_test_n=sum(k in forecast for _,k,_,_ in test)))
  ranks.extend(dict(donem=period,tarih=d,raceId=k,kazanan_sira=rk,logloss=ll) for (d,k,x,y),(rk,ll) in zip(test,rr))
  print(period,report[-1],flush=True)
  # No betting simulations.
 save_report('05-aylik.csv',report);save_report('09-kosu-kazanan-siralari.csv',ranks)
 sd,specs,w,first,second,cl=fit7(tr,'FINAL')
 m={'version':'SADE7-v1.8-joint-acc-eligible','trained_through':max(t[0] for t in tr),'train_n':len(tr),'stage1_n':len(first),'stage2_n':len(second),'context':args.context,'network_policy':'nominal distance only; Network excluded until separate validation','features':F,'groups':ACTIVE,'sd':sd.tolist(),'specs':[(n,g,v.tolist()) for n,g,v in specs],'weights':w.tolist(),'fit':'single joint conditional logit ridge .015; same surface +/-200m, known matching ground preferred; general capacity unchanged; race-specific Accurace and style restricted; corr .85; nonnegative normalized overall speed'}
 pathlib.Path(args.model).write_text(json.dumps(m,ensure_ascii=False,indent=2),encoding='utf8');save_report('06-bilesenler.csv',cl)
else:m=json.loads(pathlib.Path(args.model).read_text(encoding='utf-8-sig'))
assert m['version']=='SADE7-v1.8-joint-acc-eligible'
assert m['groups']==ACTIVE and m['features']==F and m['context']==args.context and m['trained_through']<TARGET
assert m['network_policy']=='nominal distance only; Network excluded until separate validation'
sd=np.array(m['sd']);specs=[(n,[[tuple(t) for t in c] for c in g],np.array(w)) for n,g,w in m['specs']];w=np.array(m['weights']);assert w.shape==(7,) and sd.shape==(43,) and np.isfinite(w).all() and (sd>0).all()
rowsout=[];leaders=[];preds={}
for r,ats,X,det,pressure in sorted(targets,key=lambda t:(ctx(t[0])[2],int(t[0]['raceNo']))):
 k=r['id'];assert k not in S
 z=get7([(TARGET,k,base(X,k),None)],sd,specs)[0][2];c=z*w;logits=c.sum(axis=1);p=np.exp(logits-logsumexp(logits));order=np.argsort(-p,kind='stable');assert np.isfinite(p).all() and abs(p.sum()-1)<1e-9 and len(set(a['no'] for a in ats))==len(ats)
 i,j=order[:2];pos=int(sum(c[i]-c[j]>.05));gap=float(p[i]/p[j]-1);flag=bool(p[i]>=.45 and gap>=.15 and pos>=2)
 leaders.append(dict(tarih=TARGET,hipodrom=ctx(r)[2],raceId=k,kosu=int(r['raceNo']),sinif=r['classType'],pist=r['surface'],mesafe=r['distance'],saha=len(ats),birinci=ats[i]['name'],birinci_no=ats[i]['no'],p_pct=100*p[i],ikinci=ats[j]['name'],ikinci_pct=100*p[j],pozitif_grup=pos,goreli_fark_pct=100*gap,banko_arastirma=int(flag),tempo_tahmini=int(k in forecast)))
 for rk,i in enumerate(order,1):
  a=ats[i];h=det[i];rowsout.append(dict(tarih=TARGET,hipodrom=ctx(r)[2],raceId=k,kosu=int(r['raceNo']),sira=rk,no=a['no'],at=a['name'],p_pct=100*p[i],logit=logits[i],gecmis=h['history'],ayni_pist=h['same_surface'],yakin_mesafe=h['near_history'],galop_sayisi=h['recent_galop'],kapasite_gecmis=h['capacity_history'],kapasite_genel_yedek=int(h['capacity_fallback']),**{n:float(v) for n,v in zip(ACTIVE,c[i])}))
 preds[k]=(ats,order,p,c,flag)
assert rowsout;save_report('01-siralama.csv',rowsout);save_report('02-kosu-ozet.csv',leaders)
(DEST/'snapshot.json').write_text(json.dumps({'target':TARGET,'model_sha256':hashlib.sha256(pathlib.Path(args.model).read_bytes()).hexdigest(),'research_only':True,'audit':dict(audit),'stats':dict(stats),'race_count':len(leaders),'horse_count':len(rowsout),'target_results_used':False},indent=2),encoding='utf8')
print('TARGET',len(leaders),len(rowsout),'TEMPO_COVERAGE',sum(r['tempo_tahmini'] for r in leaders),flush=True)
if args.audit_results:
 # Results opened only after rankings and snapshot have been persisted.
 results={r['raceId']:r for r in csv.DictReader(open(args.audit_results,encoding='utf-8-sig',newline=''))};rr=[];rca=[]
 for k,(ats,order,p,c,flag) in preds.items():
  s=results.get(k)
  if not s:continue
  try:win=json.loads(s['winnerNos']);o=json.loads(s['actualOrder'])
  except (ValueError,KeyError):continue
  if len(win)!=1 or not o or int(o[0])!=int(win[0]):continue
  i=next((i for i,a in enumerate(ats) if int(a['no'])==int(win[0])),None)
  if i is None:continue
  rk=int(np.flatnonzero(order==i)[0])+1;rr.append(dict(raceId=k,hipodrom=ctx(R[k])[2],kosu=R[k]['raceNo'],kazanan=ats[i]['name'],sira=rk,p_pct=100*p[i],logloss=-math.log(p[i]),banko_arastirma=int(flag),banko_dogru=int(flag and rk==1)))
  if rk>4:
   j=order[3];rca.append(dict(raceId=k,kazanan=ats[i]['name'],sira=rk,karsilastirma=ats[j]['name'],**{n:float(v) for n,v in zip(ACTIVE,c[i]-c[j])}))
 save_report('03-sonuc-ayri-denetim.csv',rr);save_report('04-rca.csv',rca)
 if rr:print('HELD_OUT_RETROSPECTIVE',stat([(r['sira'],r['logloss']) for r in rr]),'banko',sum(r['banko_arastirma'] for r in rr),sum(r['banko_dogru'] for r in rr),flush=True)
print('REPORT',DEST,flush=True)
