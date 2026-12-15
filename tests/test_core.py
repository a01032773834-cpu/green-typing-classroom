import os,sys,tempfile,unittest,json,io,csv
from pathlib import Path
from unittest.mock import patch
from wsgiref.util import setup_testing_defaults
TMP=tempfile.TemporaryDirectory(); os.environ['DATA_DIR']=TMP.name; os.environ['ADMIN_PASSWORD']='test-password'; sys.path.insert(0,str(Path(__file__).resolve().parents[1])); import core

class Tests(unittest.TestCase):
    def request(self,path,body=None,cookie=None):
        env={}; setup_testing_defaults(env); p,_,q=path.partition('?'); env['PATH_INFO']=p;env['QUERY_STRING']=q
        if body is not None:
            raw=json.dumps(body).encode();env.update(REQUEST_METHOD='POST',CONTENT_TYPE='application/json',CONTENT_LENGTH=str(len(raw)));env['wsgi.input']=io.BytesIO(raw)
        if cookie:env['HTTP_COOKIE']=cookie
        h={}; data=b''.join(core.application(env,lambda status,headers:h.update(status=int(status.split()[0]),headers=dict(headers))))
        return h, json.loads(data) if h['headers']['Content-Type'].startswith('application/json') else data
    def test_builtin_passages(self):
        items=self.request('/api/passages')[1]['passages']
        self.assertEqual([(x['title'],x['grp'],x['line_count']) for x in items if x['id'].startswith('lit')],[('애국가','all',16),('별 헤는 밤','all',36),('동백꽃','all',50),('속담 50개','all',50)])
        with core.db() as c: self.assertEqual(len(set(json.loads(c.execute("SELECT lines FROM passages WHERE id='lit04'").fetchone()[0]))),50)
    def test_update_existing_passage(self):
        with core.db() as c:
            c.execute("UPDATE passages SET lines=?,enabled=0 WHERE id='lit01'",(json.dumps(['old']*50),))
        try:
            core.init()
            with core.db() as c:
                r=c.execute("SELECT lines,enabled FROM passages WHERE id='lit01'").fetchone()
                self.assertEqual(len(json.loads(r['lines'])),16)
                self.assertEqual(r['enabled'],0)
        finally:
            with core.db() as c: c.execute("UPDATE passages SET enabled=1 WHERE id='lit01'")
    def test_all(self):
        self.assertEqual([core.weight(c) for c in '가각과괜값꽥왜A .'],[2,3,3,4,4,4,3,1,1,1])
        self.assertEqual(core.score(['가나X'],['가나다']),(4,5))
        self.assertEqual(self.request('/api/admin/export')[0]['status'],403)
        h,_=self.request('/api/login',{'password':'test-password'}); cookie=h['headers']['Set-Cookie'].split(';')[0]
        self.assertEqual(self.request('/api/admin/roster',{'grade':3,'room':1,'text':'1, 김학생\n2, 이학생'},cookie)[0]['status'],200)
        self.assertEqual(self.request('/api/start',{'grade':3,'room':1,'num':1,'name':'다른이름','passage':'lit01'})[0]['status'],400)
        identity={'grade':3,'room':1,'num':1,'name':'김학생','passage':'lit01'}
        t=1000000
        with patch('core.time.time',return_value=t): _,d=self.request('/api/start',identity)
        p={'id':d['id'],'lines':[d['lines'][0]]}
        with patch('core.time.time',return_value=t+20): self.assertEqual(self.request('/api/progress',p)[0]['status'],200)
        with patch('core.time.time',return_value=t+299): self.assertEqual(self.request('/api/finish',p)[0]['status'],409)
        with patch('core.time.time',return_value=t+300):
            h,res=self.request('/api/finish',p);self.assertTrue(res['passed']);self.assertEqual(res['accuracy'],100);self.assertEqual(res['active'],1)
            self.assertEqual(self.request('/api/finish',p)[1],res)
        _,board=self.request('/api/board?grade=3&room=1');self.assertEqual(board['results'][0]['name'],'김**');self.assertEqual(board['roster'],[]);self.assertEqual(board['submitted_count'],1)
        _,board=self.request('/api/board?grade=3&room=1',cookie=cookie);self.assertEqual(board['results'][0]['name'],'김학생');self.assertEqual([r['submitted'] for r in board['roster']],[True,False])
        _,data=self.request('/api/admin/export',cookie=cookie);self.assertTrue(data.startswith(b'\xef\xbb\xbf'));self.assertIn('김학생',data.decode('utf-8-sig'))
        with patch('core.time.time',return_value=t): _,d=self.request('/api/start',identity)
        with patch('core.time.time',return_value=t+300): self.assertFalse(self.request('/api/finish',{'id':d['id'],'lines':['XXXX']})[1]['passed'])
        with core.db() as c: self.assertEqual(c.execute('select count(*) from results').fetchone()[0],1);self.assertIsNone(c.execute('select id from attempts where id=?',(d['id'],)).fetchone())
        _,d=self.request('/api/admin/passages',{'group':'34','title':'교사 지문','text':'첫 번째 줄\n두 번째 줄\n세 번째 줄'},cookie);self.assertTrue(d['ok']);self.assertEqual(len(self.request('/api/passages')[1]['passages']),5)
        items=self.request('/api/passages')[1]['passages']; added=next(p for p in items if p['title']=='교사 지문'); self.assertEqual((added['grp'],added['line_count'],added['preview']),('34',3,'첫 번째 줄'))
        self.assertEqual(self.request('/api/admin/passage-toggle',{'id':added['id'],'enabled':False},cookie)[0]['status'],200); self.assertNotIn(added['id'],[p['id'] for p in self.request('/api/passages')[1]['passages']]); self.assertEqual(self.request('/api/start',{**identity,'passage':added['id']})[0]['status'],400)
        self.assertEqual(self.request('/api/start',{**identity,'passage':'lit03'})[0]['status'],200)
        self.assertEqual(self.request('/api/start',{'grade':6,'room':1,'num':1,'name':'김학생','passage':'lit01'})[0]['status'],200)
        self.assertEqual(self.request('/api/start',{**identity,'grade':6,'passage':added['id']})[0]['status'],400)
        self.assertEqual(self.request('/api/admin/clear-results',{'grade':3,'room':1},cookie)[1]['count'],1)
        self.assertEqual(len(self.request('/api/board?grade=3&room=1')[1]['results']),0)
        # Early completion: all lines required, no extra repeated lines, actual duration.
        with patch('core.time.time',return_value=t): _,d=self.request('/api/start',identity)
        full={'id':d['id'],'lines':d['lines']}
        with patch('core.time.time',return_value=t+120):
            self.assertEqual(self.request('/api/finish',{'id':d['id'],'lines':d['lines'][:-1]})[0]['status'],409)
            self.assertEqual(self.request('/api/finish',{'id':d['id'],'lines':d['lines']+[d['lines'][0]]})[0]['status'],400)
            _,res=self.request('/api/finish',full)
            self.assertTrue(res['passed']); self.assertEqual(res['duration'],120); self.assertEqual(res['completion'],'text')
            self.assertEqual(res['cpm'],round(core.score(d['lines'],d['lines'])[0]/2))
            self.assertEqual(self.request('/api/finish',full)[1],res)
        with patch('core.time.time',return_value=t): _,d=self.request('/api/start',identity)
        with patch('core.time.time',return_value=t+100):
            _,res=self.request('/api/finish',{'id':d['id'],'lines':['X'*len(line) for line in d['lines']]})
            self.assertFalse(res['passed'])
        self.assertEqual(self.request('/api/admin/clear-results',{'grade':3,'room':1},cookie)[1]['count'],1)

if __name__=='__main__':unittest.main()
