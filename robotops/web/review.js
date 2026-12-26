"use strict";
let tabName='',panelRequest=0;
function goToFrame(id,k,cam){
 $('drawer').close();$('filter').value='';$('family').value='';
 choose(id,k,cam);document.querySelector('main').scrollIntoView({block:'start'});
}
function block(label,desc){
 const node=el('section');node.append(el('h2',label));if(desc)node.append(el('p',desc));$('drawerBody').append(node);return node;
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
  area.append(stats,el('p','저장된 결과 · '+new Date(item.updated*1000).toLocaleString('ko-KR')+'　 각 항목에서 처음 12개 프레임까지 이동할 수 있습니다.'));
  area.append(el('p',item.presentation_episodes==null?'이전 검사 기록입니다. 영상 표시 시각 검사가 추가되기 전 결과일 수 있습니다.':'영상 표시 시각으로 검사한 시연 '+item.presentation_episodes+'편'));
  if(item.unreadable)area.append(el('p','읽기 실패 '+item.unreadable+'편','FAIL'));
  if(item.consistent===false)area.append(el('p','세부 결과와 요약이 일치하지 않습니다. 검사 진행 상태와 결과 파일을 확인하세요.','FAIL'));
  if(item.completed<item.total)area.append(el('p','아직 완료되지 않은 검사입니다.','WARN'));
  if(item.without_digest)area.append(el('p','저장된 결과 해시가 없는 시연 '+item.without_digest+'편','WARN'));
  if(!item.issues.length&&item.consistent!==false&&item.completed===item.total)area.append(el('p','현재 기록에 실패나 경고가 없습니다.'));
  for(const r of item.issues){
   const row=el('div',undefined,'result'),detail=el('div'),buttons=el('div',undefined,'chips');
   detail.append(el('em',r.status,r.status),el('strong',' '+r.title),el('p',r.key+' · '+r.note),el('small',r.id));
   row.append(detail,buttons);area.append(row);
   if(!r.available){buttons.append(el('small','현재 목록에 없음'));continue}
   for(const k of (r.frames.length?r.frames:[null])){
    let b=el('button',k==null?'시연 열기':'#'+k);b.onclick=()=>goToFrame(r.id,k);buttons.append(b)
   }
  }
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
 const cards=el('div',undefined,'similar');s.append(cards);
 for(const r of obj.results){
  const b=el('button'),im=el('img');
  im.alt=r.title;im.loading='lazy';im.src=uri('frame',r.id)+'&cam='+encodeURIComponent(r.cam)+'&i='+r.frame;
  b.append(im,el('strong',r.family+' · '+r.similarity.toFixed(3)),el('div',r.title),el('small',r.cam+' · #'+r.frame));
  b.onclick=()=>goToFrame(r.id,r.frame,r.cam);cards.append(b);
 }
}
async function panel(which){
 if(which==='near'&&!e)return;
 stop();tabName=which;const seq=++panelRequest;
 $('drawerName').textContent={near:'비슷한 장면',review:'검토 목록',jobs:'실험 기록'}[which];
 $('drawerBody').replaceChildren(el('p','불러오는 중…'));
 if(!$('drawer').open)$('drawer').showModal();
 try{
  const obj=await get(which==='near'?uri('neighbors',e.id)+'&i='+i:'overview');
  if(seq!==panelRequest)return;
  $('drawerBody').replaceChildren();$('drawerBody').scrollTop=0;
  for(const note of obj.errors||[])$('drawerBody').append(el('p',note,'WARN'));
  ({near:renderNear,jobs:renderJobs,review:renderReview})[which](obj)
 }catch(err){if(seq===panelRequest)$('drawerBody').replaceChildren(el('p',String(err),'WARN'))}
}
for(const which of ['review','jobs','near'])$(which).onclick=()=>panel(which);
$('close').onclick=()=>$('drawer').close();
$('again').onclick=()=>panel(tabName);
