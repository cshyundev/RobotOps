"use strict";
let tabName='',panelRequest=0;
function goToFrame(id,k,cam,reference){
 $('drawer').close();$('filter').value='';$('family').value='';
 choose(id,k,cam,reference);document.querySelector('main').scrollIntoView({block:'start'});
}
function block(label,desc){
 const node=el('section');node.append(el('h2',label));if(desc)node.append(el('p',desc));$('drawerBody').append(node);return node;
}
function frameLinks(box,report,issue){
 const size=12;
 const reference=issue.revision?{report,key:issue.key,result:issue.revision}:null;
 if(!issue.count){
  const open=el('button','시연 열기');
  open.disabled=!issue.available;
  open.onclick=()=>goToFrame(issue.id,null,null,reference);
  box.append(open);
  return
 }
 function draw(page){
  const links=el('div',undefined,'frameLinks');
  for(const frame of page.frames){
   const b=el('button','#'+frame);
   b.disabled=!page.available;
   b.onclick=()=>goToFrame(page.id,frame,null,reference);
   links.append(b)
  }
  box.replaceChildren(links);
  if(page.count<=size||!page.revision)return;
  const start=page.frame_offset,end=start+page.frames.length;
  const pager=el('div',undefined,'framePager');
  const info=el('small',(start+1)+'–'+end+' / '+page.count);
  info.setAttribute('aria-live','polite');
  function control(label,offset){
   const b=el('button',label);
   b.disabled=offset<0||offset>=page.count||offset===start;
   b.onclick=async()=>{
    for(const btn of pager.querySelectorAll('button'))btn.disabled=true;
    info.textContent='조회 중…';
    const query=new URLSearchParams({...reference,id:page.id,offset});
    try{
     const next=await get('issue-frames?'+query);
     if(pager.isConnected)draw(next)
    }catch(err){
     if(pager.isConnected)box.replaceChildren(el('p',String(err)+' · 목록을 새로고침하세요.','WARN'))
    }
   };
   return b
  }
  pager.append(control('처음',0),control('이전',start-size),info,control('다음',start+size),control('마지막',Math.floor((page.count-1)/size)*size));
  box.append(pager)
 }
 draw(issue)
}
function findingList(area,chosen,items){
 const tools=el('div',undefined,'issueTools'),q=el('input'),status=el('select'),count=el('small');
 q.id='issueQuery';q.type='search';q.placeholder='시연 ID·제목·검사명 검색';q.setAttribute('aria-label','검토 목록 검색');
 status.id='issueStatus';status.setAttribute('aria-label','검사 상태');
 for(const [value,name] of [['','모든 상태'],['FAIL','실패'],['WARN','경고']])status.add(new Option(name,value));
 count.setAttribute('aria-live','polite');
 tools.append(q,status,count);area.append(tools);
 const entries=items.map(r=>{
  const row=el('div',undefined,'result'),detail=el('div'),buttons=el('div',undefined,'chips');
  detail.append(el('em',r.status,r.status),el('strong',' '+r.title),el('p',r.key+' · '+r.note),el('small',r.id+(r.count?'　·　문제 '+r.count.toLocaleString()+'행':'')));
  row.append(detail,buttons);area.append(row);
  if(!r.available)detail.append(el('p','현재 목록에 없음','WARN'));
  frameLinks(buttons,chosen,r);
  return {row,status:r.status,text:[r.id,r.title,r.key,r.note].join(' ').toLowerCase()}
 });
 function filter(){
  const query=q.value.trim().toLowerCase();
  let found=0;
  for(const entry of entries){
   entry.row.hidden=(status.value!==''&&entry.status!==status.value)||!entry.text.includes(query);
   if(!entry.row.hidden)found++
  }
  count.textContent=found+' / '+entries.length+'건'
 }
 q.oninput=filter;status.onchange=filter;filter()
}
function renderReview(obj){
 const entries=Object.entries(obj.reports);
 if(!entries.length){block('저장된 검사가 없습니다.','Validation 폴더에 audit 결과를 저장한 다음 새로고침하세요.');return}
 const bar=el('div',undefined,'switch');
 $('drawerBody').append(bar);
 const area=el('div');$('drawerBody').append(area);
 function draw(chosen){
  area.replaceChildren();
  [...bar.children].forEach(b=>b.classList.toggle('current',b.dataset.key===chosen));
  const item=obj.reports[chosen],stats=el('div',undefined,'stats');
  for(const [label,num] of [['검사한 시연',item.completed+' / '+item.total],['검사한 행',item.rows.toLocaleString()],['실패 항목',item.checks.FAIL||0],['경고 항목',item.checks.WARN||0]]){
    let tile=el('div');tile.append(el('small',label),el('b',num));stats.append(tile)
  }
  area.append(stats,el('p','저장된 결과 · '+new Date(item.updated*1000).toLocaleString('ko-KR')+'　 문제 행을 누르면 해당 시연으로 이동합니다.'));
  area.append(el('p',item.presentation_episodes==null?'이전 검사 기록입니다. 영상 표시 시각 검사가 추가되기 전 결과일 수 있습니다.':'영상 표시 시각으로 검사한 시연 '+item.presentation_episodes+'편'));
  if(item.unreadable)area.append(el('p','읽기 실패 '+item.unreadable+'편','FAIL'));
  if(item.consistent===false)area.append(el('p','세부 결과와 요약이 일치하지 않습니다. 검사 진행 상태와 결과 파일을 확인하세요.','FAIL'));
  if(item.completed<item.total)area.append(el('p','아직 완료되지 않은 검사입니다.','WARN'));
  if(item.without_digest)area.append(el('p','저장된 결과 해시가 없는 시연 '+item.without_digest+'편','WARN'));
  if(!item.issues.length&&item.consistent!==false&&item.completed===item.total)area.append(el('p','현재 기록에 실패나 경고가 없습니다.'));
  if(item.issues.length)findingList(area,chosen,item.issues)
 }
 for(const [key,r] of entries){
  const b=el('button',r.deep?'전체 디코딩':'기본 검사');b.dataset.key=key;b.onclick=()=>draw(key);bar.append(b);
 }
 draw(entries[0][0]);
}
function renderJobs(obj){
 if(!obj.jobs.length)block('아직 실행한 작업이 없습니다.','robotctl submit으로 작업을 시작할 수 있습니다.');
 for(const j of obj.jobs){
  const s=block(j.title||j.id,j.id+' · '+j.status+' · '+j.step+' / '+j.total+' 단계 · '+new Date(j.created).toLocaleString('ko-KR'));
  if(j.error)s.append(el('p',j.error,'FAIL'));
  for(const m of j.outputs){
   const b=el('button',m.task+' · '+m.device+(m.cache_hit?' · 캐시':'')+' ↗');
   b.title=m.episode+' #'+m.frames[0];b.onclick=()=>goToFrame(m.episode,m.frames[0],m.camera);
   b.disabled=!catalog.some(x=>x.id===m.episode);s.append(b);
   if(m.task==='segment'&&Array.isArray(m.foreground_pixels)){
    const empty=m.frames.filter((_,k)=>m.foreground_pixels[k]===0);
    if(empty.length){
     const open=el('button','빈 마스크 '+empty.length+' / '+m.frames.length+' · #'+empty[0]+' ↗','WARN');
     open.disabled=b.disabled;open.onclick=()=>goToFrame(m.episode,empty[0],m.camera);s.append(open);
    }
   }
  }
 }
}
function renderNear(obj){
 const ref=obj.reference;
 const s=block('기준 프레임 #'+ref.frame,ref.cam+' · 현재 위치에서 가장 가까운 색인 프레임을 사용합니다. 점수는 DINOv2 코사인 유사도입니다.');
 for(const note of obj.warnings||[])s.append(el('p',note,'WARN'));
 const cards=el('div',undefined,'similar');s.append(cards);
 for(const r of obj.results){
  const b=el('button'),im=el('img');
  im.alt=r.title;im.loading='lazy';
  im.onerror=()=>{
   b.disabled=true;
   b.replaceChildren(el('strong','영상 읽기 실패','WARN'),el('div',r.title),el('small',r.cam+' · #'+r.frame),el('p','결과를 새로고침하세요.'))
  };
  im.src=uri('frame',r.id)+'&cam='+encodeURIComponent(r.cam)+'&i='+r.frame+'&rev='+r.revision;
  b.append(im,el('strong',r.family+' · '+r.similarity.toFixed(3)),el('div',r.title),el('small',r.cam+' · #'+r.frame));
  b.onclick=()=>goToFrame(r.id,r.frame,r.cam,{rev:r.revision});cards.append(b);
 }
}
async function panel(which){
 if(which==='near'&&!e)return;
 stop();tabName=which;const seq=++panelRequest;
 $('drawerName').textContent={near:'비슷한 장면',review:'검토 목록',jobs:'실험 기록'}[which];
 $('drawerBody').replaceChildren(el('p','불러오는 중…'));
 if(!$('drawer').open)$('drawer').showModal();
 try{
  const obj=await get(which==='near'?uri('neighbors',e.id)+'&i='+i+'&rev='+e.revision:'overview');
  if(seq!==panelRequest)return;
  $('drawerBody').replaceChildren();$('drawerBody').scrollTop=0;
  for(const note of obj.errors||[])$('drawerBody').append(el('p',note,'WARN'));
  ({near:renderNear,jobs:renderJobs,review:renderReview})[which](obj)
 }catch(err){if(seq===panelRequest)$('drawerBody').replaceChildren(el('p',String(err),'WARN'))}
}
for(const which of ['review','jobs','near'])$(which).onclick=()=>panel(which);
$('close').onclick=()=>$('drawer').close();
$('again').onclick=()=>panel(tabName);
