'use strict';
const $=id=>document.getElementById(id);
const state={passages:[],run:null,result:null,teacher:false,live:null,adminTab:"class",adminRequest:0,adminLoadedClass:null};
const chars=s=>Array.from(s.normalize('NFC'));
const doubleV=new Set([9,10,11,14,15,16,19]),doubleT=new Set([3,5,6,9,10,11,12,13,14,15,18]);
function weight(ch){const n=ch.codePointAt(0)-0xac00;if(n<0||n>=11172)return 1;const v=Math.floor(n/28)%21,t=n%28;return 2+Number(doubleV.has(v))+Number(t!==0)+Number(doubleT.has(t));}
function score(lines,targets){let good=0,total=0;lines.forEach((line,i)=>{const ref=chars(targets[i]);chars(line).forEach((ch,j)=>{const w=weight(ch);total+=w;if(ch===ref[j])good+=w;});});return {good,total};}
async function api(path,body){const res=await fetch(path,{method:body===undefined?'GET':'POST',headers:body===undefined?{}:{'Content-Type':'application/json'},body:body===undefined?undefined:JSON.stringify(body),cache:'no-store'});let data;try{data=await res.json();}catch{throw Error('서버 응답을 읽지 못했습니다.');}if(!res.ok){const err=Error(data.error||'요청에 실패했습니다.');err.status=res.status;throw err;}return data;}
function notice(msg,ok=false){const el=$('notice');el.textContent=msg;el.hidden=!msg;el.classList.toggle('ok',ok);if(msg)el.scrollIntoView({block:'nearest'});}
function page(id){if(id!=='admin')stopLive();document.querySelectorAll('.page').forEach(el=>el.hidden=el.id!==id);document.querySelectorAll('.nav').forEach(el=>el.classList.toggle('active',el.dataset.tab===id||(el.dataset.tab==='home'&&['practice','result'].includes(id))));notice('');window.scrollTo(0,0);}
function busy(el,on){el.disabled=on;}
async function loadPassages(){state.passages=(await api('/api/passages')).passages;fillPassages();}
function selectedPassage(){return $('student-passages').querySelector('input[name=passage]:checked')?.value||'';}
function fillPassages(){
  const grade=Number($('grade').value),list=$('student-passages'),previous=selectedPassage();
  const items=state.passages.filter(p=>p.grp==='all'||(grade&&p.grp===(grade<=4?'34':'56')));
  list.replaceChildren();
  $('passage-help').textContent=items.length?`연습글 ${items.length}편 · 원하는 글을 하나 선택하세요.`:'선택할 수 있는 연습글이 없어요. 선생님께 알려 주세요.';
  items.forEach((p,i)=>{
    const label=document.createElement('label');label.className='student-passage';
    const radio=document.createElement('input');radio.type='radio';radio.name='passage';radio.value=p.id;radio.required=true;radio.checked=p.id===previous;
    const info=document.createElement('span');info.className='student-passage-info';
    const title=document.createElement('strong');title.textContent=`${i+1}. ${p.title}`;
    const meta=document.createElement('span');meta.className='student-passage-meta';meta.textContent=`${p.line_count}줄`;
    const preview=document.createElement('span');preview.className='student-passage-preview';preview.textContent=p.preview;
    info.append(title,meta,preview);label.append(radio,info);list.append(label);
    radio.addEventListener('change',()=>{$('start-button').disabled=!selectedPassage();});
  });
  $('start-button').disabled=!selectedPassage();
}
$('grade').addEventListener('change',fillPassages);
function cancelRun(){const r=state.run;if(r){clearInterval(r.tick);clearInterval(r.heartbeat);r.cancelled=true;}state.run=null;}
function abandonRun(){const r=state.run;if(r){cancelRun();api('/api/abandon',{id:r.id}).catch(()=>{});}}
function targetFor(r,i=r.index){return r.targets[i];}
function getCurrent(r){return chars($('typing-input').value).slice(0,chars(targetFor(r)).length).join('');}
function linesNow(r){return r.index>=r.targets.length?[...r.done]:[...r.done,getCurrent(r)];}
function timeLabel(s){return `${Math.floor(s/60)}:${String(s%60).padStart(2,'0')}`;}
function elapsed(r){return Math.min(300,Math.max(0,(performance.now()-r.started)/1000));}
function render(r,full=false){const ref=chars(targetFor(r)), typed=chars(getCurrent(r));const target=$('target');target.replaceChildren();ref.forEach((ch,i)=>{const s=document.createElement('span');s.textContent=ch;if(i<typed.length)s.className=typed[i]===ch?'good':'bad';else if(i===typed.length)s.className='current';target.append(s);});$('line-number').textContent=`연습 줄 ${r.index+1} · ${r.index+1}/${r.targets.length}`;$('sentences').textContent=r.done.length;$('preview').textContent=targetFor(r,r.index+1)??'마지막 줄입니다.';$('line-hint').textContent=typed.length===ref.length?(r.index===r.targets.length-1?'마지막 줄 완료! Enter 또는 Space를 눌러 연습을 끝내요.':'좋아요! Enter 또는 Space를 눌러 다음 문장으로 이동해요.'):'한 문장을 다 입력하면 Enter 또는 Space를 누르세요.';updateStats(r);}
function updateStats(r){const {good,total}=score(linesNow(r),r.targets),e=elapsed(r);$('speed').textContent=e>=1?Math.round(good*60/e):0;$('accuracy').textContent=total?`${(100*good/total).toFixed(1)}%`:'–';}
function tick(r){if(r!==state.run||r.finishing)return;const e=elapsed(r),left=Math.ceil(300-e);$('clock').textContent=`${String(Math.floor(left/60)).padStart(2,'0')}:${String(left%60).padStart(2,'0')}`;$('progress').value=e;document.querySelector('.timer').classList.toggle('urgent',left<=30);updateStats(r);if(e>=300)finish(r);}
async function heartbeat(r){if(r!==state.run||r.finishing||r.composing||r.sending)return;r.sending=true;try{const d=await api('/api/progress',{id:r.id,lines:linesNow(r)});if(r===state.run&&!r.finishing){$('network').textContent='연습하는 동안 이 화면을 유지해 주세요.';}}catch{if(r===state.run&&!r.finishing)$('network').textContent='서버 연결을 확인 중입니다. 연습은 계속할 수 있어요.';}finally{r.sending=false;}}
function advance(r){if(!r||r.finishing||r.composing||r!==state.run||elapsed(r)>=300)return;const s=getCurrent(r);if(chars(s).length!==chars(targetFor(r)).length)return;r.done.push(s);r.index++;if(r.index===r.targets.length){$('sentences').textContent=r.done.length;finish(r);return;}$('typing-input').value='';render(r);heartbeat(r);}
const input=$('typing-input');
input.addEventListener('compositionstart',()=>{if(state.run){state.run.composing=true;state.run.pendingEnter=false;}});
input.addEventListener('compositionend',()=>{const r=state.run;if(!r||r.finishing)return;r.composing=false;const pending=r.pendingEnter;r.pendingEnter=false;setTimeout(()=>{if(r!==state.run||r.finishing||r.composing)return;normalizeInput(r);if(pending)advance(r);},0);});
function normalizeInput(r){const a=chars(input.value),max=chars(targetFor(r)).length;if(a.length>max){const suffix=a.slice(max).join('');input.value=a.slice(0,max).join('');if(suffix===' '){advance(r);return;}}render(r);}
input.addEventListener('input',e=>{const r=state.run;if(!r||r.finishing)return;if(e.isComposing||r.composing){render(r);return;}normalizeInput(r);});
input.addEventListener('keydown',e=>{const r=state.run;if(!r||r.finishing)return;if(e.isComposing||r.composing||e.keyCode===229){if(e.key==='Enter')r.pendingEnter=true;return;}if(e.key==='Enter'||e.key===' '){const complete=chars(getCurrent(r)).length===chars(targetFor(r)).length;if(complete){e.preventDefault();if(!e.repeat)advance(r);}else if(e.key==='Enter')e.preventDefault();}});
for(const ev of ['paste','drop','dragover','copy','cut','dragstart'])input.addEventListener(ev,e=>e.preventDefault());
$('target').addEventListener('copy',e=>e.preventDefault());$('target').addEventListener('dragstart',e=>e.preventDefault());
input.addEventListener('beforeinput',e=>{if(state.run&&elapsed(state.run)>=300){e.preventDefault();finish(state.run);return;}if(['insertFromPaste','insertFromDrop','insertFromYank'].includes(e.inputType))e.preventDefault();});
$('start-form').addEventListener('submit',async e=>{e.preventDefault();const btn=e.submitter||$('start-button');if(!selectedPassage()){notice('연습글을 하나 선택해 주세요.');return;}busy(btn,true);try{const ident={grade:$('grade').value,room:$('room').value,num:$('num').value,name:$('name').value.trim(),passage:selectedPassage()};const d=await api('/api/start',ident);const r={...ident,id:d.id,targets:d.lines,title:d.title,index:0,done:[],started:performance.now(),composing:false,finishing:false};state.run=r;$('practice-title').textContent=d.title;$('who').textContent=`${r.grade}학년 ${r.room}반 ${r.num}번 ${r.name}`;input.value='';input.disabled=false;page('practice');render(r);tick(r);r.tick=setInterval(()=>tick(r),200);r.heartbeat=setInterval(()=>heartbeat(r),3000);input.focus();}catch(err){notice(err.message);}finally{busy(btn,false);}});
async function finish(r){if(r!==state.run||r.finishing)return;r.finishing=true;clearInterval(r.tick);clearInterval(r.heartbeat);r.finalLines=linesNow(r);input.disabled=true;$('network').textContent='연습 완료! 결과를 확인하고 있어요.';await submitFinal(r);}
async function submitFinal(r){if(r!==state.run||r.cancelled||r.submitting)return;r.submitting=true;try{const d=await api('/api/finish',{id:r.id,lines:r.finalLines});if(r!==state.run)return;state.result=d;cancelRun();showResult(d);}catch(err){if(r!==state.run)return;if(err.status===409){setTimeout(()=>submitFinal(r),800);}else{$('network').textContent='결과를 제출하지 못했어요. 아래 버튼으로 다시 시도하세요.';const btn=document.createElement('button');btn.className='secondary';btn.textContent='결과 다시 제출';btn.addEventListener('click',()=>{btn.remove();submitFinal(r);});$('network').append(document.createTextNode(' '),btn);notice(err.message);}}finally{r.submitting=false;}}
function showResult(d){
  page('result');
  const improved=d.record_status==='improved',kept=d.record_status==='kept';
  $('result-icon').textContent=improved?'★':d.passed?'✓':'↻';
  $('result-icon').classList.toggle('fail',!d.passed);
  $('result-icon').classList.toggle('record-updated',improved);
  $('result-title').textContent=improved?'최고 기록 경신!':kept?'연습 완료!':d.passed?'챌린지 성공!':'한 번 더 도전해 봐요!';
  const finishText=d.completion==='text'?'연습글을 끝까지 입력했어요.':'5분 연습을 완료했어요.';
  $('result-msg').textContent=!d.passed?'정확도 90% 이상일 때만 결과가 저장돼요. 이번 기록은 저장하지 않았어요.':
    improved?`${finishText} 이전 최고 ${d.previous_cpm}타에서 ${d.cpm-d.previous_cpm}타 올랐어요. 새 최고 기록을 저장했어요!`:
    kept?`${finishText} 이번 타수는 기존 최고 기록(${d.best_cpm}타)보다 높지 않아 기존 기록을 유지했어요.`:
    `${finishText} 정확도 기준을 통과하여 최고 기록을 저장했어요.`;
  $('result-msg').classList.toggle('updated-message',improved);
  $('r-time').textContent=timeLabel(d.duration);$('r-speed').textContent=`${d.cpm}타`;
  $('r-accuracy').textContent=`${d.accuracy.toFixed(2)}%`;
  $('r-person').textContent=`${d.grade}학년 ${d.room}반 ${d.num}번 ${d.name} · ${d.title}`;$('save-card').hidden=!d.passed;
}
$('quit').addEventListener('click',()=>{if(confirm('연습을 그만두면 이번 결과는 저장되지 않아요. 그만둘까요?')){abandonRun();page('home');}});
window.addEventListener('beforeunload',e=>{if(state.run){e.preventDefault();e.returnValue='';}});
function goBoard(){const d=state.result;if(d){$('board-grade').value=d.grade;$('board-room').value=d.room;}page('board');loadBoard();}
$('result-board').addEventListener('click',goBoard);$('retry').addEventListener('click',()=>page('home'));
$('save-card').addEventListener('click',()=>{const d=state.result;if(!d?.passed)return;const c=document.createElement('canvas');c.width=1200;c.height=750;const x=c.getContext('2d');x.fillStyle='#e4f4e8';x.fillRect(0,0,c.width,c.height);x.fillStyle='#fff';x.beginPath();x.roundRect(36,36,1128,678,32);x.fill();x.textAlign='center';const txt=(s,y,size,color='#205743',bold=true)=>{x.fillStyle=color;x.font=`${bold?'bold ':''}${size}px "Malgun Gothic", "Apple SD Gothic Neo", sans-serif`;x.fillText(s,600,y,1060);};txt('초록 타자 교실',116,34);txt('타자 챌린지 성공!',203,57);txt(`${d.grade}학년 ${d.room}반 ${d.num}번 ${d.name}`,275,34);txt(d.title,326,27,'#557569',false);['평균 타수','정확도','연습 시간'].forEach((s,i)=>{const cx=252+i*348;x.fillStyle='#e6f4eb';x.beginPath();x.roundRect(cx-150,370,300,150,20);x.fill();x.fillStyle='#476b5b';x.font='bold 25px "Malgun Gothic", sans-serif';x.fillText(s,cx,420);x.fillStyle='#17694f';x.font='bold 48px "Malgun Gothic", sans-serif';x.fillText([`${d.cpm}타/분`,`${d.accuracy.toFixed(2)}%`,timeLabel(d.duration)][i],cx,482);});txt(d.submitted+' (KST)',587,23,'#557569',false);txt('꾸준한 연습이 나를 성장시켜요.',648,28);c.toBlob(blob=>{if(!blob)return;const url=URL.createObjectURL(blob),a=document.createElement('a');a.href=url;a.download=`타자챌린지_${d.grade}-${d.room}-${d.num}_${d.name}.png`;a.click();setTimeout(()=>URL.revokeObjectURL(url),1000);},'image/png');});
function hasImproved(r){return r.previous_cpm!=null&&Number(r.cpm)>Number(r.previous_cpm);}
function speedCell(r){return {text:r.cpm==null?'–':`${r.cpm}타`,badge:hasImproved(r)?`경신 +${r.cpm-r.previous_cpm}타`:''};}
function resultRow(r,cells){return {cells,improved:hasImproved(r)};}
function rows(id,values,cols){
  const el=$(id);el.replaceChildren();
  if(!values.length){const tr=document.createElement('tr'),td=document.createElement('td');td.colSpan=cols;td.textContent='표시할 기록이 없습니다.';td.className='muted';tr.append(td);el.append(tr);return;}
  values.forEach(row=>{
    const tr=document.createElement('tr'),cells=Array.isArray(row)?row:row.cells;
    if(row.improved)tr.classList.add('record-updated-row');
    cells.forEach(v=>{const td=document.createElement('td');
      if(typeof v==='object'&&v!==null){td.textContent=v.text;td.className=v.className||'';
        if(v.badge){const tag=document.createElement('span');tag.className='record-badge';tag.textContent=v.badge;td.append(tag);}
      }else td.textContent=v??'–';
      tr.append(td);
    });el.append(tr);
  });
}
function selection(prefix){const grade=$(prefix+'-grade').value,room=$(prefix+'-room').value;if(!/^(?:[1-9]|[12]\d|30)$/.test(room))throw Error('반은 1~30 사이의 숫자로 입력해 주세요.');return {grade,room};}
function query(s){return new URLSearchParams(s).toString();}
function bestClassRecords(results){
  const compare=(a,b)=>Number(b.cpm)-Number(a.cpm)||Number(b.accuracy)-Number(a.accuracy)||String(b.submitted).localeCompare(String(a.submitted))||Number(a.num)-Number(b.num);
  const best=new Map();
  for(const r of [...results].sort(compare)){
    const key=`${r.grade}/${r.room}/${Number(r.num)}`;
    if(!best.has(key))best.set(key,r);
  }
  return [...best.values()];
}
async function loadBoard(){try{
  const d=await api('/api/board?'+query(selection('board'))),best=bestClassRecords(d.results);
  rows('board-body',best.map((r,i)=>resultRow(r,[i+1,r.num,r.name,speedCell(r),`${r.accuracy.toFixed(2)}%`,timeLabel(r.duration),r.submitted])),7);
  $('board-count').textContent=`최고 기록 ${best.length}명 · 기록 경신 ${best.filter(hasImproved).length}명`+(d.roster_count?` · 명단 기준 제출 ${d.submitted_count}/${d.roster_count}명`:'');
}catch(err){notice(err.message);}}
$('board-load').addEventListener('click',loadBoard);
async function adminPage(){page('admin');try{state.teacher=(await api('/api/session')).teacher;await showAdmin();}catch(err){notice(err.message);}}
const adminTabs=['class','passages'];
async function selectAdminTab(tab,preserveRoster=false){
  if(!state.teacher||$('admin').hidden||!adminTabs.includes(tab))return;
  state.adminTab=tab;
  for(const key of adminTabs){
    const selected=key===tab,button=$('admin-tab-'+key);
    button.setAttribute('aria-selected',String(selected));button.tabIndex=selected?0:-1;
    $('admin-'+key+'-pane').hidden=!selected;
  }
  notice('');
  if(tab==='class')await loadAdmin(preserveRoster);
  else{state.adminRequest++;stopLive();await adminPassages();}
}
for(const [index,key] of adminTabs.entries()){
  const button=$('admin-tab-'+key);
  button.addEventListener('click',()=>{if(state.adminTab!==key)selectAdminTab(key,true);});
  button.addEventListener('keydown',e=>{
    let next;
    if(e.key==='ArrowRight')next=(index+1)%adminTabs.length;
    else if(e.key==='ArrowLeft')next=(index+adminTabs.length-1)%adminTabs.length;
    else if(e.key==='Home')next=0;else if(e.key==='End')next=adminTabs.length-1;else return;
    e.preventDefault();$('admin-tab-'+adminTabs[next]).focus();
    if(state.adminTab!==adminTabs[next])selectAdminTab(adminTabs[next],true);
  });
}
async function showAdmin(){
  $('login-form').hidden=state.teacher;$('admin-content').hidden=!state.teacher;
  if(state.teacher){await selectAdminTab('class');}
  else{stopLive();state.adminRequest++;state.adminLoadedClass=null;$('live-students').replaceChildren();}
}
$('login-form').addEventListener('submit',async e=>{e.preventDefault();try{await api('/api/login',{password:$('password').value});$('password').value='';state.teacher=true;await showAdmin();notice('교사 모드에 로그인했습니다.',true);}catch(err){notice(err.message);}});
$('logout').addEventListener('click',async()=>{try{await api('/api/logout',{});state.teacher=false;resetPassageForm();await showAdmin();$('roster-text').value='';$('passage-list').replaceChildren();notice('로그아웃했습니다.',true);}catch(err){notice(err.message);}});
const liveLabels={done:'완료',active:'연습 중',retry:'미완료',waiting:'미참여'};
function clearLiveDisplay(message){
  $('live-class').textContent=message;
  $('live-students').replaceChildren();
  $('live-rate').textContent='–';$('live-progress').value=0;
  $('live-total').textContent='–';
  for(const key of Object.keys(liveLabels))$('live-'+key).textContent='–';
  $('live-note').textContent='반별 조회를 눌러 현황을 확인하세요.';
  $('live-refresh').disabled=true;$('live-reset').disabled=true;
}
function stopLive(){if(state.live){clearInterval(state.live.timer);state.live=null;}}
function renderLive(d){
  $('live-class').textContent=`${d.grade}학년 ${d.room}반 · ${d.date} · ${d.roster_registered?'등록 명단 기준':`기본 1~${d.total}번 기준`}`;
  $('live-total').textContent=d.total;
  for(const key of Object.keys(liveLabels))$('live-'+key).textContent=d.counts[key];
  $('live-rate').textContent=`${Math.round(100*d.counts.done/Math.max(1,d.total))}%`;
  $('live-progress').max=Math.max(1,d.total);$('live-progress').value=d.counts.done;
  const grid=$('live-students'),frag=document.createDocumentFragment();
  for(const student of d.students){
    const card=document.createElement('div');card.className='live-student live-'+student.status;
    const number=document.createElement('strong');number.className='live-num';number.textContent=`${student.num}번`;
    const name=document.createElement('span');name.className='live-name';name.textContent=student.name||'—';
    const label=document.createElement('span');label.className='live-state';label.textContent=liveLabels[student.status];
    const top=document.createElement('div');top.className='live-card-top';top.append(number,label);
    const metrics=document.createElement('div');metrics.className='live-metrics';
    for(const [title,value] of [['평균 타수',Number.isFinite(student.cpm)?`${student.cpm}타`:'—'],['정확도',Number.isFinite(student.accuracy)?`${student.accuracy.toFixed(1)}%`:'—']]){
      const item=document.createElement('div');item.className='live-metric';
      const caption=document.createElement('span');caption.textContent=title;
      const score=document.createElement('strong');score.textContent=value;
      item.append(caption,score);metrics.append(item);
    }
    card.append(top,name,metrics);
    if(Number.isFinite(student.improved_by)&&student.improved_by>0){
      const badge=document.createElement('span');badge.className='live-record-badge';badge.textContent=`기록갱신 +${student.improved_by}타`;card.append(badge);
    }
    if(student.retrying){const retry=document.createElement('small');retry.className='live-retrying';retry.textContent='재연습 중';card.append(retry);}
    frag.append(card);
  }
  grid.replaceChildren(frag);
  $('live-note').textContent=`최근 업데이트 ${d.updated.slice(11)} · 5초마다 자동 조회`+(d.outside_count?` · 명단 범위 밖 ${d.outside_count}건 제외 (명단 확인 필요)`:'');
  $('live-refresh').disabled=false;$('live-reset').disabled=false;
}
async function refreshLive(session=state.live){
  if(!session||session!==state.live||session.busy||!state.teacher||state.adminTab!=='class'||$('admin').hidden||document.hidden)return;
  session.busy=true;
  try{
    const classKey=query(session.selection);
    const d=await api('/api/admin/live?'+classKey);
    if(session!==state.live||!state.teacher||state.adminTab!=='class'||$('admin').hidden)return;
    renderLive(d);
    // Only populate the roster editor on an explicit lookup, never during ongoing edits.
    if(session.populateRoster){
      $('roster-text').value=d.roster_registered?d.students.map(r=>`${r.num}, ${r.name}`).join('\n'):'';
      session.populateRoster=false;
    }
    state.adminLoadedClass=classKey;
  }catch(err){
    if(session!==state.live)return;
    if(err.status===403){stopLive();clearLiveDisplay('교사 로그인이 만료되었습니다.');return;}
    $('live-note').textContent='현황 조회 실패 · '+err.message+' (자동 재시도 중)';
  }finally{session.busy=false;}
}
function startLive(s,populateRoster=false){
  stopLive();clearLiveDisplay(`${s.grade}학년 ${s.room}반 현황을 불러오는 중…`);
  const session={selection:{...s},busy:false,timer:null,populateRoster};state.live=session;
  session.timer=setInterval(()=>refreshLive(session),5000);
  return refreshLive(session);
}
$('roster-text').addEventListener('input',()=>{if(state.live)state.live.populateRoster=false;});
$('live-refresh').addEventListener('click',()=>refreshLive());
$('live-reset').addEventListener('click',async()=>{
  const session=state.live;if(!session)return;
  const s=session.selection;
  if(!confirm(`${s.grade}학년 ${s.room}반의 실시간 현황만 초기화할까요? 기존 최고 기록과 CSV 데이터는 유지됩니다. 학생들이 연습을 시작하기 전에 사용하세요.`))return;
  $('live-reset').disabled=true;
  try{await api('/api/admin/live-reset',s);if(state.live===session){startLive(s);notice('실시간 현황을 초기화했습니다. 기존 최고 기록은 유지됩니다.',true);}}
  catch(err){if(state.live===session){$('live-reset').disabled=false;notice(err.message);}}
});
for(const id of ['admin-grade','admin-room'])$(id).addEventListener('input',()=>{
  stopLive();clearLiveDisplay('학급 선택이 변경되었습니다.');$('roster-text').value='';state.adminLoadedClass=null;
});
document.addEventListener('visibilitychange',()=>{if(!document.hidden)refreshLive();});
async function loadAdmin(preserveRoster=false){
  if(!state.teacher||state.adminTab!=='class'||$('admin').hidden)return;
  try{
    const s=selection('admin'),classKey=query(s);
    const populateRoster=!(preserveRoster===true&&state.adminLoadedClass===classKey);
    if(state.adminLoadedClass!==classKey)$('roster-text').value='';
    await startLive(s,populateRoster);
  }catch(err){notice(err.message);}
}
$('admin-load').addEventListener('click',()=>loadAdmin());$('export-class').addEventListener('click',()=>{try{location.href='/api/admin/export?'+query(selection('admin'));}catch(e){notice(e.message);}});$('export-all').addEventListener('click',()=>location.href='/api/admin/export');
$('roster-form').addEventListener('submit',async e=>{e.preventDefault();try{const s=selection('admin');if(!confirm(`${s.grade}학년 ${s.room}반의 기존 명단을 교체할까요?`))return;const d=await api('/api/admin/roster',{...s,text:$('roster-text').value});await loadAdmin();notice(`${d.count}명의 명단을 저장했습니다.`,true);}catch(err){notice(err.message);}});
$('clear-roster').addEventListener('click',async()=>{try{const s=selection('admin');if(!confirm(`${s.grade}학년 ${s.room}반의 명단을 삭제할까요? 제출 기록은 유지됩니다.`))return;await api('/api/admin/roster',{...s,text:'',clear:true});await loadAdmin();notice('명단을 비웠습니다.',true);}catch(err){notice(err.message);}});
$('clear-results').addEventListener('click',async()=>{try{const s=selection('admin');if(!confirm(`${s.grade}학년 ${s.room}반의 모든 제출 기록과 진행 중 연습이 삭제됩니다. CSV로 먼저 저장했나요?`))return;const d=await api('/api/admin/clear-results',s);await loadAdmin();notice(`${d.count}건의 기록을 삭제했습니다.`,true);}catch(err){notice(err.message);}});
let editingPassage=null;
function resetPassageForm(){editingPassage=null;$('passage-form').reset();$('passage-form-heading').textContent='연습글 추가';$('passage-save').textContent='연습글 추가';$('passage-cancel').hidden=true;}
function preparePassage(p,copy=false){
  editingPassage=copy?null:p.id;
  $('passage-group').value=p.grp;$('passage-title').value=copy?(p.title.slice(0,54)+' (복사)'):p.title;$('passage-text').value=p.lines.join('\n');
  $('passage-form-heading').textContent=copy?'연습글 복사하여 추가':'연습글 수정';$('passage-save').textContent=copy?'연습글 추가':'수정 저장';$('passage-cancel').hidden=false;
  $('passage-form').scrollIntoView({block:'center'});$('passage-title').focus({preventScroll:true});
}
function passageButton(text,kind,handler){const btn=document.createElement('button');btn.type='button';btn.className=kind;btn.textContent=text;btn.addEventListener('click',handler);return btn;}
async function refreshPassages(){await Promise.all([adminPassages(),loadPassages()]);}
async function adminPassages(){
  try{
    const d=await api('/api/admin/passages'),el=$('passage-list');el.replaceChildren();
    d.passages.forEach(p=>{
      const row=document.createElement('div');row.className='passage-item';
      const title=document.createElement('div'),b=document.createElement('b'),small=document.createElement('p');
      b.textContent=p.title;small.className='muted';small.textContent=`${p.builtin?'기본':'교사 등록'} · ${p.grp==='all'?'3~6':p.grp==='34'?'3~4':'5~6'}학년 · ${p.lines.length}줄 · ${p.enabled?'사용 중':'숨김'}`;title.append(b,small);
      const details=document.createElement('details'),summary=document.createElement('summary'),preview=document.createElement('textarea');summary.textContent='본문 미리보기';preview.readOnly=true;preview.rows=5;preview.value=p.lines.join('\n');preview.setAttribute('aria-label',p.title+' 본문');details.append(summary,preview);title.append(details);
      const actions=document.createElement('div');actions.className='actions';
      const toggle=passageButton(p.enabled?'숨기기':'사용하기','secondary',async()=>{busy(toggle,true);try{await api('/api/admin/passage-toggle',{id:p.id,enabled:!p.enabled});await refreshPassages();}catch(err){notice(err.message);}finally{busy(toggle,false);}});
      actions.append(passageButton(p.builtin?'복사':'수정','secondary',()=>preparePassage(p,!!p.builtin)),toggle);
      if(!p.builtin){const del=passageButton('삭제','danger',async()=>{if(!confirm(`‘${p.title}’ 연습글을 삭제할까요? 기존 학생 기록은 유지되며 연습글은 복구할 수 없습니다.`))return;busy(del,true);try{await api('/api/admin/passage-delete',{id:p.id});if(editingPassage===p.id)resetPassageForm();await refreshPassages();notice('연습글을 삭제했습니다.',true);}catch(err){notice(err.message);}finally{busy(del,false);}});actions.append(del);}
      row.append(title,actions);el.append(row);
    });
  }catch(err){notice(err.message);}
}
$('passage-cancel').addEventListener('click',resetPassageForm);
$('passage-form').addEventListener('submit',async e=>{e.preventDefault();const id=editingPassage,btn=$('passage-save');busy(btn,true);try{await api(id?'/api/admin/passage-edit':'/api/admin/passages',{id,group:$('passage-group').value,title:$('passage-title').value,text:$('passage-text').value});resetPassageForm();await refreshPassages();notice(id?'연습글을 수정했습니다.':'새 연습글을 추가했습니다.',true);}catch(err){notice(err.message);}finally{busy(btn,false);}});
$('passage-backup').addEventListener('click',()=>{window.location.href='/api/admin/passage-backup';});
$('passage-restore').addEventListener('click',()=>$('passage-backup-file').click());
$('passage-backup-file').addEventListener('change',async e=>{const f=e.target.files[0];e.target.value='';if(!f)return;try{if(f.size>250000)throw Error('250KB 이하 백업 파일을 선택해 주세요.');const data=JSON.parse(await f.text());if(!confirm('백업에서 등록 연습글을 복원할까요? 기존 글은 그대로 유지됩니다.'))return;const r=await api('/api/admin/passage-restore',data);await refreshPassages();notice(`${r.added}편을 복원했습니다. 기존 글 ${r.skipped}편은 유지했습니다.`,true);}catch(err){notice(err.message);}});
document.querySelectorAll('.nav').forEach(btn=>btn.addEventListener('click',()=>{if(state.run){if(!confirm('연습 중 화면을 이동하면 이번 결과는 저장되지 않아요. 이동할까요?'))return;abandonRun();}const t=btn.dataset.tab;if(t==='board')goBoard();else if(t==='admin')adminPage();else{page('home');loadPassages().catch(e=>notice(e.message));}}));
loadPassages().catch(e=>notice(e.message));
