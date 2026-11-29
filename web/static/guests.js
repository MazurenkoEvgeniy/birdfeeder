'use strict';
let guestRhythmCleanup=()=>{};
function mountGuestRhythm(root,days,period){
 guestRhythmCleanup();
 let selected=Math.max(0,days.findIndex(d=>d.date===meta.today)),width=0,geometry=null;
 const minute=t=>{if(!Number.isFinite(t))return null;const d=new Date(t*1000);return d.getUTCHours()*60+d.getUTCMinutes()+180+d.getUTCSeconds()/60;};
 const minuteInDay=t=>{const m=minute(t);return m===null?null:m%1440;};
 const clock=m=>{const n=Math.round(m);return String(Math.floor(n/60)).padStart(2,'0')+':'+String(n%60).padStart(2,'0');};
 const data=days.map(d=>({...d,dawn:minuteInDay(d.dawn_at),dusk:minuteInDay(d.dusk_at),first:d.state==='future'?null:minuteInDay(d.first_at),last:d.state==='future'?null:minuteInDay(d.last_at)}));
 root.innerHTML='<div class="panel-title"><div><h2>Первый и последний гость</h2><p class="note">Время визита · МСК</p></div></div><div class="guest-rhythm-legend note"><span><i class="guest-first"></i>Первый гость</span><span><i class="guest-last"></i>Последний гость</span><span><i class="guest-bound"></i>Утренние и вечерние сумерки</span><span><i class="guest-daylight"></i>Световой день</span></div><div class="guest-rhythm-chart" tabindex="0" role="group" aria-label="Первый и последний гость по датам. Стрелки влево и вправо выбирают день."><div class="guest-rhythm-svg"></div><div class="guest-rhythm-tooltip" hidden></div></div><div class="guest-rhythm-detail" aria-live="polite"></div>';
 const graph=root.querySelector('.guest-rhythm-chart'),target=root.querySelector('.guest-rhythm-svg'),tooltip=root.querySelector('.guest-rhythm-tooltip'),detail=root.querySelector('.guest-rhythm-detail');
 function descriptions(d){return {first:d.first===null?'Нет визитов':timeAt(d.first_at),last:d.last===null?'Нет визитов':timeAt(d.last_at),sun:d.dawn===null||d.dusk===null?'Нет данных о сумерках':timeAt(d.dawn_at)+'–'+timeAt(d.dusk_at),span:d.daylight_seconds===null?'—':duration(d.daylight_seconds),state:d.state==='future'?'Будущий день':d.date===meta.today&&!d.finished?'Наблюдение ещё идёт':d.state==='partial'?'Данные за день неполные':''};}
 function show(index,visible){selected=Math.max(0,Math.min(data.length-1,index));const d=data[selected],t=descriptions(d);
  detail.innerHTML='<strong>'+esc(dateAt(d.date,true))+'</strong><span>Первый гость: '+esc(t.first)+'</span><span>Последний гость: '+esc(t.last)+'</span><span>Световой день: '+esc(t.sun)+' · '+esc(t.span)+'</span>'+(t.state?'<span class="note">'+esc(t.state)+'</span>':'');
  const guide=target.querySelector('.guest-guide');if(guide&&geometry){guide.setAttribute('x1',geometry.x(selected));guide.setAttribute('x2',geometry.x(selected));}
  tooltip.hidden=!visible;if(visible&&geometry){tooltip.innerHTML='<strong>'+esc(dateAt(d.date,true))+'</strong><span>Первый гость: '+esc(t.first)+'</span><span>Последний гость: '+esc(t.last)+'</span><span>Световой день: '+esc(t.sun)+'</span><span>Продолжительность: '+esc(t.span)+'</span>'+(t.state?'<span>'+esc(t.state)+'</span>':'');const tw=tooltip.offsetWidth;tooltip.style.left=Math.max(0,Math.min(graph.clientWidth-tw,geometry.x(selected)-tw/2))+'px';}
 }
 function draw(){
  const w=graph.clientWidth;if(w<100)return;width=w;const L=46,R=w-12,T=20,B=280,H=315,x=i=>L+(R-L)*(i+.5)/data.length;
  const times=data.flatMap(d=>[d.dawn,d.dusk,d.first,d.last]).filter(Number.isFinite);let low=times.length?Math.max(0,Math.floor(Math.min(...times)/60)*60-60):360,high=times.length?Math.min(1440,Math.ceil(Math.max(...times)/60)*60+60):1200;if(high<=low)high=low+120;
  const y=v=>B-(v-low)/(high-low)*(B-T);geometry={x,L,R};let svg='';
  // Bands and lines stop at missing dates; no invented visits or solar times.
  let segments=[],segment=[];data.forEach((d,i)=>{if(d.dawn===null||d.dusk===null){if(segment.length)segments.push(segment);segment=[];}else segment.push({d,i});});if(segment.length)segments.push(segment);
  for(const rs of segments){if(rs.length===1){const {d,i}=rs[0],half=(R-L)/data.length*.35;svg+='<rect x="'+(x(i)-half)+'" y="'+y(d.dusk)+'" width="'+half*2+'" height="'+(y(d.dawn)-y(d.dusk))+'" fill="var(--soft)"/>';}else svg+='<path d="M'+rs.map(({d,i})=>x(i)+','+y(d.dawn)).join('L')+'L'+rs.slice().reverse().map(({d,i})=>x(i)+','+y(d.dusk)).join('L')+'Z" fill="var(--soft)"/>';}
  const step=high-low>600?120:60;for(let t=low;t<=high;t+=step)svg+='<line x1="'+L+'" x2="'+R+'" y1="'+y(t)+'" y2="'+y(t)+'" stroke="var(--line)"/><text x="'+(L-8)+'" y="'+(y(t)+4)+'" text-anchor="end" fill="var(--sub)">'+clock(t)+'</text>';
  for(const key of ['dawn','dusk','first','last']){let points=[];const color=key==='first'?'var(--green)':key==='last'?'var(--guest-last)':'var(--sub)',bounds=key==='dawn'||key==='dusk';const flush=()=>{if(points.length>1)svg+='<polyline points="'+points.join(' ')+'" fill="none" stroke="'+color+'" stroke-width="'+(bounds?'1.3':'2.5')+'" '+(bounds?'stroke-dasharray="5 4"':'')+'/>';points=[];};data.forEach((d,i)=>{if(d[key]===null){flush();return;}points.push(x(i)+','+y(d[key]));if(!bounds)svg+=key==='first'?'<circle cx="'+x(i)+'" cy="'+y(d[key])+'" r="3.5" fill="'+color+'"/>':'<rect x="'+(x(i)-3.5)+'" y="'+(y(d[key])-3.5)+'" width="7" height="7" fill="'+color+'"/>';else svg+='<circle cx="'+x(i)+'" cy="'+y(d[key])+'" r="1.8" fill="'+color+'"/>';});flush();}
  data.forEach((d,i)=>{const day=Number(d.date.slice(-2)),label=period==='week'?(w<450&&i%2?'':day):i===0||day%5===0||i===data.length-1?day:'';if(label!=='')svg+='<text x="'+x(i)+'" y="306" text-anchor="middle" fill="var(--sub)">'+label+'</text>';});
  svg+='<line class="guest-guide" x1="'+x(selected)+'" x2="'+x(selected)+'" y1="'+T+'" y2="'+B+'" stroke="var(--sub)" opacity=".4"/>';
  if(!times.length)svg+='<text x="'+((L+R)/2)+'" y="150" text-anchor="middle" fill="var(--sub)">Нет данных за период</text>';
  target.innerHTML='<svg viewBox="0 0 '+w+' '+H+'" width="'+w+'" height="'+H+'" role="img" aria-label="Время первого и последнего визита. Заливка и пунктир показывают границы гражданского светового дня.">'+svg+'</svg>';show(selected,false);
 }
 function pick(e,visible=true){if(!geometry)return;const r=graph.getBoundingClientRect(),fraction=(e.clientX-r.left-geometry.L)/(geometry.R-geometry.L);show(Math.floor(fraction*data.length),visible);}
 graph.onpointermove=e=>pick(e);graph.onpointerleave=()=>{tooltip.hidden=true;};graph.onclick=e=>pick(e);graph.onfocus=()=>show(selected,true);graph.onblur=()=>{tooltip.hidden=true;};graph.onkeydown=e=>{if(['ArrowLeft','ArrowRight','Home','End'].includes(e.key)){e.preventDefault();show(e.key==='Home'?0:e.key==='End'?data.length-1:selected+(e.key==='ArrowRight'?1:-1),true);}};
 draw();const observer=new ResizeObserver(()=>{if(Math.abs(graph.clientWidth-width)>1)draw();});observer.observe(graph);guestRhythmCleanup=()=>observer.disconnect();
}
