import csv, datetime, math, hashlib, hmac, io, json, os, re, secrets, sqlite3, time, unicodedata
from pathlib import Path
from urllib.parse import parse_qs
from http import HTTPStatus
from contextlib import contextmanager
from http.cookies import SimpleCookie

ROOT=Path(__file__).resolve().parent
DATA=Path(os.getenv('DATA_DIR', str(ROOT/'data'))).resolve()
DATA.mkdir(parents=True,exist_ok=True)
DB=DATA/'typing.sqlite3'
DURATION=300
GRACE=180
CLASS_SIZE=33
LIVE_TIMEOUT=20
KST=datetime.timezone(datetime.timedelta(hours=9))
DOUBLE_V={9,10,11,14,15,16,19}
DOUBLE_T={3,5,6,9,10,11,12,13,14,15,18}

def secret_file(name):
    p=DATA/name
    if not p.exists():
        try:
            fd=os.open(p,os.O_CREAT|os.O_EXCL|os.O_WRONLY,0o600)
            with os.fdopen(fd,'w') as f: f.write(secrets.token_urlsafe(24))
        except FileExistsError: pass
    return p.read_text().strip()

ADMIN=os.getenv('ADMIN_PASSWORD') or secret_file('admin_password.txt')
KEY=(os.getenv('APP_SECRET') or secret_file('app_secret.txt')).encode()
SECURE=os.getenv('COOKIE_SECURE','0')=='1'

@contextmanager
def db():
    c=sqlite3.connect(DB,timeout=15)
    c.row_factory=sqlite3.Row
    c.execute('PRAGMA busy_timeout=15000')
    try:
        yield c
        c.commit()
    except Exception:
        c.rollback(); raise
    finally: c.close()

def init():
    with db() as c:
        c.execute('PRAGMA journal_mode=WAL')
        c.executescript('''CREATE TABLE IF NOT EXISTS passages(id TEXT PRIMARY KEY, grp TEXT NOT NULL,title TEXT NOT NULL,lines TEXT NOT NULL,enabled INTEGER DEFAULT 1,builtin INTEGER DEFAULT 0);
CREATE TABLE IF NOT EXISTS roster(grade INTEGER,room INTEGER,num INTEGER,name TEXT NOT NULL,PRIMARY KEY(grade,room,num));
CREATE TABLE IF NOT EXISTS attempts(id TEXT PRIMARY KEY,grade INTEGER,room INTEGER,num INTEGER,name TEXT,passage TEXT,title TEXT,lines TEXT,started REAL, activity TEXT DEFAULT '{}', outcome TEXT);
CREATE TABLE IF NOT EXISTS results(id TEXT PRIMARY KEY,grade INTEGER,room INTEGER,num INTEGER,name TEXT,title TEXT,cpm INTEGER,accuracy REAL,correct INTEGER,total INTEGER,active INTEGER,submitted REAL);
CREATE INDEX IF NOT EXISTS result_class ON results(grade,room,num,submitted);
CREATE TABLE IF NOT EXISTS live_attempts(id TEXT PRIMARY KEY,grade INTEGER NOT NULL,room INTEGER NOT NULL,num INTEGER NOT NULL,name TEXT NOT NULL,started REAL NOT NULL,last_seen REAL NOT NULL,status TEXT NOT NULL DEFAULT 'active',cpm INTEGER,accuracy REAL,improved_by INTEGER);
CREATE INDEX IF NOT EXISTS live_class ON live_attempts(grade,room,started);
CREATE INDEX IF NOT EXISTS live_age ON live_attempts(started);''')
        c.execute('BEGIN IMMEDIATE')
        # Add compact progress metrics without changing the result or roster tables.
        live_columns={r['name'] for r in c.execute('PRAGMA table_info(live_attempts)')}
        if 'cpm' not in live_columns: c.execute('ALTER TABLE live_attempts ADD COLUMN cpm INTEGER')
        if 'accuracy' not in live_columns: c.execute('ALTER TABLE live_attempts ADD COLUMN accuracy REAL')
        # Restore metrics for completed attempts recorded before this upgrade when
        # their accepted outcome still exists. Never invent historical live metrics.
        if not {'cpm','accuracy'}<=live_columns:
            old_live=c.execute('''SELECT l.id,a.outcome,r.cpm,r.accuracy FROM live_attempts l
                LEFT JOIN attempts a ON a.id=l.id LEFT JOIN results r ON r.id=l.id
                WHERE l.status='done' AND (l.cpm IS NULL OR l.accuracy IS NULL)''').fetchall()
            for r in old_live:
                cpm,acc=r['cpm'],r['accuracy']
                if r['outcome']:
                    try:
                        o=json.loads(r['outcome'])
                        if o.get('passed'): cpm,acc=o.get('cpm'),o.get('accuracy')
                    except (ValueError,TypeError,AttributeError): pass
                if isinstance(cpm,(int,float)) and isinstance(acc,(int,float)):
                    c.execute('UPDATE live_attempts SET cpm=?,accuracy=? WHERE id=?',(cpm,acc,r['id']))
        # Preserve v1.3 records: all previous valid results required 300 seconds.
        columns={r['name'] for r in c.execute('PRAGMA table_info(results)')}
        if 'duration' not in columns: c.execute('ALTER TABLE results ADD COLUMN duration INTEGER NOT NULL DEFAULT 300')
        if 'completion' not in columns: c.execute("ALTER TABLE results ADD COLUMN completion TEXT NOT NULL DEFAULT 'time'")
        if 'previous_cpm' not in columns: c.execute('ALTER TABLE results ADD COLUMN previous_cpm INTEGER')
        # Upgrade old all-attempt databases once, keeping one personal best per class/number.
        # Legacy ties retain the more accurate, then most recent record.
        if not c.execute("SELECT 1 FROM sqlite_master WHERE type='index' AND name='result_student_best'").fetchone():
            groups=c.execute('SELECT grade,room,num FROM results GROUP BY grade,room,num HAVING COUNT(*)>1').fetchall()
            for group in groups:
                key=tuple(group)
                rows=c.execute('SELECT * FROM results WHERE grade=? AND room=? AND num=? ORDER BY cpm DESC,accuracy DESC,submitted DESC,id DESC',key).fetchall()
                winner=rows[0]
                # When possible, reconstruct the previous best before the first top speed.
                first_top=min(r['submitted'] for r in rows if r['cpm']==winner['cpm'])
                previous=max((r['cpm'] for r in rows if r['submitted']<first_top and r['cpm']<winner['cpm']),default=None)
                if winner['previous_cpm'] is None and previous is not None:
                    c.execute('UPDATE results SET previous_cpm=? WHERE id=?',(previous,winner['id']))
                c.execute('DELETE FROM results WHERE grade=? AND room=? AND num=? AND id<>?',(*key,winner['id']))
            c.execute('CREATE UNIQUE INDEX result_student_best ON results(grade,room,num)')
        # Track the actual gain from each successful personal-best improvement.
        # Migrate existing live attempts without changing historical best records.
        if 'improved_by' not in live_columns:
            c.execute('ALTER TABLE live_attempts ADD COLUMN improved_by INTEGER')
            for r in c.execute('''SELECT l.id,a.outcome,r.cpm,r.previous_cpm FROM live_attempts l
                LEFT JOIN attempts a ON a.id=l.id LEFT JOIN results r ON r.id=l.id
                WHERE l.status='done' ''').fetchall():
                speed,prev=r['cpm'],r['previous_cpm']
                if r['outcome']:
                    try:
                        o=json.loads(r['outcome'])
                        if o.get('passed') and o.get('record_status')=='improved':
                            speed,prev=o.get('cpm'),o.get('previous_cpm')
                    except (ValueError,TypeError,AttributeError): pass
                if isinstance(speed,int) and isinstance(prev,int) and speed>prev:
                    c.execute('UPDATE live_attempts SET improved_by=? WHERE id=?',(speed-prev,r['id']))
        # Retire the six v1.0/v1.1 built-in passages; results and custom passages are untouched.
        c.execute("DELETE FROM passages WHERE builtin=1 AND id IN ('a1','a2','a3','b1','b2','b3')")
        for p in json.loads((ROOT/'passages.json').read_text(encoding='utf8')):
            c.execute('INSERT INTO passages(id,grp,title,lines,builtin) VALUES(?,?,?,?,1) ON CONFLICT(id) DO UPDATE SET grp=excluded.grp,title=excluded.title,lines=excluded.lines WHERE passages.builtin=1',(p['id'],p['group'],p['title'],json.dumps(p['lines'],ensure_ascii=False)))
        c.execute('DELETE FROM live_attempts WHERE started < ?',(time.time()-172800,))
        c.execute('DELETE FROM attempts WHERE started < ? AND outcome IS NULL',(time.time()-86400,))
        c.execute('DELETE FROM attempts WHERE started < ? AND outcome IS NOT NULL',(time.time()-86400*7,))

init()

class Bad(Exception):
    def __init__(self,msg,status=400): self.msg=msg; self.status=status

def norm(s): return unicodedata.normalize('NFC',s)
def weight(ch):
    n=ord(ch)-0xAC00
    if 0<=n<11172:
        v=(n//28)%21; t=n%28
        return 2+(v in DOUBLE_V)+(t!=0)+(t in DOUBLE_T)
    return 1

def score(lines,target):
    good=total=0
    for i,s in enumerate(lines):
        ref=target[i]
        for j,ch in enumerate(s):
            w=weight(ch); total+=w
            if j<len(ref) and ch==ref[j]: good+=w
    return good,total

def number(v,lo,hi,label):
    try:
        if isinstance(v,bool) or not re.fullmatch(r'\d+',str(v)): raise ValueError()
        n=int(v)
        if not lo<=n<=hi: raise ValueError()
        return n
    except (ValueError,TypeError): raise Bad(f'{label}을(를) 확인해 주세요.')

def validate_passage(b):
    group=b.get('group'); title=b.get('title',''); raw=b.get('text','')
    if group not in ('all','34','56') or not isinstance(title,str) or not isinstance(raw,str): raise Bad('학년, 제목, 지문을 확인해 주세요.')
    title=norm(title.strip())
    if not 1<=len(title)<=60 or re.search(r'[\x00-\x1f]',title): raise Bad('제목은 줄바꿈 없이 1~60자로 입력해 주세요.')
    lines=[norm(x.strip()) for x in raw.splitlines() if x.strip()]
    if not 3<=len(lines)<=100 or any(not 1<=len(x)<=180 or any(ord(y)<32 for y in x) for x in lines): raise Bad('한 줄에 1~180자, 전체 3~100줄로 입력해 주세요.')
    return group,title,json.dumps(lines,ensure_ascii=False)

def identity(b):
    grade=number(b.get('grade'),3,6,'학년'); room=number(b.get('room'),1,30,'반'); num=number(b.get('num'),1,50,'번호')
    name=norm(str(b.get('name','')).strip())
    if not re.fullmatch(r'[가-힣A-Za-z][가-힣A-Za-z .·-]{0,19}',name): raise Bad('이름을 1~20자의 한글 또는 영문으로 입력해 주세요.')
    return grade,room,num,name

def snapshot(b,target):
    raw=b.get('lines')
    if not isinstance(raw,list) or not 1<=len(raw)<=len(target) or any(not isinstance(x,str) for x in raw): raise Bad('연습 데이터가 올바르지 않습니다.')
    out=[norm(s) for s in raw]
    for i,s in enumerate(out):
        limit=len(target[i])
        if len(s)>limit or any(ord(x)<32 for x in s) or (i<len(out)-1 and len(s)!=limit): raise Bad('문장 입력 데이터가 올바르지 않습니다.')
    return out

def timestamp(ts): return datetime.datetime.fromtimestamp(ts,KST).strftime('%Y-%m-%d %H:%M:%S')
def live_status(c,grade,room,now):
    today=datetime.datetime.fromtimestamp(now,KST).replace(hour=0,minute=0,second=0,microsecond=0)
    roster=c.execute('SELECT num,name FROM roster WHERE grade=? AND room=? ORDER BY num',(grade,room)).fetchall()
    members={r['num']:r['name'] for r in roster} if roster else {i:None for i in range(1,CLASS_SIZE+1)}
    attempts=c.execute('SELECT num,name,started,last_seen,status,cpm,accuracy,improved_by FROM live_attempts WHERE grade=? AND room=? AND started>=? ORDER BY started DESC,id DESC',(grade,room,today.timestamp())).fetchall()
    grouped={i:[] for i in members}
    outside=set()
    for r in attempts:
        n=r['num']
        if n not in members or (members[n] is not None and members[n]!=r['name']):
            outside.add((n,r['name'])); continue
        grouped[n].append(r)
    totals={'done':0,'active':0,'retry':0,'waiting':0}
    students=[]
    for n,name in members.items():
        tries=grouped[n]
        # One status per student. A valid completion stays complete even during a later retry.
        active=next((r for r in tries if r['status']=='active' and now-r['last_seen']<=LIVE_TIMEOUT and now-r['started']<=DURATION+GRACE),None)
        done=max((r for r in tries if r['status']=='done'),
                 key=lambda r:(r['cpm'] if r['cpm'] is not None else -1,bool(r['improved_by']),-r['last_seen']),default=None)
        status='done' if done else 'active' if active else 'retry' if tries else 'waiting'
        metric=done or active or (tries[0] if tries else None)
        totals[status]+=1
        students.append({'num':n,'name':name or (metric['name'] if metric else ''),'status':status,
                         'attempts':len(tries),'retrying':bool(done and active),
                         'cpm':metric['cpm'] if metric else None,'accuracy':metric['accuracy'] if metric else None,
                         'improved_by':done['improved_by'] if done else None})
    return {'grade':grade,'room':room,'date':today.strftime('%Y-%m-%d'),'updated':timestamp(now),
            'total':len(members),'counts':totals,'students':students,'roster_registered':bool(roster),'outside_count':len(outside)}

def mask(s): return s[0]+'*'*(len(s)-1) if len(s)>1 else '*'
def row_result(r,teacher=False):
    d=dict(r); d['submitted']=timestamp(d['submitted']); d.pop('id',None)
    if not teacher: d['name']=mask(d['name'])
    return d

def get_attempt(c,b):
    token=b.get('id','')
    if not isinstance(token,str) or len(token)>100: raise Bad('연습 정보를 찾을 수 없습니다.',404)
    r=c.execute('SELECT * FROM attempts WHERE id=?',(token,)).fetchone()
    if not r: raise Bad('연습 정보를 찾을 수 없습니다. 다시 시작해 주세요.',404)
    return r

def auth(environ):
    try:
        ck=SimpleCookie(); ck.load(environ.get('HTTP_COOKIE','')); val=ck['teacher'].value
        exp,nonce,sig=val.split('.')
        return int(exp)>time.time() and hmac.compare_digest(sig,hmac.new(KEY,f'{exp}.{nonce}'.encode(),hashlib.sha256).hexdigest())
    except (KeyError,ValueError): return False

def cookie():
    v=f'{int(time.time())+28800}.{secrets.token_hex(16)}'; v+='.'+hmac.new(KEY,v.encode(),hashlib.sha256).hexdigest()
    return f'teacher={v}; Path=/; HttpOnly; SameSite=Strict; Max-Age=28800'+('; Secure' if SECURE else '')

# Throttle administrator login attempts across a single process, keyed by client address.
LOGIN={}

def route(method,path,q,b,e):
    now=time.time(); teacher=auth(e)
    if method=='GET' and path=='/api/passages':
        with db() as c:
            items=[]
            for r in c.execute('SELECT id,grp,title,lines FROM passages WHERE enabled=1 ORDER BY builtin DESC,id'):
                lines=json.loads(r['lines'])
                items.append({'id':r['id'],'grp':r['grp'],'title':r['title'],'line_count':len(lines),'preview':lines[0] if lines else ''})
            return {'passages':items}
    if method=='POST' and path=='/api/start':
        grade,room,num,name=identity(b)
        with db() as c:
            roster=c.execute('SELECT name FROM roster WHERE grade=? AND room=? AND num=?',(grade,room,num)).fetchone()
            has=c.execute('SELECT 1 FROM roster WHERE grade=? AND room=? LIMIT 1',(grade,room)).fetchone()
            if has and (not roster or roster['name']!=name): raise Bad('등록된 학년·반·번호·이름과 일치하지 않습니다. 선생님께 확인해 주세요.')
            p=c.execute('SELECT * FROM passages WHERE id=? AND enabled=1',(str(b.get('passage','')),)).fetchone()
            if not p or p['grp'] not in ('all','34' if grade<=4 else '56'): raise Bad('학년에 맞는 지문을 선택해 주세요.')
            token=secrets.token_urlsafe(24)
            c.execute('INSERT INTO attempts(id,grade,room,num,name,passage,title,lines,started) VALUES(?,?,?,?,?,?,?,?,?)',(token,grade,room,num,name,p['id'],p['title'],p['lines'],now))
            c.execute('DELETE FROM live_attempts WHERE started < ?',(now-172800,))
            c.execute("INSERT INTO live_attempts(id,grade,room,num,name,started,last_seen,status) VALUES(?,?,?,?,?,?,?,'active')",(token,grade,room,num,name,now,now))
            return {'id':token,'lines':json.loads(p['lines']),'title':p['title'],'duration':DURATION,'remaining':DURATION}
    if method=='POST' and path in ('/api/progress','/api/finish'):
        with db() as c:
            c.execute('BEGIN IMMEDIATE'); r=get_attempt(c,b)
            if r['outcome']:
                if path=='/api/finish': return json.loads(r['outcome'])
                return {'done':True,'remaining':0}
            elapsed=now-r['started']
            if elapsed>DURATION+GRACE: raise Bad('제출 가능 시간이 지났습니다. 다시 도전해 주세요.',410)
            target=json.loads(r['lines']); lines=snapshot(b,target); good,total=score(lines,target)
            activity=json.loads(r['activity']); fingerprint=hashlib.sha256(json.dumps(lines,ensure_ascii=False).encode()).hexdigest()
            if path=='/api/progress':
                preview_duration=max(1,min(DURATION,elapsed))
                preview_cpm=round(good*60/preview_duration)
                preview_acc=round(100*good/total,2) if total else None
                c.execute("UPDATE live_attempts SET last_seen=?,cpm=?,accuracy=? WHERE id=? AND status='active'",(now,preview_cpm,preview_acc,r['id']))
                if elapsed<DURATION and total and fingerprint!=activity.get('last'):
                    slots=activity.get('slots',[]); bucket=min(9,max(0,int(elapsed//30)))
                    if bucket not in slots: slots.append(bucket)
                    activity={'last':fingerprint,'slots':slots}
                    c.execute('UPDATE attempts SET activity=? WHERE id=?',(json.dumps(activity),r['id']))
                return {'remaining':max(0,DURATION-elapsed)}
            complete=len(lines)==len(target) and all(len(s)==len(t) for s,t in zip(lines,target))
            if elapsed<DURATION and not complete: raise Bad('아직 5분이 지나지 않았거나 연습글을 끝까지 입력하지 않았습니다.',409)
            duration=max(1,min(DURATION,math.ceil(elapsed)))
            completion='text' if complete and elapsed<DURATION else 'time'
            acc=100*good/total if total else 0; cpm=round(good*60/duration); active=len(activity.get('slots',[]))
            passed=total>0 and good*100>=total*90
            out={'passed':passed,'cpm':cpm,'accuracy':round(acc,2),'correct':good,'total':total,'active':active,'duration':duration,'completion':completion,'name':r['name'],'grade':r['grade'],'room':r['room'],'num':r['num'],'title':r['title'],'submitted':timestamp(now)}
            c.execute('UPDATE live_attempts SET status=?,last_seen=?,cpm=?,accuracy=? WHERE id=?',('done' if passed else 'retry',now,cpm,round(acc,2),r['id']))
            # The IMMEDIATE transaction makes concurrent finishes compare-and-save atomic.
            out.update(record_status='rejected',saved=False)
            if passed:
                key=(r['grade'],r['room'],r['num'])
                previous=c.execute('SELECT cpm FROM results WHERE grade=? AND room=? AND num=?',key).fetchone()
                prev=previous['cpm'] if previous else None
                save=prev is None or cpm>prev
                out.update(record_status=('new' if prev is None else 'improved' if save else 'kept'),
                           saved=save,best_cpm=cpm if save else prev,previous_cpm=prev)
                if save:
                    if prev is not None:
                        c.execute('UPDATE live_attempts SET improved_by=? WHERE id=?',(cpm-prev,r['id']))
                    # A new personal best replaces the row rather than creating another one.
                    c.execute('''INSERT INTO results(id,grade,room,num,name,title,cpm,accuracy,correct,total,active,submitted,duration,completion,previous_cpm)
                                 VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
                                 ON CONFLICT(grade,room,num) DO UPDATE SET
                                 id=excluded.id,name=excluded.name,title=excluded.title,cpm=excluded.cpm,
                                 accuracy=excluded.accuracy,correct=excluded.correct,total=excluded.total,
                                 active=excluded.active,submitted=excluded.submitted,duration=excluded.duration,
                                 completion=excluded.completion,previous_cpm=excluded.previous_cpm
                                 WHERE excluded.cpm>results.cpm''',
                              (r['id'],*key,r['name'],r['title'],cpm,acc,good,total,active,now,duration,completion,prev))
                c.execute('UPDATE attempts SET outcome=? WHERE id=?',(json.dumps(out,ensure_ascii=False),r['id']))
            else: c.execute('DELETE FROM attempts WHERE id=?',(r['id'],))
            return out
    if method=='POST' and path=='/api/abandon':
        with db() as c:
            c.execute('BEGIN IMMEDIATE')
            r=get_attempt(c,b)
            if not r['outcome']:
                c.execute("UPDATE live_attempts SET status='retry',last_seen=? WHERE id=? AND status='active'",(now,r['id']))
                c.execute('DELETE FROM attempts WHERE id=?',(r['id'],))
            return {'ok':True}
    if method=='POST' and path=='/api/login':
        ip=e.get('REMOTE_ADDR',''); attempts=[t for t in LOGIN.get(ip,[]) if now-t<300]
        if len(attempts)>=8: raise Bad('로그인 시도가 너무 많습니다. 5분 후 다시 시도해 주세요.',429)
        if not hmac.compare_digest(str(b.get('password','')).encode(),ADMIN.encode()):
            LOGIN[ip]=attempts+[now]; raise Bad('비밀번호가 일치하지 않습니다.',401)
        LOGIN.pop(ip,None); return ({'ok':True}, [('Set-Cookie',cookie())])
    if method=='POST' and path=='/api/logout': return ({'ok':True}, [('Set-Cookie','teacher=; Path=/; HttpOnly; SameSite=Strict; Max-Age=0'+('; Secure' if SECURE else '') )])
    if method=='GET' and path=='/api/session': return {'teacher':teacher}
    if path.startswith('/api/admin/') and not teacher: raise Bad('교사 로그인이 필요합니다.',403)
    if method=='GET' and path=='/api/admin/live':
        grade=number(q.get('grade'),3,6,'학년'); room=number(q.get('room'),1,30,'반')
        with db() as c:
            return live_status(c,grade,room,now)
    if method=='POST' and path=='/api/admin/live-reset':
        grade=number(b.get('grade'),3,6,'학년'); room=number(b.get('room'),1,30,'반')
        with db() as c:
            # Start a fresh attendance view without touching best records or ongoing typing.
            c.execute('DELETE FROM live_attempts WHERE grade=? AND room=?',(grade,room))
        return {'ok':True}
    if method=='GET' and path in ('/api/board','/api/admin/export'):
        grade=number(q.get('grade'),3,6,'학년') if q.get('grade') else None; room=number(q.get('room'),1,30,'반') if q.get('room') else None
        if not teacher and (not grade or not room): raise Bad('학년과 반을 선택해 주세요.')
        wh=[]; vals=[]
        if grade: wh.append('grade=?'); vals.append(grade)
        if room: wh.append('room=?'); vals.append(room)
        where=' WHERE '+' AND '.join(wh) if wh else ''
        with db() as c:
            rs=c.execute('SELECT * FROM results'+where+' ORDER BY submitted DESC',vals).fetchall()
            if path.endswith('/export'):
                s=io.StringIO(); w=csv.writer(s); w.writerow(['학년','반','번호','이름','지문','평균 타수','정확도(%)','정확 자모수','입력 자모수','활동 확인 구간(최대 10개)','실제 연습 시간(초)','종료 사유','제출 시각(KST)','기록 경신','이전 최고 타수'])
                for r in rs:
                    safe=lambda x: "'"+x if isinstance(x,str) and x[:1] in ('=','+','-','@','\t','\r') else x
                    w.writerow([r['grade'],r['room'],r['num'],safe(r['name']),safe(r['title']),r['cpm'],f"{r['accuracy']:.2f}",r['correct'],r['total'],r['active'],r['duration'],'연습글 완료' if r['completion']=='text' else '5분 종료',timestamp(r['submitted']),'경신' if r['previous_cpm'] is not None else '',r['previous_cpm'] if r['previous_cpm'] is not None else ''])
                return (s.getvalue().encode('utf-8-sig'), [('Content-Type','text/csv; charset=utf-8'),('Content-Disposition','attachment; filename="typing-results.csv"')])
            roster=c.execute('SELECT * FROM roster'+where+' ORDER BY grade,room,num',vals).fetchall()
            latest={}
            for r in rs: latest.setdefault((r['grade'],r['room'],r['num'],r['name']),r)
            members=[]
            for r in roster:
                hit=latest.get((r['grade'],r['room'],r['num'],r['name']))
                # Non-submitter details only in teacher view; students see counts and accepted submissions.
                if teacher: members.append(dict(r)|{'submitted':bool(hit),'cpm':hit['cpm'] if hit else None,'previous_cpm':hit['previous_cpm'] if hit else None})
            return {'results':[row_result(r,teacher) for r in rs] if teacher else [row_result(r,False) for r in rs], 'roster':members,'roster_count':len(roster),'submitted_count':sum((r['grade'],r['room'],r['num'],r['name']) in latest for r in roster)}
    if method=='GET' and path=='/api/admin/passages':
        with db() as c: return {'passages':[dict(r)|{'lines':json.loads(r['lines'])} for r in c.execute('SELECT * FROM passages ORDER BY builtin DESC,id')]}
    if method=='POST' and path in ('/api/admin/passages','/api/admin/passage-edit'):
        group,title,lines=validate_passage(b)
        with db() as c:
            if path.endswith('/passage-edit'):
                pid=str(b.get('id',''))
                row=c.execute('SELECT builtin FROM passages WHERE id=?',(pid,)).fetchone()
                if row is None: raise Bad('지문을 찾을 수 없습니다.',404)
                if row['builtin']: raise Bad('기본 연습글은 복사하여 수정해 주세요.')
                c.execute('UPDATE passages SET grp=?,title=?,lines=? WHERE id=? AND builtin=0',(group,title,lines,pid))
            else:
                c.execute('INSERT INTO passages(id,grp,title,lines) VALUES(?,?,?,?)',(secrets.token_hex(8),group,title,lines))
        return {'ok':True}
    if method=='GET' and path=='/api/admin/passage-backup':
        with db() as c:
            items=[{'id':r['id'],'group':r['grp'],'title':r['title'],'text':'\n'.join(json.loads(r['lines'])),'enabled':bool(r['enabled'])} for r in c.execute('SELECT * FROM passages WHERE builtin=0 ORDER BY id')]
        data=json.dumps({'version':1,'passages':items},ensure_ascii=False,indent=2).encode('utf-8')
        return (data,[('Content-Type','application/json; charset=utf-8'),('Content-Disposition','attachment; filename="typing-passages-backup.json"')])
    if method=='POST' and path=='/api/admin/passage-restore':
        items=b.get('passages')
        if b.get('version')!=1 or not isinstance(items,list) or len(items)>500: raise Bad('연습글 백업 파일 형식을 확인해 주세요.')
        prepared=[]; seen=set()
        for item in items:
            if not isinstance(item,dict): raise Bad('백업 파일의 연습글 형식이 올바르지 않습니다.')
            pid=item.get('id'); enabled=item.get('enabled')
            if not isinstance(pid,str) or not re.fullmatch(r'[0-9a-f]{16}',pid) or pid in seen or type(enabled) is not bool: raise Bad('백업 파일에 잘못된 연습글 정보가 있습니다.')
            seen.add(pid); group,title,lines=validate_passage(item); prepared.append((pid,group,title,lines,int(enabled)))
        added=0
        with db() as c:
            for row in prepared:
                added+=c.execute('INSERT OR IGNORE INTO passages(id,grp,title,lines,enabled) VALUES(?,?,?,?,?)',row).rowcount
        return {'ok':True,'added':added,'skipped':len(prepared)-added}
    if method=='POST' and path=='/api/admin/passage-toggle':
        with db() as c:
            if not c.execute('UPDATE passages SET enabled=? WHERE id=?',(1 if b.get('enabled') is True else 0,str(b.get('id','')))).rowcount: raise Bad('지문을 찾을 수 없습니다.',404)
        return {'ok':True}
    if method=='POST' and path=='/api/admin/passage-delete':
        with db() as c:
            pid=str(b.get('id',''))
            row=c.execute('SELECT builtin FROM passages WHERE id=?',(pid,)).fetchone()
            if row is None: raise Bad('지문을 찾을 수 없습니다.',404)
            if row['builtin']: raise Bad('기본 연습글은 숨기기 기능을 이용해 주세요.')
            c.execute('DELETE FROM passages WHERE id=? AND builtin=0',(pid,))
        return {'ok':True}
    if method=='POST' and path=='/api/admin/roster':
        grade=number(b.get('grade'),3,6,'학년'); room=number(b.get('room'),1,30,'반'); raw=b.get('text','')
        if not isinstance(raw,str): raise Bad('명단 형식을 확인해 주세요.')
        entries={}
        for i,line in enumerate(raw.splitlines(),1):
            if not line.strip(): continue
            m=re.fullmatch(r'\s*(\d+)\s*[,\t ]\s*(.*?)\s*',line)
            if not m: raise Bad(f'{i}번째 줄: 번호와 이름을 쉼표 또는 공백으로 구분해 주세요.')
            _,_,num,name=identity({'grade':grade,'room':room,'num':m[1],'name':m[2]})
            if num in entries: raise Bad(f'{num}번이 중복되었습니다.')
            entries[num]=name
        if not entries and not b.get('clear'): raise Bad('명단을 입력해 주세요. 삭제하려면 명단 비우기를 사용하세요.')
        with db() as c:
            c.execute('DELETE FROM roster WHERE grade=? AND room=?',(grade,room))
            c.executemany('INSERT INTO roster VALUES(?,?,?,?)',[(grade,room,n,s) for n,s in entries.items()])
        return {'ok':True,'count':len(entries)}
    if method=='POST' and path=='/api/admin/clear-results':
        grade=number(b.get('grade'),3,6,'학년'); room=number(b.get('room'),1,30,'반')
        with db() as c:
            n=c.execute('DELETE FROM results WHERE grade=? AND room=?',(grade,room)).rowcount
            c.execute('DELETE FROM attempts WHERE grade=? AND room=?',(grade,room))
            c.execute('DELETE FROM live_attempts WHERE grade=? AND room=?',(grade,room))
        return {'ok':True,'count':n}
    raise Bad('요청한 페이지를 찾을 수 없습니다.',404)

def application(e,start_response):
    method=e.get('REQUEST_METHOD','GET'); path=e.get('PATH_INFO','/'); headers=[]; status=200
    try:
        if method=='GET' and path in ('/','/static/app.js','/static/style.css'):
            file={'/':'index.html','/static/app.js':'app.js','/static/style.css':'style.css'}[path]
            data=(ROOT/'static'/file).read_bytes(); headers=[('Content-Type',{'index.html':'text/html; charset=utf-8','app.js':'text/javascript; charset=utf-8','style.css':'text/css; charset=utf-8'}[file])]
        else:
            if method=='POST':
                if e.get('CONTENT_TYPE','').split(';')[0]!='application/json': raise Bad('JSON 요청만 허용합니다.',415)
                origin=e.get('HTTP_ORIGIN'); host=e.get('HTTP_HOST','')
                if origin and origin not in ('http://'+host,'https://'+host): raise Bad('다른 사이트의 요청은 허용되지 않습니다.',403)
                length=int(e.get('CONTENT_LENGTH') or 0)
                if not 0<length<=250000: raise Bad('요청 크기가 너무 큽니다.',413)
                try: b=json.loads(e['wsgi.input'].read(length))
                except (ValueError,UnicodeError): raise Bad('요청 형식이 올바르지 않습니다.')
                if not isinstance(b,dict): raise Bad('요청 형식이 올바르지 않습니다.')
            else: b={}
            q={k:v[-1] for k,v in parse_qs(e.get('QUERY_STRING','')).items()}
            out=route(method,path,q,b,e)
            if isinstance(out,tuple): out,headers=out
            if isinstance(out,bytes): data=out
            else: data=json.dumps(out,ensure_ascii=False).encode(); headers.append(('Content-Type','application/json; charset=utf-8'))
    except Bad as ex:
        status=ex.status; data=json.dumps({'error':ex.msg},ensure_ascii=False).encode(); headers=[('Content-Type','application/json; charset=utf-8')]
    except Exception:
        import traceback; traceback.print_exc(); status=500; data=json.dumps({'error':'서버 오류가 발생했습니다. 선생님께 알려 주세요.'},ensure_ascii=False).encode(); headers=[('Content-Type','application/json; charset=utf-8')]
    headers.extend([('Content-Length',str(len(data))),('Cache-Control','no-store'),('X-Content-Type-Options','nosniff'),('X-Frame-Options','DENY'),('Referrer-Policy','no-referrer'),('Content-Security-Policy',"default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' blob: data:; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'")])
    start_response(f'{status} {HTTPStatus(status).phrase}',headers); return [data]
