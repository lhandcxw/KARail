/* KARail只读运行图：共享时间轴，选择/缩放仅影响展示，不修改方案。 */
(function (global) {
    'use strict';
    const NS = 'http://www.w3.org/2000/svg';
    const coverageText = {full:'节点完整返回',partial:'部分节点返回',not_returned:'调整图未返回',added:'仅调整图返回'};
    const clock = seconds => {
        const value = Math.round(seconds);
        return `${String(Math.floor(value/3600)).padStart(2,'0')}:${String(Math.floor(value%3600/60)).padStart(2,'0')}:${String(value%60).padStart(2,'0')}`;
    };
    const delta = seconds => seconds == null ? '未返回' : seconds===0 ? '不变' : `${seconds>0?'+':'−'}${(Math.abs(seconds)/60).toFixed(2)}分`;
    function points(stops) { return stops.flatMap(s => [[s.arrival_seconds,s.position],[s.departure_seconds,s.position]]); }
    function parseClock(value) {
        const match=/^(\d{1,3}):([0-5]\d)(?::([0-5]\d))?$/.exec(value.trim());
        return match?Number(match[1])*3600+Number(match[2])*60+Number(match[3]||0):null;
    }
    function element(tag, text, className) {
        const node = document.createElement(tag);
        if (text != null) node.textContent = text;
        if (className) node.className = className;
        return node;
    }
    function svgNode(tag, attributes, text) {
        const node=document.createElementNS(NS,tag);
        Object.entries(attributes||{}).forEach(([key,value])=>node.setAttribute(key,String(value)));
        if (text!=null) node.textContent=text;
        return node;
    }
    class Workspace {
        constructor(container, view) {
            this.container=container;this.view=view;this.selected='';this.mode='overlay';
            this.changedOnly=false;this.range=[...view.time_range_seconds];this.context=true;
            this.axis=view.running_time_axis_available?'running_time':'station_order';this.grid='auto';
            this.reference=this.changeTime();
            this.expanded=false;this.oldOverflow='';
            this.root=element('div',null,'timetable-workspace');
            this.toolbar=element('div',null,'tt-toolbar');
            this.modes=element('div',null,'tt-mode-buttons');
            for (const [mode,label] of [['overlay','调整运行图'],['split','基本 / 调整对照']]) {
                const button=this.button(label,()=>{this.mode=mode;this.render();});
                button.dataset.mode=mode;this.modes.append(button);
            }
            this.toolbar.append(this.modes);
            const label=element('label','车次');this.select=element('select');this.select.setAttribute('aria-label','运行图车次');
            this.select.append(element('option','全部车次'));this.select.firstChild.value='';
            for(const train of view.trains) {
                const option=element('option',train.train_id+(train.changed?' · 时刻变化':''));
                option.value=train.train_id;this.select.append(option);
            }
            this.select.addEventListener('change',()=>{
                this.selected=this.select.value;
                const selected=view.trains.find(t=>t.train_id===this.selected);
                if(selected&&!selected.changed){this.changedOnly=false;this.check.checked=false;}
                this.render();
            });
            label.append(this.select);this.toolbar.append(label);
            const filter=element('label',null,'tt-check');this.check=element('input');this.check.type='checkbox';this.check.checked=this.changedOnly;
            this.check.addEventListener('change',()=>{this.changedOnly=this.check.checked;this.selected='';this.select.value='';this.fit();this.render();});
            filter.append(this.check,element('span','突出变化列车'));this.toolbar.append(filter);
            const contextLabel=element('label',null,'tt-check');this.contextCheck=element('input');this.contextCheck.type='checkbox';this.contextCheck.checked=true;
            this.contextCheck.addEventListener('change',()=>{this.context=this.contextCheck.checked;this.render();});
            contextLabel.append(this.contextCheck,element('span','保留周边列车'));this.toolbar.append(contextLabel);
            const axisLabel=element('label','纵轴');this.axisSelect=element('select');this.axisSelect.setAttribute('aria-label','运行图纵轴');
            for(const [value,text] of [['running_time','项目运行时分比例'],['station_order','等距站序']]){
                if(value==='running_time'&&!view.running_time_axis_available)continue;
                const option=element('option',text);option.value=value;this.axisSelect.append(option);
            }
            this.axisSelect.value=this.axis;this.axisSelect.addEventListener('change',()=>{this.axis=this.axisSelect.value;this.render();});axisLabel.append(this.axisSelect);this.toolbar.append(axisLabel);
            const gridLabel=element('label','图格');this.gridSelect=element('select');this.gridSelect.setAttribute('aria-label','时间图格');
            for(const [value,text] of [['auto','自动'],['120','二分格'],['600','十分格'],['3600','小时格']]){const option=element('option',text);option.value=value;this.gridSelect.append(option);}
            this.gridSelect.addEventListener('change',()=>{this.grid=this.gridSelect.value;this.render();});gridLabel.append(this.gridSelect);this.toolbar.append(gridLabel);
            const referenceLabel=element('label','观察时刻');this.referenceInput=element('input');this.referenceInput.type='text';this.referenceInput.maxLength=9;this.referenceInput.value=clock(this.reference);this.referenceInput.setAttribute('aria-label','运行图观察时刻');
            this.referenceInput.addEventListener('change',()=>{
                const value=parseClock(this.referenceInput.value);
                this.referenceInput.setAttribute('aria-invalid',String(value===null));
                if(value===null){this.status.textContent='观察时刻格式无效，请输入HH:MM或HH:MM:SS；跨日使用24:xx。';return;}
                this.reference=value;this.render();
            });referenceLabel.append(this.referenceInput);this.toolbar.append(referenceLabel);
            this.toolbar.append(this.button('−',()=>this.zoom(1.5),'缩小时间轴'),this.button('+',()=>this.zoom(1/1.5),'放大时间轴'),
                this.button('←',()=>this.pan(-.35),'向前平移时间轴'),this.button('→',()=>this.pan(.35),'向后平移时间轴'),
                this.button('本车 / 筛选全程',()=>{this.fit();this.render();}),this.button('调整时段',()=>{this.focusChanges();this.render();}),this.button('全天',()=>{this.range=[...view.time_range_seconds];this.render();}));
            this.expandButton=this.button('专注查看',()=>this.expand(!this.expanded));this.toolbar.append(this.expandButton);
            this.exportButton=this.button('导出当前SVG',()=>this.export());this.toolbar.append(this.exportButton);
            this.status=element('p',null,'tt-status');this.status.setAttribute('role','status');
            this.legend=element('div',null,'tt-legend');
            for(const [className,text] of [['original','基本图 · 灰色实线'],['adjusted','调整计划 · 红色实线'],['dwell','水平段 · 停站时分']]) {
                this.legend.append(element('span',text,className));
            }
            this.canvas=element('div',null,'tt-chart-scroll');this.canvas.tabIndex=0;
            this.canvas.setAttribute('aria-label','运行图，滚轮缩放时间轴，点击运行线选择车次');
            this.canvas.addEventListener('wheel',event=>{
                // 只有用户显式按Ctrl时捕获滚轮，正常页面滚动保持可用。
                if(!event.ctrlKey) return;event.preventDefault();this.zoom(event.deltaY>0?1.2:1/1.2);
            },{passive:false});
            this.canvas.addEventListener('click',event=>this.pick(event));
            this.canvas.addEventListener('keydown',event=>{
                if(['Enter',' '].includes(event.key)&&event.target.hasAttribute('data-train-id')) {event.preventDefault();this.pick(event);}
                else if(event.key==='ArrowLeft') {event.preventDefault();this.pan(-.2);}
                else if(event.key==='ArrowRight') {event.preventDefault();this.pan(.2);}
            });
            this.detail=element('div',null,'tt-train-detail');
            this.note=element('p',`${view.spatial_note} ${view.time_note} ${view.coverage_note}`,'tt-source-note');
            this.root.append(this.toolbar,this.status,this.legend,this.canvas,this.detail,this.note);
            container.replaceChildren(this.root);
            this.escapeHandler=event=>{if(event.key==='Escape'&&this.expanded)this.expand(false);};
            document.addEventListener('keydown',this.escapeHandler);
            this.focusChanges();this.render();
        }
        button(text, action, title) {
            const button=element('button',text);button.type='button';if(title){button.title=title;button.setAttribute('aria-label',title);}
            button.addEventListener('click',action);return button;
        }
        filtered() {return this.view.trains.filter(t=>this.selected?t.train_id===this.selected:!this.changedOnly||t.changed);}
        changeTime() {
            const values=this.view.trains.flatMap(t=>t.deltas.filter(d=>d.arrival_delta_seconds||d.departure_delta_seconds).flatMap(d=>d.original?[d.original.arrival_seconds]:[]));
            return values.length?Math.min(...values):this.view.time_range_seconds[0]+600;
        }
        focusChanges() {const middle=this.changeTime();this.setRange(middle-3600,middle+3600);}
        fit() {
            const times=this.filtered().flatMap(t=>[...t.original,...t.adjusted].flatMap(s=>[s.arrival_seconds,s.departure_seconds]));
            if(!times.length){this.range=[...this.view.time_range_seconds];return;}
            this.setRange(Math.min(...times)-600,Math.max(...times)+600);
        }
        setRange(start,end) {
            const [low,high]=this.view.time_range_seconds;const size=Math.min(high-low,Math.max(60,end-start));
            const left=Math.min(Math.max(low,start),high-size);this.range=[left,left+size];
        }
        zoom(factor) {const middle=(this.range[0]+this.range[1])/2;const half=(this.range[1]-this.range[0])*factor/2;this.setRange(middle-half,middle+half);this.render();}
        pan(factor) {const shift=(this.range[1]-this.range[0])*factor;this.setRange(this.range[0]+shift,this.range[1]+shift);this.render();}
        pick(event) {
            const target=event.target.closest('[data-train-id]');if(!target)return;
            this.selected=target.getAttribute('data-train-id');this.select.value=this.selected;
            this.render();this.select.focus();
        }
        expand(value) {
            this.expanded=value;this.root.classList.toggle('is-expanded',value);
            if(value){this.oldOverflow=document.body.style.overflow;document.body.style.overflow='hidden';}
            else document.body.style.overflow=this.oldOverflow;
            this.expandButton.textContent=value?'退出专注（Esc）':'专注查看';this.expandButton.setAttribute('aria-pressed',String(value));
            this.expandButton.focus();
        }
        render() {
            for(const button of this.modes.children)button.setAttribute('aria-pressed',String(button.dataset.mode===this.mode));
            const trains=this.filtered();const [start,end]=this.range;
            const intersects=train=>[train.original,train.adjusted].some(stops=>stops.length&&stops[0].arrival_seconds<=end&&stops[stops.length-1].departure_seconds>=start);
            const nearby=this.view.trains.filter(intersects);const visible=trains.filter(intersects);
            this.status.textContent=`基本图 ${this.view.original_count} 列 / 调整返回 ${this.view.adjusted_count} 列 · 时刻变化 ${this.view.changed_train_ids.length} 列 · 窗口内 ${nearby.length} 列 / 筛选 ${visible.length} 列 · ${clock(start)} — ${clock(end)}${this.view.partial_count||this.view.not_returned_count?' · 存在未返回节点':''}`;
            this.note.textContent=`${this.axis==='running_time'?this.view.running_time_axis_note:this.view.spatial_note} ${this.view.time_note} ${this.view.coverage_note} 观察时刻仅用于读图，未接入现场实绩。`;
            const directions=this.view.direction_counts;
            if(directions&&directions.station_order_forward>0&&directions.station_order_reverse===0){
                this.status.textContent+=' · 反向列车数据未提供';
                this.note.textContent+=' 当前输入仅含顺站序方向运行线，未生成反向列车。';
            }
            const width=1400, left=148, right=114, panelHeight=this.mode==='split'?370:530;
            const panels=this.mode==='split'?2:1;const height=panels*panelHeight+28;
            const svg=svgNode('svg',{viewBox:`0 0 ${width} ${height}`,role:'img','aria-label':'KARail调度前后时间—站序运行图',class:'tt-svg'});
            svg.append(svgNode('title',{},'KARail · 调度前后运行图'),svgNode('desc',{},this.note.textContent));
            const x=time=>left+(time-start)/(end-start)*(width-left-right);
            const defs=svgNode('defs');svg.append(defs);
            for(let panel=0;panel<panels;panel++) {
                const top=panel*panelHeight+42,bottom=panel*panelHeight+(panelHeight-60);
                const proportion=this.axis==='running_time';
                const last=this.view.stations[this.view.stations.length-1];
                const maximum=proportion?last.running_time_position:last.position;
                const y=position=>top+(proportion?this.view.stations[position].running_time_position:position)/Math.max(1,maximum)*(bottom-top);
                const clipId=`karail-time-clip-${panel}`;
                const clip=svgNode('clipPath',{id:clipId});clip.append(svgNode('rect',{x:left,y:top-12,width:width-left-right,height:bottom-top+24}));defs.append(clip);
                svg.append(svgNode('rect',{x:left,y:top,width:width-left-right,height:bottom-top,fill:'#fbfdff'}));
                const panelLabel=panels===1?'京广高铁 北京西—安阳东 · 调整计划图（基本图背景）':panel===0?'基本运行图 · 计划时刻':'调整运行图 · 求解器返回计划';
                svg.append(svgNode('text',{x:left,y:top-19,class:'tt-panel-title'},panelLabel));
                for(const station of this.view.stations){
                    svg.append(svgNode('line',{x1:left,x2:width-right,y1:y(station.position),y2:y(station.position),class:'tt-station-grid'}),
                        svgNode('text',{x:left-10,y:y(station.position)+4,'text-anchor':'end',class:'tt-station-label'},station.name),
                        svgNode('text',{x:width-right+8,y:y(station.position)+4,class:'tt-station-label'},station.name));
                }
                const span=end-start;const tick=this.grid==='auto'?(span<=10800?120:span<=28800?600:3600):Number(this.grid);
                const drawingTick=Math.max(tick,Math.ceil(span/1200/tick)*tick);
                for(let time=Math.ceil(start/drawingTick)*drawingTick;time<=end;time+=drawingTick){
                    const hour=time%3600===0, ten=time%600===0;
                    svg.append(svgNode('line',{x1:x(time),x2:x(time),y1:top,y2:bottom,class:`tt-time-grid ${hour?'hour':ten?'ten':'minor'}`}));
                    const labelTick=Math.max(600,Math.ceil(span/12/600)*600);
                    if(time%labelTick===0||hour)svg.append(svgNode('text',{x:x(time),y:top-6,'text-anchor':'middle',class:'tt-time-label'},clock(time).slice(0,5)),
                        svgNode('text',{x:x(time),y:bottom+20,'text-anchor':'middle',class:'tt-time-label'},clock(time).slice(0,5)));
                }
                const paths=svgNode('g',{'clip-path':`url(#${clipId})`});svg.append(paths);
                const drawingTrains=this.context?nearby:visible;
                const selectedIds=new Set(trains.map(t=>t.train_id));
                for(const side of panels===1?['original','adjusted']:[panel===0?'original':'adjusted']) {
                    for(const train of drawingTrains){
                        const focused=selectedIds.has(train.train_id);
                        if(side==='adjusted'&&panels===1&&!(train.changed||this.selected===train.train_id||train.coverage==='added'||train.coverage==='partial'))continue;
                        const stops=train[side];if(!stops.length)continue;
                        const coords=points(stops);const d=coords.map(([time,position],i)=>`${i?'L':'M'} ${x(time).toFixed(3)} ${y(position).toFixed(3)}`).join(' ');
                        const path=svgNode('path',{d,class:`tt-run ${side}${this.selected===train.train_id?' selected':''}${focused?'':' context'}${train.changed?' changed':''}`,fill:'none','data-train-id':train.train_id,
                            tabindex:0,role:'button','aria-label':`${train.train_id} ${side==='original'?'原图':'调整图'}，选择查看到发时刻`});
                        path.append(svgNode('title',{},`${train.train_id} · ${side==='original'?'原图':'调整图'} · ${coverageText[train.coverage]}`));paths.append(path);
                        if(this.selected===train.train_id||side==='original'){
                            // 标签置于区间运行段中部，避开站名线上的到发时刻。
                            const segments=coords.slice(1).map((point,index)=>[coords[index],point])
                                .filter(([a,b])=>a[1]!==b[1]&&(a[0]+b[0])/2>=start&&(a[0]+b[0])/2<=end);
                            const segment=segments[Math.floor(segments.length/2)];
                            const point=segment?[(segment[0][0]+segment[1][0])/2,(y(segment[0][1])+y(segment[1][1]))/2]:null;
                            if(point)paths.append(svgNode('text',{x:x(point[0])+4,y:point[1]+(side==='original'?-4:13),class:`tt-run-label ${side}${focused?'':' context'}`},train.train_id));
                        }
                        if(this.selected===train.train_id){
                            for(const stop of stops){
                                for(const [kind,time] of [['到',stop.arrival_seconds],['发',stop.departure_seconds]]){
                                    if(kind==='发'&&stop.arrival_seconds===stop.departure_seconds)continue;
                                    if(time<start||time>end)continue;
                                    const marker=svgNode('circle',{cx:x(time),cy:y(stop.position),r:2.3,class:`tt-event ${side}`});
                                    marker.append(svgNode('title',{},`${train.train_id} ${stop.station_name} ${kind} ${clock(time)}`));paths.append(marker);
                                    if(side==='adjusted'||panels===2){
                                        const text=clock(time);const short=time%60===0?text.slice(0,5):text;
                                        let anchor=kind==='到'?'end':'start',labelX=x(time)+(kind==='到'?-4:4);
                                        const textWidth=short.length*5;
                                        if(anchor==='end'&&labelX-textWidth<left+2){anchor='start';labelX=x(time)+4;}
                                        else if(anchor==='start'&&labelX+textWidth>width-right-2){anchor='end';labelX=x(time)-4;}
                                        paths.append(svgNode('text',{x:labelX,y:y(stop.position)+(kind==='到'?-5:11),'text-anchor':anchor,class:'tt-event-time'},short));
                                    }
                                }
                            }
                        }
                    }
                }
                if(this.reference>=start&&this.reference<=end){
                    svg.append(svgNode('line',{x1:x(this.reference),x2:x(this.reference),y1:top,y2:bottom,class:'tt-observation-line'}),
                        svgNode('text',{x:x(this.reference)+4,y:bottom+36,class:'tt-observation-label'},`观察 ${clock(this.reference)}`));
                }
            }
            svg.append(svgNode('text',{x:left,y:height-4,class:'tt-axis-caption'},this.axis==='running_time'?'纵轴：项目区间最小运行时分比例（非公里、非实测速度）':'纵轴：项目等距站序（非公里、非实测速度）'));
            this.svg=svg;this.canvas.replaceChildren(svg);this.renderDetail();
        }
        renderDetail() {
            const train=this.view.trains.find(t=>t.train_id===this.selected);
            if(!train){this.detail.replaceChildren(element('p','点击运行线，或从上方选择车次，逐站核对调整前后到发时刻。'));return;}
            const heading=element('div',null,'tt-detail-heading');heading.append(element('h3',train.train_id),element('span',coverageText[train.coverage]),
                this.button('返回筛选车次',()=>{this.selected='';this.select.value='';this.fit();this.render();}));
            const table=element('table',null,'tt-detail-table');const thead=element('thead');const row=element('tr');
            ['节点','原到达','调整到达','到达变化','原出发','调整出发','出发变化'].forEach(text=>{const cell=element('th',text);cell.scope='col';row.append(cell);});thead.append(row);
            const body=element('tbody');
            for(const stop of train.deltas){
                const tr=element('tr');const cells=[stop.station_name,stop.original?.arrival_time??'未返回',stop.adjusted?.arrival_time??'未返回',delta(stop.arrival_delta_seconds),stop.original?.departure_time??'未返回',stop.adjusted?.departure_time??'未返回',delta(stop.departure_delta_seconds)];
                cells.forEach((text,index)=>tr.append(element('td',text,(index===3||index===6)&&stop[index===3?'arrival_delta_seconds':'departure_delta_seconds']>0?'tt-delay':'')));body.append(tr);
            }
            table.append(thead,body);const scroll=element('div',null,'tt-detail-scroll');scroll.tabIndex=0;scroll.append(table);this.detail.replaceChildren(heading,scroll);
        }
        export() {
            const copy=this.svg.cloneNode(true);
            const style=svgNode('style',{},'.tt-run{stroke:#6f7881;stroke-width:.85}.tt-run.adjusted{stroke:#bd342c;stroke-width:1.6}.tt-run.selected.original{stroke:#173b61;stroke-width:2}.tt-run.selected.adjusted{stroke-width:2}.context{opacity:.32}.tt-station-grid{stroke:#657b70;stroke-width:.7}.tt-time-grid{stroke:#c5cfc7;stroke-width:.4}.tt-time-grid.ten{stroke:#9bac9b;stroke-width:.75}.tt-time-grid.hour{stroke:#647d69;stroke-width:1.2}text{font-family:Microsoft YaHei,Arial,sans-serif;font-size:11px;fill:#364a3c}.tt-station-label{font-size:9px}.tt-panel-title{font-size:14px;font-weight:600;fill:#153957}.tt-run-label.original{fill:#3c4e61}.tt-run-label.adjusted,.tt-event-time{fill:#bd342c}.tt-event{fill:white;stroke:#173b61;stroke-width:1.2}.tt-event.adjusted{stroke:#bd342c}.tt-event-time{font-size:8px;paint-order:stroke;stroke:white;stroke-width:2px}.tt-observation-line{stroke:#176c8d;stroke-width:1;stroke-dasharray:4 3}.tt-observation-label,.tt-axis-caption{font-size:10px;fill:#176c8d}');
            copy.prepend(style);
            const text=new XMLSerializer().serializeToString(copy);
            const url=URL.createObjectURL(new Blob([text],{type:'image/svg+xml;charset=utf-8'}));
            const anchor=element('a');anchor.href=url;anchor.download='KARail_运行图.svg';anchor.click();setTimeout(()=>URL.revokeObjectURL(url),1000);
        }
        destroy(){if(this.expanded)this.expand(false);document.removeEventListener('keydown',this.escapeHandler);this.container.replaceChildren();}
    }
    global.KARailTimetable={mount:(container,view)=>new Workspace(container,view),clock,delta,points};
})(typeof window==='undefined'?globalThis:window);
