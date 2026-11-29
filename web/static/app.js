'use strict';
const app=document.getElementById('app'), syncStatus=document.getElementById('sync-status');
let meta=null, activeDay=null, renderedVisits=[], pageGeneration=0;
let temperatureChartCleanup=()=>{};
let dayCalendarCleanup=()=>{};
let monthCalendarCleanup=()=>{};
let metaFetchedAt=0, metaRequest=null;
async function refreshMeta(force=false){
 if(!force&&meta&&Date.now()-metaFetchedAt<60000)return meta;
 if(!metaRequest)metaRequest=api('meta').then(value=>{meta=value;metaFetchedAt=Date.now();return value}).finally(()=>{metaRequest=null});
 return metaRequest;
}
const esc=x=>String(x??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const timeAt=(s,seconds=false)=>s==null?'—':new Intl.DateTimeFormat('ru-RU',{timeZone:'Europe/Moscow',hour:'2-digit',minute:'2-digit',...(seconds?{second:'2-digit'}:{})}).format(new Date(s*1000));
const dateAt=(d,year=false)=>new Intl.DateTimeFormat('ru-RU',{day:'numeric',month:'long',...(year?{year:'numeric'}:{}),timeZone:'Europe/Moscow'}).format(new Date(d+'T12:00:00+03:00'));
const duration=s=>{if(s==null)return '—';s=Math.round(s);if(s<60)return s+' сек';if(s<3600)return Math.floor(s/60)+' мин '+(s%60?String(s%60).padStart(2,'0')+' сек':'');return Math.floor(s/3600)+' ч '+Math.floor(s%3600/60)+' мин'};
const shiftDate=(d,n)=>{const v=new Date(d+'T12:00:00Z');v.setUTCDate(v.getUTCDate()+n);return v.toISOString().slice(0,10)};
const dayHref=d=>'#/day/'+encodeURIComponent(d);
async function api(path){const r=await fetch('/api/'+path,{cache:'no-store'});if(!r.ok)throw Error('Сервер временно недоступен');return r.json()}
function routeDataPath(route){
 const parts=route.split('/');
 if(route.startsWith('/activity')){
  if(['week','month'].includes(parts[2]))return 'trends?period='+parts[2]+(parts[3]?'&anchor='+encodeURIComponent(parts[3]):'');
  return 'activity'+(/^\d{4}-\d{2}$/.test(parts[2]||'')?'?month='+encodeURIComponent(parts[2]):'');
 }
 if(route.startsWith('/calendar'))return 'calendar'+(/^\d{4}-\d{2}$/.test(parts[2]||'')?'?month='+encodeURIComponent(parts[2]):'');
 if(route.startsWith('/visit/'))return 'visit/'+encodeURIComponent(decodeURIComponent(route.slice(7)));
 return route.startsWith('/day/')?'day/'+encodeURIComponent(route.slice(5)):'day';
}
function freshness(){if(!meta?.synced_at){syncStatus.textContent='Данные с контроллера ещё не получены';return}const ago=Math.max(0,Date.now()/1000-meta.synced_at);syncStatus.textContent=ago>180?'Нет свежих данных · последнее обновление '+timeAt(meta.synced_at):'Обновлено в '+timeAt(meta.synced_at,true)+' МСК';syncStatus.classList.toggle('error',ago>180)}
function badge(day){if(!day.solar)return '<span class="badge warning">Период сумерек пока не рассчитан</span>';if(day.coverage.state==='not_started')return '<span class="badge">Световой день ещё не начался</span>';return '<span class="badge">'+(day.finished?'Световой день завершён':'Собираем визиты')+'</span>'}
function coverageNote(day){const c=day.coverage;if(c.state==='no_data')return '<div class="coverage">'+(day.total?'Записи визитов сохранены, но полнота наблюдений за этот день не подтверждена. Сравнение со вчерашним днём недоступно.':'Нет подтверждённых данных о работе сборщика за этот период. Это не означает, что птицы не прилетали.')+'</div>';if(c.state==='partial')return '<div class="coverage">Данные за день неполные. Неподтверждённый период — '+duration(c.gap_seconds)+'. Сравнение с другими днями недоступно.</div>';if(c.state==='unknown_sun')return '<div class="coverage">Время сумерек за этот день ещё не получено. Пока показаны события за календарный день.</div>';return ''}
function comparison(day){const c=day.comparison;if(!c)return 'Нет полного дня для сравнения';return(c.delta>0?'+':'')+c.delta+' ко вчерашнему дню'+(c.percent!==null?' · '+(c.percent>0?'+':'')+c.percent+'%':'')}
function stats(day,detail=false){const daylight=day.solar?duration(day.solar.dusk_at-day.solar.dawn_at):'—';return '<div class="stats'+(!detail?' stats-overview':'')+'"><section class="stat"><p class="label">Визитов за день</p><div class="number">'+day.total+'</div><p class="label">'+esc(comparison(day))+'</p></section><section class="stat"><p class="label">'+(detail?'Самый долгий перерыв':'Время на видео')+'</p><div class="number">'+esc(detail?duration(day.longest_gap?.seconds):duration(day.duration_seconds))+'</div><p class="label">'+(detail?(day.longest_gap?timeAt(day.longest_gap.start)+' — '+timeAt(day.longest_gap.end):'Между завершёнными визитами'):'Опубликовано роликов: '+day.published_count)+'</p></section><section class="stat"><p class="label">Световой день</p><div class="number">'+esc(daylight)+'</div><p class="label">'+(day.solar?timeAt(day.solar.dawn_at)+' — '+timeAt(day.solar.dusk_at)+' · МСК':'От утренних до вечерних сумерек')+'</p></section>'+(!detail?'<section class="stat"><p class="label">Сейчас возле кормушки</p><div class="number">'+esc(tempValue(day.temperature?.current?.temperature_c))+'</div><p class="label">'+(day.temperature?.current?'Измерено в '+timeAt(day.temperature.current.observed_at):'Свежего измерения нет')+'</p></section>':'')+'</div>'}
function aiDetails(v){
 const a=v.ai||{},names=(a.species||[]).map(s=>esc(s.russian_name));
 if(names.length)return '<p class="subheading">'+names.join(', ')+'</p><p class="note subheading">Вид предварительно определён по нескольким кадрам. Возможны ошибки; число отдельных птиц не подсчитывается.</p>';
 const reasons={prompt_disagreement:'Варианты проверки вида не согласовались. Вид не подтверждён.',model_runtime_invalidated:'Прежнее определение отменено после исправления модели. Нужен повторный анализ.',no_video:'Для этого визита видео не записано.',source_video_unavailable:'Исходное видео недоступно для распознавания.',no_bird_detection:'На выбранных кадрах детектор не нашёл птицу.',low_confidence:'Птица найдена, но сходство с известными видами недостаточно уверенное.',insufficient_evidence:'Недостаточно уверенных кадров для подтверждения вида.',conflicting_species:'На разных кадрах получились разные кандидаты. Вид не подтверждён.',insufficient_frames:'Недостаточно подходящих кадров для распознавания.',frame_extraction_failed:'Не удалось подготовить кадры из видео.'};
 const messages={queued:'Кадры отправлены на распознавание.',unknown:'Вид не определён: недостаточно уверенного совпадения на нескольких кадрах.',skipped_night:'Ночной ролик: определение вида пропущено.',expired:'Кадры устарели до завершения обработки.',failed:'Обработка не завершилась. Вид не определён.',unavailable:'Исходное видео для распознавания недоступно.'};
 return '<p class="note subheading">'+esc(reasons[a.reason]||messages[a.status]||(v.legacy?'Для этого старого визита нет доступных кадров для анализа.':v.clips?.length?'Ожидаем обработку видеозаписи.':'Для этого визита отдельная видеозапись не сохранена.'))+'</p>'+(a.diagnostics?.selected_frames!==undefined?'<p class="note subheading">Проверено кадров: '+a.diagnostics.selected_frames+' · птица найдена на '+(a.diagnostics.bird_frames||0)+'.</p>':'');
}
function speciesPanel(day){return day.species_summary?.length?'<section class="panel section"><h2>Какие виды прилетали</h2><div class="facts">'+day.species_summary.map(s=>'<div>'+esc(s.russian_name)+'<strong>'+s.visits+' визитов</strong></div>').join('')+'</div><p class="note section">Виды предварительно определены по кадрам. Один вид может встречаться во многих визитах; это не число отдельных птиц.</p></section>':''}

function preview(image=true){if(image&&meta.image_at)return '<div class="photo has-image"><img src="/api/image/latest.jpg?v='+meta.image_at+'" alt="Кадр из последнего записанного визита" loading="lazy"></div>';return '<div class="photo"><span class="photo-symbol" aria-hidden="true">п</span><span>Ждём следующего гостя</span><small class="note">Кадр появится после новой видеозаписи</small></div>'}
function visitProcessingLabel(v){
 const a=v.ai||{},names=[...new Set((a.species||[]).map(s=>s.russian_name).filter(n=>typeof n==='string'&&n.trim()))].join(', ');
 if(a.status==='identified'&&names)return 'Обработано · '+names;
 if(a.reason==='model_runtime_invalidated')return 'Нужна повторная обработка';
 if(a.status==='unknown'){
  if(a.reason==='no_bird_detection')return 'Обработано · птица не найдена в кадрах';
  if((a.diagnostics?.bird_frames||0)>0)return 'Обработано · птица найдена, вид не определён';
  return 'Обработано · вид не определён';
 }
 if(a.status==='failed')return 'Ошибка обработки';
 if(a.status==='expired')return 'Обработка не завершена · кадры устарели';
 if(a.status==='skipped_night')return 'Ночное видео · распознавание пропущено';
 if(!v.clips?.length||a.reason==='no_video')return 'Без видеозаписи';
 if(a.status==='unavailable')return 'Видео недоступно для обработки';
 if(a.status==='queued')return 'На обработке';
 return 'Ожидает обработки';
}
function visitRows(visits,showSpecies=false,showProcessing=false){if(!visits.length)return '<div class="empty"><h3>Пока ни одного визита</h3><p>Новые события появятся здесь автоматически.</p></div>';return visits.map(v=>{const clips=v.clips||[],published=clips.some(c=>c.telegram),d=v.ended_at!=null?duration(Math.max(0,v.ended_at-v.started_at)):null;const names=showSpecies&&v.ai?.status==='identified'?[...new Set((v.ai.species||[]).map(s=>s.russian_name).filter(n=>typeof n==='string'&&n.trim()))].join(', '):'';return '<a class="visit" href="#/visit/'+encodeURIComponent(v.id)+'"><span class="visit-main"><span class="play" aria-hidden="true">'+(clips.length?'▶':'·')+'</span><span class="visit-time">'+timeAt(v.started_at,true)+'<small>'+esc(showProcessing?visitProcessingLabel(v):showSpecies?(names||'\u00a0'):(published?'Видео в Telegram':clips.length?'Видеозапись без ссылки':'Визит без видеозаписи'))+'</small></span></span><span class="visit-end">'+esc(d??(v.legacy?'Длительность неизвестна':'Конец не зафиксирован'))+' →</span></a>'}).join('')}
function facts(day,cards=false){if(cards){const peak=day.peak_hour===null?'—':String(day.peak_hour).padStart(2,'0')+':00–'+String(day.peak_hour+1).padStart(2,'0')+':00';return '<div class="stats guest-facts">'+[['Первый гость',timeAt(day.first_at),'МСК'],['Последний гость',timeAt(day.last_at),'МСК'],['Самый активный час',peak,(day.peak_count||0)+' визитов']].map(([label,value,note])=>'<section class="stat"><p class="label">'+esc(label)+'</p><div class="number">'+esc(value)+'</div><p class="label">'+esc(note)+'</p></section>').join('')+'</div>'}return '<div class="facts"><div>Первый гость<strong>'+timeAt(day.first_at)+'</strong></div><div>Последний гость<strong>'+timeAt(day.last_at)+'</strong></div><div>Самый активный час<strong>'+(day.peak_hour===null?'—':String(day.peak_hour).padStart(2,'0')+':00–'+String(day.peak_hour+1).padStart(2,'0')+':00 · '+day.peak_count+' визитов')+'</strong></div></div>'}
function hourChart(day){
 const hs=Object.keys(day.hourly).map(Number).filter(h=>day.hourly[h]>0);if(!hs.length)return '';
 const lo=Math.max(0,Math.min(...hs)-1),hi=Math.min(23,Math.max(...hs)+1),max=Math.max(...Object.values(day.hourly));
 return '<section class="panel section"><h2>Визиты по часам</h2><div class="hourly" role="group" aria-label="Количество визитов по московским часам">'+Array.from({length:hi-lo+1},(_,i)=>lo+i).map(h=>{
  const count=day.hourly[h]||0,height=Math.max(1,count/max*100),period=String(h).padStart(2,'0')+':00–'+String(h+1).padStart(2,'0')+':00';
  return '<div class="hour" tabindex="0" role="img" aria-label="'+period+' · '+count+' визитов" style="--hour-height:'+height+'%"><div class="hour-bar" style="height:'+height+'%"></div><span class="hour-tooltip" aria-hidden="true">'+count+' визитов<span>'+period+'</span></span><span class="hour-label">'+h+':00</span></div>';
 }).join('')+'</div><p class="note">Максимум — '+max+' визитов за час</p></section>';
}
const tempValue=v=>v==null?'—':(v>0?'+':'')+new Intl.NumberFormat('ru-RU',{maximumFractionDigits:1}).format(v)+' °C';
function temperaturePanel(day,today){
 const t=day.temperature;if(!t)return '';
 const heading=today?'Сейчас возле кормушки':'Температура за световой день';
 const top=today?'<div class="number">'+tempValue(t.current?.temperature_c)+'</div><p class="note">'+(t.current?'Измерено в '+timeAt(t.current.observed_at):'Свежего измерения нет')+'</p>':'';
 const period=day.solar?timeAt(day.solar.dawn_at)+'–'+timeAt(day.solar.dusk_at)+' МСК':'Время измерений · МСК';
 const summary=t.count?'<div class="temperature-summary">'+[['Минимум',t.min],['Средняя',t.average],['Максимум',t.max]].map(([name,value])=>'<div class="temperature-stat"><p class="label">'+name+'</p><div class="temperature-value">'+tempValue(value)+'</div></div>').join('')+'</div>':'<p class="muted subheading">Измерений за световой день пока нет</p>';
 const chart=!today&&t.count?'<div class="temperature-interactive" data-temperature-chart tabindex="0" role="group" aria-label="График температуры. Стрелки влево и вправо выбирают измерение."><div data-temperature-svg></div><div class="temperature-tooltip" data-temperature-tooltip hidden></div><span class="temperature-sr" data-temperature-announcement aria-live="polite"></span></div><div class="temperature-readout"><span data-temperature-reading></span><span class="note">МСК · интервал 5 минут</span></div>':'';
 return '<section class="panel section temperature-panel"><div class="panel-title"><div><h2>'+heading+'</h2>'+(!today?'<p class="note subheading">Возле кормушки · '+period+'</p>':'')+'</div></div>'+top+summary+(!today&&t.count?'<div class="temperature-extrema" data-temperature-extrema></div>':'')+chart+'<p class="note subheading">Измерений: '+t.count+(t.partial?' · данные за световой день неполные':'')+'. Между измерениями — прямые линии.</p></section>';
}
function mountTemperatureChart(day){
 temperatureChartCleanup();
 const root=app.querySelector('[data-temperature-chart]');if(!root)return;
 const rows=(day.temperature.series||[]).filter(r=>Number.isFinite(r.observed_at)).slice().sort((a,b)=>a.observed_at-b.observed_at);
 const valid=rows.filter(r=>r.status==='valid'&&Number.isFinite(r.temperature_c));if(!valid.length)return;
 const start=day.solar?.dawn_at??rows[0].observed_at,end=day.solar?.dusk_at??Math.max(start+300,rows.at(-1).observed_at);
 const points=valid.filter(r=>r.observed_at>=start&&r.observed_at<=end);if(!points.length)return;
 const minimum=points.reduce((a,b)=>a.temperature_c<=b.temperature_c?a:b),maximum=points.reduce((a,b)=>a.temperature_c>=b.temperature_c?a:b);
 const extrema=app.querySelector('[data-temperature-extrema]');extrema.innerHTML='<span>Минимум <strong>'+tempValue(minimum.temperature_c)+'</strong> · '+timeAt(minimum.observed_at)+'</span><span>Максимум <strong>'+tempValue(maximum.temperature_c)+'</strong> · '+timeAt(maximum.observed_at)+'</span>';
 const segments=[points];
 const lowRaw=Math.min(0,minimum.temperature_c-.5),highRaw=Math.max(0,maximum.temperature_c+.5),span=highRaw-lowRaw;
 const step=[.5,1,2,5,10,20,50].find(v=>v>=span/4)||100,low=Math.floor(lowRaw/step)*step,high=Math.max(low+step,Math.ceil(highRaw/step)*step);
 const svgRoot=root.querySelector('[data-temperature-svg]'),tooltip=root.querySelector('[data-temperature-tooltip]'),reading=app.querySelector('[data-temperature-reading]'),announcement=root.querySelector('[data-temperature-announcement]');
 const gradientId='temperature-area-'+day.date;let selected=points.length-1,shown=false,geometry=null;
 function update(index,show=true,announce=false){
  selected=Math.max(0,Math.min(points.length-1,index));shown=show;const point=points[selected],label=timeAt(point.observed_at)+' · '+tempValue(point.temperature_c);reading.textContent=label;
  const marker=svgRoot.querySelector('[data-temperature-marker]');if(!marker||!geometry)return;
  if(!show){marker.innerHTML='';tooltip.hidden=true;return}
  const {x,y,height,bottom,width}=geometry,cx=x(point.observed_at),cy=y(point.temperature_c);
  marker.innerHTML='<line class="temperature-guide" x1="'+cx+'" x2="'+cx+'" y1="15" y2="'+bottom+'"/><circle class="temperature-dot" cx="'+cx+'" cy="'+cy+'" r="4.5"/>';
  tooltip.textContent=label;tooltip.hidden=false;const tw=tooltip.offsetWidth,th=tooltip.offsetHeight;
  tooltip.style.left=Math.max(4,Math.min(width-tw-4,cx-tw/2))+'px';tooltip.style.top=Math.min(height-th-30,cy-th-13>=0?cy-th-13:cy+13)+'px';
  if(announce)announcement.textContent=label;
 }
 function draw(){
  const width=Math.floor(root.clientWidth);if(width<100)return;
  const height=240,left=width<430?38:43,right=12,top=22,bottom=height-34;
  const x=t=>left+(t-start)/Math.max(1,end-start)*(width-left-right),y=v=>bottom-(v-low)/(high-low)*(bottom-top);geometry={x,y,height,bottom,width};
  const grid=[];for(let tick=low;tick<=high+step*.01;tick+=step)grid.push('<line class="temperature-grid" x1="'+left+'" x2="'+(width-right)+'" y1="'+y(tick)+'" y2="'+y(tick)+'"/><text x="'+(left-10)+'" y="'+(y(tick)+4)+'" text-anchor="end">'+new Intl.NumberFormat('ru-RU',{maximumFractionDigits:1}).format(tick)+'</text>');
  const ticks=[start];if(width<430){const middle=Math.round((start+end)/7200)*3600;if(middle>start&&middle<end)ticks.push(middle)}else for(let t=Math.ceil(start/10800)*10800;t<end;t+=10800)if(x(t)-x(start)>65&&x(end)-x(t)>65)ticks.push(t);ticks.push(end);
  const axis=ticks.map((t,i)=>'<text x="'+x(t)+'" y="'+(height-8)+'" text-anchor="'+(i===0?'start':i===ticks.length-1?'end':'middle')+'">'+timeAt(t)+'</text>').join('');
  const paths=segments.map(rs=>{
   const line=rs.map((r,i)=>(i?'L':'M')+x(r.observed_at).toFixed(2)+','+y(r.temperature_c).toFixed(2)).join('');
   const fill=rs.length>1?'<path d="'+line+'L'+x(rs.at(-1).observed_at)+','+y(0)+'L'+x(rs[0].observed_at)+','+y(0)+'Z" fill="url(#'+gradientId+')" stroke="none"/>':'';
   return fill+'<path class="temperature-line" d="'+line+'"/>'+(rs.length===1?'<circle class="temperature-dot" cx="'+x(rs[0].observed_at)+'" cy="'+y(rs[0].temperature_c)+'" r="3"/>':'');
  }).join('');
  const dots=[minimum,maximum].map(r=>'<circle class="temperature-dot" cx="'+x(r.observed_at)+'" cy="'+y(r.temperature_c)+'" r="3.5"/>').join('');
  svgRoot.innerHTML='<svg class="temperature-chart" width="'+width+'" height="'+height+'" role="img" aria-label="Температура за световой день, от '+esc(tempValue(minimum.temperature_c))+' до '+esc(tempValue(maximum.temperature_c))+'"><defs><linearGradient id="'+gradientId+'" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="currentColor" stop-opacity=".2"/><stop offset="1" stop-color="currentColor" stop-opacity=".015"/></linearGradient></defs><text x="0" y="12">°C</text>'+grid.join('')+paths+dots+axis+'<g data-temperature-marker></g></svg>';update(selected,shown);
 }
 function pointer(e){if(!geometry)return;const rect=root.getBoundingClientRect(),pos=e.clientX-rect.left,{x}=geometry;selected=points.reduce((best,p,i)=>Math.abs(x(p.observed_at)-pos)<Math.abs(x(points[best].observed_at)-pos)?i:best,0);update(selected)}
 root.onpointermove=pointer;root.onclick=pointer;root.onpointerleave=()=>{if(document.activeElement!==root)update(selected,false)};root.onfocus=()=>update(selected,true,true);root.onblur=()=>update(selected,false);
 root.onkeydown=e=>{let index=selected;if(e.key==='ArrowLeft')index--;else if(e.key==='ArrowRight')index++;else if(e.key==='Home')index=0;else if(e.key==='End')index=points.length-1;else return;e.preventDefault();update(index,true,true)};
 draw();const observer=new ResizeObserver(draw);observer.observe(root);temperatureChartCleanup=()=>observer.disconnect();
}
function dayDateHeading(date){
 const previous='<a class="button secondary" href="'+dayHref(shiftDate(date,-1))+'" aria-label="Предыдущий день">←</a>';
 const next=date<meta.today?'<a class="button secondary" href="'+dayHref(shiftDate(date,1))+'" aria-label="Следующий день">→</a>':'<button type="button" class="button secondary" aria-label="Следующий день" disabled>→</button>';
 return '<nav class="day-period-controls" aria-label="Переход между днями">'+previous+'<h1><button type="button" class="day-date-toggle" id="day-calendar-toggle" aria-haspopup="dialog" aria-expanded="false" aria-controls="day-calendar-popup" aria-label="Выбрать дату, '+esc(dateAt(date,true))+'">'+esc(dateAt(date))+'<span aria-hidden="true">▾</span></button></h1>'+next+'<div class="day-calendar-popup" id="day-calendar-popup" role="dialog" aria-label="Выбор даты" hidden></div></nav>';
}
function dayCalendarMarkup(month,date,today){
 const first=new Date(month+'-01T12:00:00Z'),offset=(first.getUTCDay()+6)%7,count=new Date(Date.UTC(first.getUTCFullYear(),first.getUTCMonth()+1,0)).getUTCDate();
 const name=new Intl.DateTimeFormat('ru-RU',{month:'long',year:'numeric',timeZone:'Europe/Moscow'}).format(first);
 return '<div class="day-calendar-month"><button type="button" class="button secondary" data-calendar-month="-1" aria-label="Предыдущий месяц выбора даты">←</button><strong>'+esc(name)+'</strong><button type="button" class="button secondary" data-calendar-month="1" aria-label="Следующий месяц выбора даты" '+(month>=today.slice(0,7)?'disabled':'')+'>→</button></div><div class="day-calendar-grid">'+['Пн','Вт','Ср','Чт','Пт','Сб','Вс'].map(d=>'<span class="day-calendar-weekday">'+d+'</span>').join('')+'<span aria-hidden="true"></span>'.repeat(offset)+Array.from({length:count},(_,i)=>{const value=month+'-'+String(i+1).padStart(2,'0');return '<button type="button" class="day-calendar-date" data-calendar-date="'+value+'" aria-label="'+esc(dateAt(value,true))+'" aria-pressed="'+(value===date)+'" '+(value>today?'disabled':'')+(value===today?' aria-current="date"':'')+'>'+(i+1)+'</button>'}).join('')+'</div>';
}
function mountDayCalendar(date){
 const toggle=document.getElementById('day-calendar-toggle'),popup=document.getElementById('day-calendar-popup');
 if(!toggle||!popup)return;
 let month=date.slice(0,7);
 function close(restore=false){popup.hidden=true;toggle.setAttribute('aria-expanded','false');document.removeEventListener('pointerdown',outside);document.removeEventListener('keydown',keyboard);if(restore)toggle.focus()}
 function outside(event){if(!popup.contains(event.target)&&!toggle.contains(event.target))close()}
 function keyboard(event){if(event.key==='Escape'){event.preventDefault();close(true)}}
 function draw(){popup.innerHTML=dayCalendarMarkup(month,date,meta.today)}
 toggle.onclick=()=>{
  if(!popup.hidden){close();return}
  month=date.slice(0,7);draw();popup.hidden=false;toggle.setAttribute('aria-expanded','true');
  document.addEventListener('pointerdown',outside);document.addEventListener('keydown',keyboard);
  popup.querySelector('[data-calendar-date="'+date+'"]')?.focus({preventScroll:true});
 };
 popup.onclick=event=>{
  const button=event.target.closest('button');if(!button||button.disabled)return;
  if(button.dataset.calendarDate){const value=button.dataset.calendarDate;if(value>meta.today)return;close();location.hash=dayHref(value);return}
  if(button.dataset.calendarMonth){const direction=+button.dataset.calendarMonth,base=new Date(month+'-01T12:00:00Z');base.setUTCMonth(base.getUTCMonth()+direction);const next=base.toISOString().slice(0,7);if(next>meta.today.slice(0,7))return;month=next;draw();popup.querySelector('[data-calendar-month="'+direction+'"]')?.focus({preventScroll:true})}
 };
 dayCalendarCleanup=()=>close();
}
function renderDay(day,today=false){activeDay=day.date;renderedVisits=day.visits;const title=today?'Кто прилетал сегодня':dateAt(day.date);app.innerHTML=(today?'':'<a class="back" href="#/calendar/'+day.date.slice(0,7)+'">← К календарю</a>')+'<div class="heading"><div>'+(today?'<h1>'+esc(title)+'</h1>':dayDateHeading(day.date))+'<p class="muted">'+(today?esc(dateAt(day.date,true)):'От начала утренних до окончания вечерних сумерек')+'</p></div>'+badge(day)+'</div>'+coverageNote(day)+stats(day,!today)+(today?'<div class="columns"><section class="panel"><div class="panel-title"><h2>Последний кадр</h2><span class="note">'+(meta.image_at?timeAt(meta.image_at):'')+'</span></div>'+preview()+'<div class="under"><span>'+(meta.image_at?'Из видеозаписи · '+new Intl.DateTimeFormat('ru-RU',{day:'numeric',month:'short',timeZone:'Europe/Moscow'}).format(new Date(meta.image_at*1000)):'Постоянная трансляция не ведётся')+'</span></div></section><section class="panel"><div class="panel-title"><h2>Последние гости</h2><a class="text-link" href="'+dayHref(day.date)+'">Все визиты</a></div>'+visitRows(day.visits.slice(0,5),true)+'</section></div>'+facts(day,true):renderDetails(day))+(today?'':temperaturePanel(day,false))+(today?speciesPanel(day):trendSpeciesRanking(day,'day'))+(today?'':renderDayVisits(day));if(!today){mountTemperatureChart(day);mountDayCalendar(day.date);}}
function renderDetails(day){return(day.periods.length?'<section class="panel"><h2>Когда прилетали</h2><div class="parts">'+day.periods.map(p=>'<div class="part"><span>'+p.name+'</span><strong>'+p.count+' визитов</strong><div class="track"><span style="width:'+p.percent+'%"></span></div><span class="note">'+timeAt(p.start)+'–'+timeAt(p.end)+' · '+p.percent+'%</span></div>').join('')+'</div></section>':'')+facts(day,true)+hourChart(day)}
function renderDayVisits(day){return '<section class="section"><div class="panel-title"><h2>Визиты за день</h2><span class="note">'+'Видеозаписей: '+day.clip_count+' · '+duration(day.duration_seconds)+'</span></div><div id="visit-list">'+visitRows(day.visits,false,true)+'</div>'+(day.has_more?'<button class="button secondary load-more" id="more-visits">Ещё визиты</button>':'')+'</section><div class="section day-edges"><a href="'+dayHref(shiftDate(day.date,-1))+'">← Предыдущий день</a>'+(day.date<meta.today?'<a href="'+dayHref(shiftDate(day.date,1))+'">Следующий день →</a>':'')+'</div>'}
function monthCalendarMarkup(year,selected,today){
 const currentYear=Number(today.slice(0,4));
 return '<div class="day-calendar-month"><button type="button" class="button secondary" data-picker-year="-1" aria-label="Предыдущий год выбора месяца" '+(year<=1900?'disabled':'')+'>←</button><strong>'+year+'</strong><button type="button" class="button secondary" data-picker-year="1" aria-label="Следующий год выбора месяца" '+(year>=currentYear?'disabled':'')+'>→</button></div><div class="month-calendar-grid">'+Array.from({length:12},(_,i)=>{
  const value=String(year).padStart(4,'0')+'-'+String(i+1).padStart(2,'0'),date=new Date(value+'-01T12:00:00Z'),name=new Intl.DateTimeFormat('ru-RU',{month:'long',timeZone:'Europe/Moscow'}).format(date),label=new Intl.DateTimeFormat('ru-RU',{month:'long',year:'numeric',timeZone:'Europe/Moscow'}).format(date);
  return '<button type="button" class="day-calendar-date month-calendar-date" data-picker-month="'+value+'" aria-label="'+esc(label)+'" aria-pressed="'+(value===selected)+'" '+(value>today.slice(0,7)?'disabled':'')+'>'+esc(name[0].toUpperCase()+name.slice(1))+'</button>';
 }).join('')+'</div><p class="note subheading">Выберите месяц</p>';
}
function mountMonthCalendar(month){
 const toggle=document.getElementById('month-calendar-toggle'),popup=document.getElementById('month-calendar-popup');
 if(!toggle||!popup)return;
 let year=Number(month.slice(0,4));
 function close(restore=false){popup.hidden=true;toggle.setAttribute('aria-expanded','false');document.removeEventListener('pointerdown',outside);document.removeEventListener('keydown',keyboard);if(restore)toggle.focus()}
 function outside(event){if(!popup.contains(event.target)&&!toggle.contains(event.target))close()}
 function keyboard(event){if(event.key==='Escape'){event.preventDefault();close(true)}}
 function draw(){popup.innerHTML=monthCalendarMarkup(year,month,meta.today)}
 toggle.onclick=()=>{
  if(!popup.hidden){close();return}
  year=Number(month.slice(0,4));draw();popup.hidden=false;toggle.setAttribute('aria-expanded','true');document.addEventListener('pointerdown',outside);document.addEventListener('keydown',keyboard);
  popup.querySelector('[data-picker-month="'+month+'"]')?.focus({preventScroll:true});
 };
 popup.onclick=event=>{
  const button=event.target.closest('button');if(!button||button.disabled)return;
  if(button.dataset.pickerMonth){const value=button.dataset.pickerMonth;if(value>meta.today.slice(0,7))return;close();location.hash='/calendar/'+value;return}
  if(button.dataset.pickerYear){const direction=+button.dataset.pickerYear,next=year+direction;if(next<1900||next>Number(meta.today.slice(0,4)))return;year=next;draw();popup.querySelector('[data-picker-year="'+direction+'"]')?.focus({preventScroll:true})}
 };
 monthCalendarCleanup=()=>close();
}
async function renderCalendar(month,gen,prefetched){if(!/^\d{4}-\d{2}$/.test(month))month=meta.today.slice(0,7);const data=prefetched??await api('calendar?month='+month);if(gen!==pageGeneration)return;const base=new Date(month+'-01T12:00:00Z');const offset=(base.getUTCDay()+6)%7;const levelCount=8;const max=Math.max(0,...data.days.map(d=>d.count));const scale=value=>max>0?Math.ceil(value*levelCount/max):0;app.innerHTML='<div class="heading"><div><h1>Календарь визитов</h1><p class="muted">'+esc(new Intl.DateTimeFormat('ru-RU',{month:'long',year:'numeric',timeZone:'Europe/Moscow'}).format(base))+'</p></div><div class="calendar-controls month-picker-controls"><button class="button secondary" id="prev-month" aria-label="Предыдущий месяц">←</button><button type="button" class="button secondary month-date-toggle" id="month-calendar-toggle" aria-haspopup="dialog" aria-expanded="false" aria-controls="month-calendar-popup" aria-label="Выбрать месяц, '+esc(new Intl.DateTimeFormat('ru-RU',{month:'long',year:'numeric',timeZone:'Europe/Moscow'}).format(base))+'"><span>'+esc(new Intl.DateTimeFormat('ru-RU',{month:'long',year:'numeric',timeZone:'Europe/Moscow'}).format(base))+'</span><span aria-hidden="true">▾</span></button><div class="day-calendar-popup month-calendar-popup" id="month-calendar-popup" role="dialog" aria-label="Выбор месяца" hidden></div><button class="button secondary" id="next-month" aria-label="Следующий месяц" '+(month>=meta.today.slice(0,7)?'disabled':'')+'>→</button></div></div><div class="calendar">'+['Пн','Вт','Ср','Чт','Пт','Сб','Вс'].map(d=>'<div class="weekday">'+d+'</div>').join('')+'<div aria-hidden="true"></div>'.repeat(offset)+data.days.map(d=>{const future=d.state==='future',recorded=d.has_events||d.state==='complete',partial=d.state==='partial'||(d.has_events&&d.state!=='complete');const classes='date'+(recorded&&!future?' level-'+scale(d.count):'')+(partial?' partial':'')+(d.date===meta.today?' today':'')+(future?' future':'');const label=future?'—':recorded?d.count+' виз.':d.state==='not_started'?'Ждём':'—';return '<'+(future?'div':'a href="'+dayHref(d.date)+'"')+' class="'+classes+'" '+(!future?'aria-label="'+esc(dateAt(d.date)+', '+(label==='—'?'нет данных':label)+(partial?', неполный день':''))+'"':'')+'><span>'+Number(d.date.slice(-2))+'</span><small>'+label+'</small></'+(future?'div':'a')+'>'}).join('')+'</div><div class="calendar-legend"><span>Число под датой — визиты</span>'+(max>0?'<span class="calendar-scale" aria-label="Шкала от 0 до '+max+' визитов в день"><span>0</span><span class="calendar-scale-colors" aria-hidden="true">'+Array.from({length:levelCount},(_,i)=>'<i class="activity-swatch level-'+(i+1)+'"></i>').join('')+'</span><span>'+max+'</span></span>':'')+'<span>Пунктир — неполный день</span><span>Тире — нет данных; будущие дни бледные</span></div>';const move=n=>{const d=new Date(month+'-01T12:00:00Z');d.setUTCMonth(d.getUTCMonth()+n);location.hash='/calendar/'+d.toISOString().slice(0,7)};document.getElementById('prev-month').onclick=()=>move(-1);document.getElementById('next-month').onclick=()=>move(1);mountMonthCalendar(month);}
async function renderVisit(id,gen,prefetched){const v=prefetched??await api('visit/'+encodeURIComponent(id));if(gen!==pageGeneration)return;const imageClip=v.clips.find(c=>c.image_url),withImage=!!imageClip||v.clips.some(c=>c.id===meta.image_clip_id),durationKnown=v.ended_at!==null;const links=v.clips.filter(c=>c.telegram);app.innerHTML='<a class="back" href="'+dayHref(v.date)+'">← К визитам за день</a><div class="heading"><div><h1>Гость у кормушки</h1><p class="muted">'+esc(dateAt(v.date))+' · '+timeAt(v.started_at,true)+' МСК</p></div><span class="badge">'+(v.clips.length?'Визит с видеозаписью':'Визит без видеозаписи')+'</span></div><div class="detail"><div>'+preview(withImage)+'<div class="section visit-links">'+(links.length?links.map((c,i)=>'<a class="button" href="'+esc(c.telegram.url)+'" target="_blank" rel="noopener noreferrer">'+(links.length===1?'Открыть видео в Telegram':'Открыть ролик '+(i+1))+' ↗</a><span class="note">Длительность ролика — '+duration(c.duration_seconds)+'</span>').join(''):'<p class="muted">'+(v.clips.length?'Для этой записи не сохранена ссылка на сообщение в Telegram.':'Этот визит зафиксирован без отдельного ролика.')+'</p>')+'<p class="note">Опубликованные ролики открываются в Telegram.</p></div></div><section class="panel"><h2>Об этом визите</h2><div class="kv"><span>Начало</span><span>'+timeAt(v.started_at,true)+'</span></div><div class="kv"><span>Конец</span><span>'+timeAt(v.ended_at,true)+'</span></div><div class="kv"><span>Продолжительность визита</span><span>'+esc(durationKnown?duration(v.ended_at-v.started_at):'Неизвестна')+'</span></div><div class="kv"><span>Температура при визите</span><span>'+esc(tempValue(v.temperature?.temperature_c))+(v.temperature?'<small class="note"><br>Измерено в '+timeAt(v.temperature.observed_at)+'</small>':'<small class="note"><br>Нет измерения за предыдущие 10 минут</small>')+'</span></div><div class="kv"><span>Срабатываний в визите</span><span>'+esc(v.event_count||1)+'</span></div><div class="kv"><span>Источник события</span><span>Датчик камеры</span></div><div class="section"><h3>Кто прилетал?</h3>'+aiDetails(v)+'</div></section></div>';if(imageClip){const p=app.querySelector('.photo');p.classList.add('has-image');p.innerHTML='<img src="'+esc(imageClip.image_url)+'" alt="Кадр из видеозаписи этого визита" loading="lazy">';}if(!withImage){const p=app.querySelector('.photo');p.innerHTML='<span class="photo-symbol" aria-hidden="true">п</span><span>Визит сохранён в истории</span><small class="note">Отдельный снимок этого визита не сохранён</small>';}}
async function route(background=false){if(background&&['day-calendar-toggle','month-calendar-toggle'].some(id=>document.getElementById(id)?.getAttribute('aria-expanded')==='true'))return;monthCalendarCleanup();dayCalendarCleanup();temperatureChartCleanup();guestRhythmCleanup();const gen=++pageGeneration;const route=location.hash.slice(1)||'/';if(!background)app.innerHTML='<div class="empty">Загружаем события…</div>';try{const [,initial]=await Promise.all([refreshMeta(background),api(routeDataPath(route))]);if(gen!==pageGeneration)return;freshness();document.querySelectorAll('[data-nav]').forEach(a=>{if((a.dataset.nav==='today'&&route==='/')||(a.dataset.nav==='calendar'&&route.startsWith('/calendar'))||(a.dataset.nav==='activity'&&route.startsWith('/activity')))a.setAttribute('aria-current','page');else a.removeAttribute('aria-current')});if(route.startsWith('/activity')){renderedVisits=[];const parts=route.split('/');if(['week','month'].includes(parts[2]))await renderTrends(parts[2],parts[3]||meta.today,gen,initial);else await renderActivity(parts[2]||meta.today.slice(0,7),gen,initial)}else if(route.startsWith('/calendar'))await renderCalendar(route.split('/')[2]||meta.today.slice(0,7),gen,initial);else if(route.startsWith('/visit/'))await renderVisit(decodeURIComponent(route.slice(7)),gen,initial);else {const date=route.startsWith('/day/')?route.slice(5):meta.today;const day=initial;if(gen!==pageGeneration)return;renderDay(day,route==='/');const more=document.getElementById('more-visits');if(more)more.onclick=async()=>{more.disabled=true;try{const next=await api('day/'+activeDay+'?offset='+renderedVisits.length);if(gen!==pageGeneration)return;renderedVisits.push(...next.visits);document.getElementById('visit-list').insertAdjacentHTML('beforeend',visitRows(next.visits,false,true));if(!next.has_more)more.remove();else more.disabled=false}catch(e){more.disabled=false;more.textContent='Повторить загрузку'}};}}catch(e){if(gen!==pageGeneration)return;if(!background)app.innerHTML='<div class="empty"><h2>Не получилось загрузить данные</h2><p>Проверьте соединение или попробуйте ещё раз.</p><button class="button" id="retry">Повторить</button></div>';syncStatus.textContent='Не удалось обновить данные';document.getElementById('retry')?.addEventListener('click',()=>route());}}
window.addEventListener('hashchange',()=>route());document.addEventListener('visibilitychange',()=>{if(!document.hidden)route(true)});setInterval(()=>{if(!document.hidden&&!location.hash.startsWith('#/visit/')&&renderedVisits.length<=50)route(true)},60000);route();
