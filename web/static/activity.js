'use strict';
let activitySelection=null;
const ACTIVITY_LEVELS=8;
function activityScale(cells){
 const eligible=cells.filter(c=>['complete','partial'].includes(c.state)&&Number.isFinite(c.rate)&&c.rate>=0);
 const maximum=Math.max(0,...eligible.map(c=>c.rate));
 return {maximum,thresholds:Array.from({length:ACTIVITY_LEVELS+1},(_,i)=>maximum*i/ACTIVITY_LEVELS),level:value=>!Number.isFinite(value)||value<=0||maximum===0?0:Math.min(ACTIVITY_LEVELS,Math.ceil(value/maximum*ACTIVITY_LEVELS))};
}
function activityDayParts(hours){
 const cuts=[0,Math.floor(hours.length/3),Math.floor(hours.length*2/3),hours.length];
 return ['Утро','День','Вечер'].map((name,i)=>({name,hours:hours.slice(cuts[i],cuts[i+1])}));
}
function activityPartSummary(cells){
 const count=cells.reduce((s,c)=>s+c.count,0),seconds=cells.reduce((s,c)=>s+c.observed_seconds,0),observed=cells.reduce((s,c)=>s+c.observed_count,0);
 const relevant=cells.filter(c=>c.state!=='outside');
 const state=!relevant.length?'outside':relevant.every(c=>c.state==='future')?'future':seconds>0?(relevant.every(c=>c.state==='complete')?'complete':'partial'):relevant.some(c=>c.state==='unknown_sun')?'unknown_sun':'no_data';
 return {count,observed_seconds:seconds,rate:seconds>=1800?observed*3600/seconds:null,state};
}
function mountActivityMobile(host,data,initial,onSelect){
 if(!initial)return ()=>{};
 const parts=activityDayParts(data.hours),month=data.month,monthDays=data.days.length;
 const weekday=new Intl.DateTimeFormat('ru-RU',{weekday:'short',timeZone:'Europe/Moscow'});
 const clock=h=>String(h).padStart(2,'0')+':00';
 const dayNumber=date=>Number(date.slice(-2));
 const monday=date=>{const n=new Date(date+'T12:00:00Z').getUTCDay();return dayNumber(date)-(n+6)%7};
 const partFor=hour=>Math.max(0,parts.findIndex(p=>p.hours.includes(hour)));
 const ui={date:initial.date,hour:initial.hour,part:partFor(initial.hour),week:monday(initial.date)};
 const buckets=data.days.map(d=>({date:d.date,parts:parts.map(p=>activityPartSummary(d.cells.filter(c=>p.hours.includes(c.hour))))}));
 const scale=activityScale(buckets.flatMap(d=>d.parts));
 const maxDay=month===meta.today.slice(0,7)?dayNumber(meta.today):monthDays;
 function selectedCells(){const day=data.days.find(d=>d.date===ui.date);return day?day.cells.filter(c=>parts[ui.part].hours.includes(c.hour)):[]}
 function pick(date,part,hour){
  const day=data.days.find(d=>d.date===date);if(!day)return;
  const cells=day.cells.filter(c=>parts[part].hours.includes(c.hour));
  const cell=cells.find(c=>c.hour===hour)||cells.find(c=>c.count>0)||cells.find(c=>c.observed_seconds>0)||cells.find(c=>!['future','outside'].includes(c.state))||cells[0];
  if(!cell)return;
  ui.date=date;ui.part=part;ui.hour=cell.hour;draw();onSelect({...cell,date});
 }
 function draw(){
  const visible=buckets.filter(d=>dayNumber(d.date)>=ui.week&&dayNumber(d.date)<ui.week+7);
  const labelStart=Math.max(1,ui.week),labelEnd=Math.min(monthDays,ui.week+6);
  const rows=visible.map(d=>'<div class="activity-mobile-row"><span class="activity-mobile-day">'+dayNumber(d.date)+'<small>'+esc(weekday.format(new Date(d.date+'T12:00:00Z')))+'</small></span>'+d.parts.map((p,i)=>{
   const disabled=d.date>meta.today||['outside','future'].includes(p.state),missing=['no_data','unknown_sun'].includes(p.state),label=disabled?'Впереди / вне светового дня':missing?(p.count?p.count+' визитов; нет подтверждённых наблюдений':'Нет данных'):p.count+' визитов';
   return '<button type="button" class="activity-mobile-cell level-'+scale.level(p.rate)+' state-'+p.state+'" data-mobile-date="'+d.date+'" data-mobile-part="'+i+'" '+(disabled?'disabled':'')+' aria-pressed="'+(d.date===ui.date&&i===ui.part)+'" aria-label="'+esc(dateAt(d.date)+', '+parts[i].name+': '+label)+'">'+(disabled?'—':missing&&!p.count?'·':p.count)+'</button>';
  }).join('')+'</div>').join('');
  const hourly=selectedCells().map(c=>{const disabled=['future','outside'].includes(c.state),missing=['no_data','unknown_sun'].includes(c.state)&&!c.count;return '<button type="button" class="activity-mobile-hour" data-mobile-hour="'+c.hour+'" '+(disabled?'disabled':'')+' aria-pressed="'+(c.hour===ui.hour)+'" aria-label="'+esc(clock(c.hour)+'–'+clock(c.hour+1)+': '+(disabled?'Впереди / вне светового дня':missing?'Нет данных':c.count+' визитов'))+'"><small>'+clock(c.hour)+'–'+clock(c.hour+1)+'</small><strong>'+(disabled||missing?'—':c.count)+'</strong><span>'+(disabled?'впереди':missing?'нет данных':'визитов')+'</span></button>'}).join('');
  host.innerHTML='<p class="note activity-mobile-help">Выберите день и часть дня, затем нажмите на час — его статистика появится ниже.</p><section class="panel activity-mobile-map"><div class="activity-mobile-week"><button type="button" class="button secondary" data-mobile-week="-7" aria-label="Предыдущая неделя карты" '+(ui.week<=1?'disabled':'')+'>←</button><strong>'+labelStart+'–'+labelEnd+' '+esc(dateAt(ui.date).replace(/^\d+\s*/,''))+'</strong><button type="button" class="button secondary" data-mobile-week="7" aria-label="Следующая неделя карты" '+(ui.week+7>maxDay?'disabled':'')+'>→</button></div><div class="activity-mobile-row activity-mobile-header"><span>День</span>'+parts.map(p=>'<span>'+p.name+'<small>'+(p.hours.length?clock(p.hours[0])+'–'+clock(p.hours.at(-1)+1):'—')+'</small></span>').join('')+'</div>'+rows+'<div class="activity-mobile-legend note"><span>Меньше</span>'+Array.from({length:8},(_,i)=>'<i class="activity-swatch level-'+(i+1)+'" aria-hidden="true"></i>').join('')+'<span>Больше</span></div><p class="note subheading">Число — визиты. Цвет — визиты/ч наблюдения.'+(scale.maximum?' Максимум '+new Intl.NumberFormat('ru-RU',{maximumFractionDigits:1}).format(scale.maximum)+' визитов/ч.':'')+'</p><p class="note subheading">· Нет данных · штриховка — неполный период</p></section><section class="activity-mobile-hours"><h2>'+esc(dateAt(ui.date))+' · выберите час</h2><div class="activity-mobile-hourgrid">'+hourly+'</div></section>';
 }
 host.addEventListener('click',event=>{
  const b=event.target.closest('button');if(!b||b.disabled)return;
  if(b.dataset.mobileDate){pick(b.dataset.mobileDate,+b.dataset.mobilePart);return}
  if(b.dataset.mobileHour!==undefined){pick(ui.date,ui.part,+b.dataset.mobileHour);return}
  if(b.dataset.mobileWeek){
   const next=ui.week+(+b.dataset.mobileWeek),date=data.days.find(d=>dayNumber(d.date)>=Math.max(1,next)&&dayNumber(d.date)<next+7);
   if(!date)return;ui.week=next;pick(date.date,ui.part);
  }
 });
 draw();
 return cell=>{if(cell.date===ui.date&&cell.hour===ui.hour)return;ui.date=cell.date;ui.hour=cell.hour;ui.part=partFor(cell.hour);ui.week=monday(cell.date);draw()};
}

async function renderActivity(month,gen,prefetched){
 if(!/^\d{4}-\d{2}$/.test(month))month=meta.today.slice(0,7);
 const data=prefetched??await api('activity?month='+encodeURIComponent(month));if(gen!==pageGeneration)return;
 const monthName=new Intl.DateTimeFormat('ru-RU',{month:'long',year:'numeric',timeZone:'Europe/Moscow'}).format(new Date(month+'-01T12:00:00Z'));
 const candidates=data.days.flatMap(d=>d.cells.map(c=>({...c,date:d.date})));
 const scale=activityScale(candidates),formatRate=value=>new Intl.NumberFormat('ru-RU',{maximumFractionDigits:0}).format(value);
 const legend='<span><i class="activity-swatch level-0" aria-hidden="true"></i>0</span>'+(scale.maximum>0?scale.thresholds.slice(1).map((upper,index)=>{const lower=scale.thresholds[index];return '<span title="'+esc('Больше '+formatRate(lower)+', до '+formatRate(upper)+' включительно')+'"><i class="activity-swatch level-'+(index+1)+'" aria-hidden="true"></i>'+esc(index===0?'до '+formatRate(upper):formatRate(lower)+'–'+formatRate(upper))+'</span>'}).join('')+'<span>визитов/ч</span>':'<span>Пока нет положительных значений для цветовой шкалы</span>');
 let selected=candidates.find(c=>activitySelection&&c.date===activitySelection.date&&c.hour===activitySelection.hour);
 if(!selected&&window.matchMedia('(max-width:850px)').matches){
  const day=month===meta.today.slice(0,7)?data.days.find(d=>d.date===meta.today):[...data.days].reverse().find(d=>d.date<=meta.today&&d.cells.some(c=>c.count||c.observed_seconds));
  if(day){const cell=day.cells.find(c=>c.count>0)||day.cells.find(c=>c.observed_seconds>0)||day.cells.find(c=>!['future','outside'].includes(c.state))||day.cells[0];if(cell)selected={...cell,date:day.date}}
 }
 if(!selected)selected=candidates.find(c=>c.count>0)||candidates.find(c=>c.observed_seconds>0)||candidates.find(c=>c.date===meta.today)||candidates[0];
 activitySelection=selected?{date:selected.date,hour:selected.hour}:null;let selectionGeneration=0,mobileUpdate=()=>{};
 const cellLabel=(date,c)=>dateAt(date)+', '+String(c.hour).padStart(2,'0')+':00 · '+c.count+' визитов · наблюдение '+duration(c.observed_seconds)+(c.state==='unknown_sun'?' · время сумерек неизвестно':c.state==='future'?' · будущий час':c.state==='outside'?' · вне светового дня':'');
 app.innerHTML=activityModes('heatmap',month===meta.today.slice(0,7)?meta.today:month+'-01')+'<div class="heading"><div><h1>Когда прилетают птицы</h1><p class="muted">Активность по дням и часам · московское время</p></div><div class="calendar-controls activity-month"><button class="button secondary" id="activity-prev" aria-label="Предыдущий месяц">←</button><label><span class="note">Месяц </span><input type="month" id="activity-month" value="'+month+'" max="'+meta.today.slice(0,7)+'"></label><button class="button secondary" id="activity-next" aria-label="Следующий месяц" '+(month>=meta.today.slice(0,7)?'disabled':'')+'>→</button></div></div><div class="activity-layout"><div class="activity-mobile" id="activity-mobile"></div><section class="panel activity-map"><div class="panel-title"><h2>'+esc(monthName)+'</h2><span class="note">Визитов в час наблюдения</span></div><div class="activity-scroll"><table class="activity-table" aria-label="Тепловая карта: даты по строкам, часы по столбцам"><thead><tr><th scope="col">Дата</th>'+data.hours.map(h=>'<th scope="col">'+String(h).padStart(2,'0')+':00</th>').join('')+'</tr></thead><tbody>'+data.days.map(d=>'<tr><th scope="row">'+Number(d.date.slice(-2))+' <span class="note">'+new Intl.DateTimeFormat('ru-RU',{weekday:'short',timeZone:'Europe/Moscow'}).format(new Date(d.date+'T12:00:00+03:00'))+'</span></th>'+d.cells.map(c=>{const level=scale.level(c.rate);return '<td><button type="button" class="activity-cell level-'+level+' state-'+c.state+(c.rate===null&&c.observed_seconds?' short-observation':'')+'" data-date="'+d.date+'" data-hour="'+c.hour+'" aria-pressed="false" aria-label="'+esc(cellLabel(d.date,c))+'" title="'+esc(cellLabel(d.date,c))+'">'+(c.state==='no_data'||c.state==='unknown_sun'?'<span aria-hidden="true">·</span>':'')+'</button></td>'}).join('')+'</tr>').join('')+'</tbody></table></div><div class="activity-legend activity-scale" aria-label="Цветовая шкала выбранного месяца">'+legend+'</div><div class="activity-legend note"><span><i class="activity-swatch state-no_data"></i> Нет данных</span><span><i class="activity-swatch state-partial"></i> Неполный час</span><span><i class="activity-swatch state-future"></i> Впереди / вне светового дня</span></div></section><aside class="panel activity-detail" id="activity-detail" aria-live="polite"></aside></div>';
 function detail(cell){
  activitySelection={date:cell.date,hour:cell.hour};selectionGeneration++;
  const states={complete:'Полный час',partial:'Неполный час',no_data:'Нет данных',unknown_sun:'Неизвестны сумерки',future:'Будущий час',outside:'Вне светового дня'};
  const label=cell.state==='future'?'Впереди':cell.state==='outside'?'Вне периода':cell.count+' визитов';
  document.getElementById('activity-detail').innerHTML='<p class="note">ВЫБРАННЫЙ ЧАС</p><h2 class="subheading">'+esc(dateAt(cell.date))+'</h2><p class="muted">'+String(cell.hour).padStart(2,'0')+':00–'+String(cell.hour+1).padStart(2,'0')+':00</p><div class="number section">'+esc(label)+'</div><p class="note">'+(cell.rate===null?'Интенсивность не рассчитана':new Intl.NumberFormat('ru-RU',{maximumFractionDigits:1}).format(cell.rate)+' визитов / час наблюдения')+'</p><div class="kv"><span>Наблюдение</span><span>'+esc(duration(cell.observed_seconds))+'</span></div><div class="kv"><span>Средняя температура</span><span>'+esc(tempValue(cell.temperature_average))+'</span></div><div class="kv"><span>Полнота данных</span><span>'+esc(states[cell.state])+'</span></div>'+(cell.observed_count!==cell.count?'<p class="note subheading">Из '+cell.count+' визитов '+cell.observed_count+' попали в подтверждённые периоды наблюдения.</p>':'')+(cell.count?'<button class="button activity-open section" id="activity-open">Визиты за этот час →</button><div id="activity-visits"></div>':'')+(cell.state==='no_data'||cell.state==='unknown_sun'?'<p class="note section">Отсутствие наблюдений не означает, что птицы не прилетали.</p>':'');
  app.querySelectorAll('.activity-cell').forEach(b=>b.setAttribute('aria-pressed',String(b.dataset.date===cell.date&&+b.dataset.hour===cell.hour)));
  mobileUpdate(cell);
  const open=document.getElementById('activity-open');if(open)open.onclick=async()=>{
   const sg=selectionGeneration;open.disabled=true;let loaded=0;
   async function load(){
    try{const result=await api('hour?date='+cell.date+'&hour='+cell.hour+'&offset='+loaded);if(gen!==pageGeneration||sg!==selectionGeneration)return;
     const container=document.getElementById('activity-visits');container.querySelector('.activity-more')?.remove();container.insertAdjacentHTML('beforeend',visitRows(result.visits));loaded+=result.visits.length;open.hidden=true;
     if(result.has_more){const more=document.createElement('button');more.className='button secondary activity-more';more.textContent='Ещё визиты';more.onclick=()=>{more.disabled=true;load()};container.append(more)}
    }catch(e){if(gen!==pageGeneration||sg!==selectionGeneration)return;open.hidden=false;open.disabled=false;open.textContent='Повторить загрузку';document.querySelector('.activity-more')?.remove()}
   }await load();
  };
 }
 app.querySelector('.activity-table').addEventListener('click',e=>{const b=e.target.closest('button[data-date]');if(b)detail(candidates.find(c=>c.date===b.dataset.date&&c.hour===+b.dataset.hour))});
 if(selected)detail(selected);
 mobileUpdate=mountActivityMobile(document.getElementById('activity-mobile'),data,selected,detail);
 const move=n=>{const d=new Date(month+'-01T12:00:00Z');d.setUTCMonth(d.getUTCMonth()+n);location.hash='/activity/'+d.toISOString().slice(0,7)};
 document.getElementById('activity-prev').onclick=()=>move(-1);document.getElementById('activity-next').onclick=()=>move(1);document.getElementById('activity-month').onchange=e=>{if(e.target.value)location.hash='/activity/'+e.target.value};
}
