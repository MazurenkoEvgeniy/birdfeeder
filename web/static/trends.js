'use strict';
let trendMetric='rate',trendSelectedDate=null;
function activityModes(active,anchor){return '<nav class="activity-modes" aria-label="Вид активности">'+[['heatmap','Тепловая карта'],['week','Неделя'],['month','Месяц']].map(([key,label])=>'<a href="'+(key==='heatmap'?'#/activity/'+anchor.slice(0,7):'#/activity/'+key+'/'+anchor)+'" '+(key===active?'aria-current="page"':'')+'>'+label+'</a>').join('')+'</nav>'}
function speciesShareTenths(rows){
 const total=rows.reduce((sum,row)=>sum+row.visits,0);
 if(!total)return rows.map(()=>0);
 const units=rows.map(row=>Math.floor(row.visits*1000/total));
 const order=rows.map((row,index)=>({index,remainder:(row.visits*1000)%total})).sort((a,b)=>b.remainder-a.remainder||a.index-b.index);
 const remaining=1000-units.reduce((sum,value)=>sum+value,0);
 for(let i=0;i<remaining;i++)units[order[i].index]++;
 return units;
}
function trendSpeciesRanking(data,period){
 const rows=data.species_summary||[],shares=speciesShareTenths(rows),nf=new Intl.NumberFormat('ru-RU'),pf=new Intl.NumberFormat('ru-RU',{minimumFractionDigits:1,maximumFractionDigits:1});
 const short={'Обыкновенная лазоревка':'Лазоревка','Обыкновенный поползень':'Поползень'};
 const content=rows.length?'<div class="species-period-header note"><span>Вид птицы</span><span>Визиты · доля</span></div><div class="species-period-list">'+rows.map((row,index)=>{
  const percent=shares[index]/10;
  return '<div class="species-period-row"><div class="species-period-label"><span>'+esc(short[row.russian_name]||row.russian_name)+'</span><span class="species-period-values"><strong>'+nf.format(row.visits)+'</strong><span class="note">визитов</span><strong class="species-period-percent">'+pf.format(percent)+'%</strong></span></div><div class="species-period-track" aria-hidden="true"><span style="width:'+percent+'%"></span></div></div>';
 }).join('')+'</div><p class="note section">Доли только среди распознанных видов — в сумме 100%. Визит с несколькими видами учитывается для каждого из них.</p>':'<p class="muted">Виды за этот период пока не распознаны.</p>';
 return '<section class="panel section species-period" aria-labelledby="species-period-title"><div class="panel-title"><h2 id="species-period-title">Кто прилетал</h2><span class="badge">'+({week:'За неделю',month:'За месяц',day:'За день'}[period]||'За период')+'</span></div>'+content+'</section>';
}
async function renderTrends(period,anchor,gen,prefetched){
 if(!/^\d{4}-\d{2}-\d{2}$/.test(anchor))anchor=meta.today;
 const data=prefetched??await api('trends?period='+period+'&anchor='+anchor);if(gen!==pageGeneration)return;
 const nf=new Intl.NumberFormat('ru-RU',{maximumFractionDigits:1}),summary=data.summary;
 let selected=data.days.find(d=>d.date===trendSelectedDate)||data.days.find(d=>d.date===meta.today)||[...data.days].reverse().find(d=>d.state!=='future')||data.days[0];
 const label=period==='month'?new Intl.DateTimeFormat('ru-RU',{month:'long',year:'numeric',timeZone:'Europe/Moscow'}).format(new Date(data.start+'T12:00:00+03:00')):dateAt(data.start)+' — '+dateAt(data.end,true);
 const nextAnchor=period==='week'?shiftDate(data.start,7):shiftDate(data.end,1);
 app.innerHTML=activityModes(period,anchor)+'<div class="heading"><div><h1>Как меняется активность</h1><p class="muted">Визиты птиц и температура за период</p></div><div class="trend-period-controls"><button class="button secondary" id="trend-prev" aria-label="Предыдущий период">←</button><span>'+esc(label)+'</span><button class="button secondary" id="trend-next" aria-label="Следующий период" '+(nextAnchor>meta.today?'disabled':'')+'>→</button></div></div><div class="stats"><section class="stat"><p class="label">Всего визитов</p><div class="number">'+summary.total+'</div><p class="label">Сохранённые события за период</p></section><section class="stat"><p class="label">Средняя интенсивность</p><div class="number">'+(summary.average_rate===null?'—':nf.format(summary.average_rate))+'</div><p class="label">Визитов / час наблюдения</p></section><section class="stat"><p class="label">Самый активный день</p><div class="number">'+(summary.best_day?esc(dateAt(summary.best_day.date)):'—')+'</div><p class="label">'+(summary.best_day?nf.format(summary.best_day.rate)+' визитов/ч · полный день':'Пока нет полных дней наблюдений')+'</p></section></div><section class="panel trend-panel"><div class="panel-title"><h2 id="trend-chart-title"></h2><div class="trend-metrics" role="group" aria-label="Показатель графика"><button type="button" data-trend-metric="rate">Визитов / ч</button><button type="button" data-trend-metric="count">Всего визитов</button></div></div><div class="trend-scroll"><div class="trend-plots '+(period==='month'?'trend-month':'')+'"><div class="trend-plotrow"><div class="trend-axis" id="trend-axis"></div><div class="trend-plot"><div class="trend-grid" aria-hidden="true"><i></i><i></i><i></i></div><div class="trend-bars" id="trend-bars"></div></div></div><div class="trend-legend note"><span><i></i>Полный день</span><span><i class="trend-hatch"></i>Неполный день</span><span><i class="trend-no-data"></i>Нет наблюдений</span></div><div class="panel-title"><h3>Средняя температура светового дня</h3><span class="note">°C · та же шкала дат</span></div><div class="trend-plotrow"><div class="trend-axis trend-temperature-axis" id="trend-temperature-axis"></div><div class="trend-temperature" id="trend-temperature"></div></div></div></div><p class="note section">Средняя интенсивность учитывает только подтверждённые наблюдения в пределах светового дня. Дни с наблюдением менее 30 минут не участвуют в расчёте. Разрывы линии температуры означают отсутствие измерений.</p><div class="trend-detail" id="trend-detail" aria-live="polite"></div></section><section class="panel section guest-rhythm" id="guest-rhythm"></section>'+trendSpeciesRanking(data,period);
 mountGuestRhythm(document.getElementById('guest-rhythm'),data.days,period);
 function details(){
  trendSelectedDate=selected.date;
  const states={future:'Будущий день',complete:'Полный день',partial:selected.date===meta.today&&!selected.finished?'Ещё собираем':'Неполный день',no_data:'Нет подтверждённых наблюдений',unknown_sun:'Время сумерек неизвестно'};
  const countText=selected.count||selected.observed_seconds?selected.count+' визитов':'Визитов не подтверждено';
  document.getElementById('trend-detail').innerHTML='<div><strong>'+esc(dateAt(selected.date,true))+' · '+esc(states[selected.state])+'</strong><p class="note subheading">'+esc(countText)+' · '+(selected.rate===null?'интенсивность не рассчитана':nf.format(selected.rate)+' визитов/ч')+' · наблюдение '+esc(duration(selected.observed_seconds))+' · '+esc(tempValue(selected.temperature_average))+'</p>'+(selected.count!==selected.observed_count?'<p class="note subheading">В подтверждённые периоды попали '+selected.observed_count+' из '+selected.count+' визитов.</p>':'')+'</div>'+(selected.state!=='future'?'<a class="button" href="'+dayHref(selected.date)+'">Открыть день →</a>':'');
  app.querySelectorAll('[data-trend-date]').forEach(b=>b.setAttribute('aria-pressed',String(b.dataset.trendDate===selected.date)));
 }
 function draw(){
  const rows=data.days,values=rows.map(d=>trendMetric==='rate'?d.rate:d.state==='future'||(!d.count&&!d.observed_seconds)?null:d.count),finite=values.filter(v=>v!==null),max=Math.max(0,...finite),unit=trendMetric==='rate'?(max<=5?1:5):(max<=10?2:max<=50?10:50),ceiling=Math.max(unit,Math.ceil(max/unit)*unit);
  document.getElementById('trend-chart-title').textContent=trendMetric==='rate'?'Визитов в час наблюдения':'Количество визитов за день';
  app.querySelectorAll('[data-trend-metric]').forEach(b=>b.setAttribute('aria-pressed',String(b.dataset.trendMetric===trendMetric)));
  document.getElementById('trend-axis').innerHTML='<span>'+nf.format(ceiling)+'</span><span>'+nf.format(ceiling/2)+'</span><span>0</span>';
  const bars=document.getElementById('trend-bars');bars.style.setProperty('--trend-days',rows.length);
  bars.innerHTML=rows.map((d,i)=>{const value=values[i],height=value===null?4:Math.max(2,value/ceiling*165),tip=dateAt(d.date)+': '+(value===null?'нет данных для показателя':nf.format(value)+(trendMetric==='rate'?' визитов/ч':' визитов'))+'; наблюдение '+duration(d.observed_seconds),day=Number(d.date.slice(-2)),dayLabel=period==='week'?day+' '+new Intl.DateTimeFormat('ru-RU',{weekday:'short',timeZone:'Europe/Moscow'}).format(new Date(d.date+'T12:00:00+03:00')):i===0||day%5===0||i===rows.length-1?String(day):'';return '<button class="trend-day" type="button" data-trend-date="'+d.date+'" aria-pressed="false" aria-label="'+esc(tip)+'" title="'+esc(tip)+'" style="--trend-height:'+height+'px"><span class="trend-bararea"><span class="trend-bar '+(value===null?'trend-no-data':d.state!=='complete'?'trend-hatch':'')+'" style="height:'+height+'px"></span></span>'+(period==='week'&&value!==null?'<span class="trend-value">'+nf.format(value)+'</span>':'')+'<span class="trend-day-label">'+esc(dayLabel)+'</span></button>'}).join('');
  const temps=rows.map(r=>r.temperature_average).filter(v=>v!==null);const low=temps.length?Math.floor(Math.min(...temps))-1:0,high=temps.length?Math.ceil(Math.max(...temps))+1:5,mid=(low+high)/2;
  document.getElementById('trend-temperature-axis').innerHTML=[high,mid,low].map(v=>'<span>'+nf.format(v)+'°</span>').join('');
  const target=document.getElementById('trend-temperature');let segments=[],segment=[];
  rows.forEach((d,i)=>{if(d.temperature_average===null){if(segment.length)segments.push(segment);segment=[]}else segment.push({x:(i+.5)/rows.length*1000,y:80-(d.temperature_average-low)/(high-low)*80,date:d.date,temp:d.temperature_average})});if(segment.length)segments.push(segment);
  target.innerHTML=temps.length?'<svg viewBox="0 0 1000 80" preserveAspectRatio="none" role="img" aria-label="Температура по дням. Пропуски не соединяются линией.">'+segments.map(rs=>'<polyline points="'+rs.map(p=>p.x.toFixed(2)+','+p.y.toFixed(2)).join(' ')+'" fill="none" stroke="currentColor" stroke-width="2" vector-effect="non-scaling-stroke"/>'+rs.map(p=>'<circle cx="'+p.x.toFixed(2)+'" cy="'+p.y.toFixed(2)+'" r="3" fill="currentColor"><title>'+esc(dateAt(p.date)+' · '+tempValue(p.temp))+'</title></circle>').join('')).join('')+'</svg>':'<span class="note">За этот период ещё нет дневных измерений температуры</span>';
  details();
 }
 document.getElementById('trend-bars').onclick=e=>{const b=e.target.closest('[data-trend-date]');if(b){selected=data.days.find(d=>d.date===b.dataset.trendDate);details()}};
 app.querySelectorAll('[data-trend-metric]').forEach(b=>b.onclick=()=>{trendMetric=b.dataset.trendMetric;draw()});
 document.getElementById('trend-prev').onclick=()=>{location.hash='/activity/'+period+'/'+shiftDate(data.start,period==='week'?-7:-1)};document.getElementById('trend-next').onclick=()=>{location.hash='/activity/'+period+'/'+nextAnchor};draw();
}
