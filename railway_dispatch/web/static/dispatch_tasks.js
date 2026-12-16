// Durable task viewer. Polling is a subscription, never execution ownership.
(function () {
    function newCommandKey() {
        return globalThis.crypto?.randomUUID?.() || ('workspace_' + Date.now() + '_' + Math.random().toString(16).slice(2));
    }
    function createViewer({containerId='chatMessages',idPrefix='managed-',publishStages=true,onTask=null,onError=null}={}) {
    let generation=0;
    const cache=new Map();
    async function api(path,body) {
        const response=await fetch('/api/dispatch/tasks'+path,body===undefined?{cache:'no-store'}:{
            method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)});
        const data=await response.json();
        if(!response.ok||!data.success)throw new Error(data.message||'任务请求失败');
        return data;
    }
    function button(label,action) {
        const node=document.createElement('button');node.className='btn';node.textContent=label;
        node.onclick=async()=>{node.disabled=true;try{await action();}catch(error){showToast(error.message,'error');}finally{node.disabled=false;}};
        return node;
    }
    function showInspection(entry,label,value,revision,token) {
        if(token!==generation||entry.revision!==revision)return false;
        entry.inspectionTitle.textContent=label;
        entry.inspectionContent.textContent=JSON.stringify(value,null,2);
        entry.inspection.hidden=false;entry.inspection.open=true;
        return true;
    }
    async function showHandoff(entry,task,token) {
        const {handoff}=await api('/'+task.id+'/handoff');
        if(token!==generation||entry.revision!==task.revision)return;
        if(handoff.task_revision!==task.revision){entry.revision=null;throw new Error('任务版本已变化，请重新读取诊断');}
        entry.handoffTitle.textContent=handoff.historical?'历史自动流程诊断（后端记录）':'人工交接诊断（后端记录）';
        entry.handoffContent.textContent=handoff.display_text;
        entry.handoffSource.hidden=!handoff.source_url;
        entry.handoffSource.href=handoff.source_url||'';
        entry.handoff.hidden=false;
    }
    function commandKey(entry,kind,payload) {
        const signature=JSON.stringify(payload);
        entry.commandKeys??={};
        const prior=entry.commandKeys[kind];
        if(!prior||prior.signature!==signature)entry.commandKeys[kind]={signature,key:newCommandKey()};
        return entry.commandKeys[kind].key;
    }
    function stopButton(entry,task) {
        return button('显式终止任务',async()=>{
            await api('/'+task.id+'/stop',{});entry.revision=null;
        });
    }
    function manualCommandAccepted(entry,task,command) {
        entry.manualCommandId=command.id;
        entry.revision=null;
        entry.commands.textContent=JSON.stringify(command,null,2);
        entry.actions.replaceChildren(stopButton(entry,task));
    }
    function panel(task) {
        const id=idPrefix+task.id;
        let entry=cache.get(task.id);
        if(entry&&!document.getElementById(id)){entry.diagram?.destroy();cache.delete(task.id);}
        entry=cache.get(task.id);
        if(!entry) {
            const root=document.createElement('section');root.id=id;root.className='chat-message agent';
            const title=document.createElement('p'),events=document.createElement('pre'),commands=document.createElement('pre'),facts=document.createElement('pre'),actions=document.createElement('div');
            const notice=document.createElement('p');notice.setAttribute('role','status');notice.className='task-operator-notice';
            const inspection=document.createElement('details'),inspectionTitle=document.createElement('summary'),inspectionContent=document.createElement('pre');
            const handoff=document.createElement('section'),handoffTitle=document.createElement('p'),handoffContent=document.createElement('pre'),handoffSource=document.createElement('a');
            handoff.hidden=true;handoffContent.style.whiteSpace='pre-wrap';handoffContent.style.maxHeight='360px';handoffContent.style.overflow='auto';
            handoffSource.textContent='查看完整自动流程诊断来源 JSON';handoffSource.target='_blank';handoffSource.rel='noopener';
            handoff.append(handoffTitle,handoffContent,handoffSource);
            inspection.hidden=true;inspection.append(inspectionTitle,inspectionContent);
            for(const pre of [events,commands,facts,inspectionContent]){pre.style.whiteSpace='pre-wrap';pre.style.maxHeight='260px';pre.style.overflow='auto';}
            root.append(title,notice,events,commands,facts,handoff,inspection,actions);document.getElementById(containerId).appendChild(root);
            entry={root,title,notice,events,commands,facts,handoff,handoffTitle,handoffContent,handoffSource,inspection,inspectionTitle,inspectionContent,actions,cursor:0,history:[],revision:null};cache.set(task.id,entry);
        }
        entry.title.textContent='调度任务 '+task.id+' · '+task.state+' · 输入版本 '+task.input_version;
        return entry;
    }
    async function renderCandidate(entry,task,actions,token) {
        let detail;
        try{detail=await api('/'+task.id+'/candidate');}
        catch(error){entry.revision=null;throw error;}
        if(token!==generation)return false;
        if(detail.task.revision!==task.revision){entry.revision=null;return false;}
        const candidate=detail.candidate;
        const explanation=candidate.l4_result.natural_language_plan||JSON.stringify(candidate.l4_result,null,2);
        entry.facts.textContent=(task.state==='completed'?'已提交历史方案 · 提交版本 '+(task.summary.committed_version||'未提供')+'\n':'')+explanation;
        const link=document.createElement('a');link.textContent=task.state==='completed'?'查看历史方案与证据 JSON':'查看完整候选与证据 JSON';
        link.href=(window.API_PREFIX||'')+'/api/dispatch/tasks/'+task.id+'/candidate';link.target='_blank';link.rel='noopener';entry.actions.appendChild(link);
        const observations=candidate.l2_result?.tool_evidence?.observations;
        if(Array.isArray(observations)&&observations.length){
            const evidence=document.createElement('div');entry.actions.appendChild(evidence);
            entry.actions.appendChild(button('查看本轮工具预览与完整返回',()=>{
                evidence.replaceChildren();
                if(window.KARailEvidence?.renderToolObservations)window.KARailEvidence.renderToolObservations(observations,evidence,document);
                else showInspection(entry,'本轮工具预览与完整返回',observations,task.revision,token);
            }));
        }
        if(actions.confirm)entry.actions.appendChild(button('确认提交此版本',async()=>{
            await api('/'+task.id+'/confirm',{expected_revision:task.revision,candidate_sha256:task.summary.candidate_sha256,
                command_key:commandKey(entry,'confirm',{expected_revision:task.revision,candidate_sha256:task.summary.candidate_sha256})});entry.revision=null;
        }));
        if(actions.sync_receipt){
            entry.facts.textContent+='\n运行图已提交，检查点回执待同步。';
            entry.actions.appendChild(button('补记检查点回执',async()=>{
                await api('/'+task.id+'/confirm',{action:'sync_receipt',expected_revision:task.revision});entry.revision=null;
            }));
        }
        return true;
    }
    function renderInput(entry,task,action) {
        const input=document.createElement('textarea');input.setAttribute('aria-label','补充或纠正该任务原文');
        input.placeholder='填写补充事实或纠正内容。保存为新输入版本，原候选失效并重新核对。';
        entry.actions.appendChild(input);
        const objective=document.createElement('select');objective.setAttribute('aria-label','纠正后的优化目标');
        for(const [value,label] of [['','按原文识别目标'],['min_total_delay','最小化总延误'],['min_max_delay','最小化最大延误'],['min_avg_delay','最小化列车最大延误均值']]) {
            const option=document.createElement('option');option.value=value;option.textContent=label;objective.appendChild(option);
        }
        objective.value=task.optimization_objective||'';entry.actions.appendChild(objective);
        entry.actions.appendChild(button(action==='correct'?'纠正并请求旧执行停止':'提交此任务的新输入版本',async()=>{
            await api('/'+task.id+'/'+action,{
                expected_revision:task.revision,user_input:input.value,
                optimization_objective:objective.value||null,command_key:newCommandKey()});entry.revision=null;
        }));
    }
    function renderManual(entry,task,token) {
        entry.actions.appendChild(button('查看人工方案核验记录',async()=>{
            const history=await api('/'+task.id+'/manual-proposals');
            if(!showInspection(entry,'人工方案核验记录',history.proposals.map(row=>({id:row.id,state:row.state,summary:row.summary})),task.revision,token))return;
            for(const proposal of history.proposals.filter(row=>row.can_continue)) {
                entry.actions.appendChild(button('核对后继续人工方案 '+proposal.id,async()=>{
                    const response=await api('/'+task.id+'/manual-proposals',{
                        expected_revision:proposal.base_revision,command_key:proposal.command_key,proposal:proposal.proposal});
                    manualCommandAccepted(entry,task,response.command);
                }));
            }
        }));
        const manual=document.createElement('textarea');manual.setAttribute('aria-label','完整人工时刻表JSON');
        manual.rows=10;manual.style.width='100%';
        manual.placeholder='先读取完整模板，编辑完整时刻表JSON后提交后端核验。';
        entry.actions.appendChild(button('读取人工方案模板',async()=>{
            const response=await api('/'+task.id+'/manual-template');
            manual.value=JSON.stringify(response.template,null,2);
            manual.datasetRevision=response.task_revision;
        }));
        entry.actions.appendChild(manual);
        entry.actions.appendChild(button('核验人工时刻表（尚不提交有效图）',async()=>{
            const payload={expected_revision:manual.datasetRevision??task.revision,proposal:JSON.parse(manual.value)};
            const response=await api('/'+task.id+'/manual-proposals',{
                ...payload,command_key:commandKey(entry,'manual',payload)});
            manualCommandAccepted(entry,task,response.command);
        }));
    }
    async function update(taskId,token) {
        const cursor=document.getElementById(idPrefix+taskId) ? cache.get(taskId)?.cursor??0 : 0;
        const result=await api('/'+encodeURIComponent(taskId)+'/workbench?after='+cursor);
        if(token!==generation)return;
        const {task,actions,commands}=result;
        const entry=panel(task);
        for(const event of result.events){entry.cursor=event.seq;entry.history.push(event);
            if(publishStages&&event.kind==='stage')window.KARailEvidence?.recordStage(event.payload,document);}
        entry.history=entry.history.slice(-200);
        entry.events.textContent=entry.history.slice(-12).map(event=>{
            const value=event.payload;
            return event.seq+' · '+event.kind+' · '+[value.stage||value.tool,value.status||value.state,
                value.execution_context?.label,value.execution_context?.identity?.run_id,
                value.call_id||value.input_version||value.version].filter(Boolean).join(' · ');
        }).join('\n');
        // A poll started before the POST may still carry the previous command list.
        if(entry.manualCommandId&&!commands.some(row=>row.id===entry.manualCommandId))return task;
        entry.manualCommandId=null;
        entry.notice.textContent=result.operator_notice||'';
        entry.notice.hidden=!result.operator_notice;
        entry.commands.textContent=commands.length?'后台命令回执（完整记录见下方链接）\n'+JSON.stringify(commands,null,2):'';
        const controlVersion=JSON.stringify([actions,commands.map(row=>[row.id,row.revision,row.state])]);
        // A renewed subscription needs fresh callbacks even when domain state is unchanged.
        if(entry.subscription===token&&entry.revision===task.revision&&entry.controlVersion===controlVersion)return task;
        entry.subscription=token;
        entry.controlVersion=controlVersion;
        entry.revision=task.revision;
        entry.inspection.hidden=true;entry.inspectionContent.textContent='';
        entry.handoff.hidden=true;
        entry.memoryContainer?.replaceChildren();
        if(entry.diagram&&entry.diagramSha!==task.summary.candidate_sha256){entry.diagram.destroy();entry.diagram=null;}
        entry.actions.replaceChildren();entry.facts.textContent=task.summary.reason||task.summary.error||'';
        for(const row of commands) {
            const detail=document.createElement('a');detail.textContent='查看后台命令 '+row.id;
            detail.href=row.detail_url;detail.target='_blank';detail.rel='noopener';entry.actions.appendChild(detail);
            if(actions.retry_commands.includes(row.id))entry.actions.appendChild(button('核对后继续后台命令 '+row.id,async()=>{
                await api('/'+task.id+'/commands/'+row.id+'/retry',{
                    expected_command_revision:row.revision,expected_task_revision:task.revision});entry.revision=null;
            }));
        }
        const history=document.createElement('a');history.textContent='查看原始输入版本记录';
        history.href=(window.API_PREFIX||'')+'/api/dispatch/tasks/'+task.id+'/inputs';history.target='_blank';history.rel='noopener';entry.actions.appendChild(history);
        const eventLog=document.createElement('a');eventLog.textContent='查看任务事件原始记录';
        eventLog.href=(window.API_PREFIX||'')+'/api/dispatch/tasks/'+task.id+'/events?after=0';eventLog.target='_blank';eventLog.rel='noopener';entry.actions.appendChild(eventLog);
        if(actions.handoff) {
            entry.actions.appendChild(button('查看自动流程诊断',()=>showHandoff(entry,task,token)));
        }
        entry.actions.appendChild(button('查看模型调用与用量记录',async()=>{
            const response=await api('/'+task.id+'/usage');
            showInspection(entry,'模型调用与用量',response.usage,task.revision,token);
        }));
        entry.actions.appendChild(button('查看工具执行与失败记录',async()=>{
            const response=await api('/'+task.id+'/tools');
            if(token!==generation)return;
            showInspection(entry,'工具执行与失败记录',response.audit,task.revision,token);
        }));
        const showMemory=(record,preview=false)=>{
            if(token!==generation)return;
            if(!window.KARailMemory)throw new Error('记忆证据组件未加载');
            if(!entry.memoryContainer){entry.memoryContainer=document.createElement('div');
                entry.memoryContainer.style.maxHeight='520px';entry.memoryContainer.style.overflow='auto';
                entry.memoryContainer.style.whiteSpace='pre-wrap';entry.root.appendChild(entry.memoryContainer);}
            window.KARailMemory.render(entry.memoryContainer,record,document,preview);
        };
        entry.actions.appendChild(button('查看本次使用的记忆与证据',async()=>{
            const response=await api('/'+task.id+'/memory');
            if(response.memory.task_revision!==task.revision||entry.revision!==task.revision){entry.revision=null;throw new Error('输入版本已变化，请刷新');}
            showMemory(response.memory);
        }));
        const memoryQuery=document.createElement('input');memoryQuery.setAttribute('aria-label','历史经验检索原文');
        memoryQuery.placeholder='检索相关经验与知识（仅预览）';entry.actions.appendChild(memoryQuery);
        entry.actions.appendChild(button('检索参考（不重算任务）',async()=>{
            const response=await api('/'+task.id+'/memory/search',{query:memoryQuery.value});
            showMemory(response.memory,true);
        }));
        if(actions.queue)entry.actions.appendChild(button(actions.queue==='review'?'核对排队恢复摘要':'登记后台执行（按队列顺序）',async()=>{
            if(actions.queue==='review'){
                const response=await api('/'+task.id+'/queue-review');const review=response.review;
                if(!showInspection(entry,'排队恢复核对',review,task.revision,token))return;
                entry.actions.appendChild(button('按此摘要继续排队',async()=>{
                    await api('/'+task.id+'/activate',{expected_revision:review.revision,review_token:review.review_token});entry.revision=null;
                }));
                return;
            }
            await api('/'+task.id+'/activate',{expected_revision:task.revision});entry.revision=null;
        }));
        if(actions.candidate&&!(await renderCandidate(entry,task,actions,token)))return;
        if(actions.recovery)entry.actions.appendChild(button('核对恢复摘要',async()=>{
            const response=await api('/'+task.id+'/recovery');const review=response.recovery;
            if(!showInspection(entry,'检查点恢复核对',review,task.revision,token))return;
            if(review.display_text)entry.inspectionContent.textContent=review.display_text+'\n\n'+entry.inspectionContent.textContent;
            if(review.resume_allowed)entry.actions.appendChild(button('按此摘要继续',async()=>{
                const payload={expected_revision:review.revision,expected_next_stage:review.expected_next_stage};
                await api('/'+task.id+'/resume',{...payload,command_key:commandKey(entry,'resume',payload)});entry.revision=null;
            }));
        }));
        if(actions.input)renderInput(entry,task,actions.input);
        if(actions.stop)entry.actions.appendChild(stopButton(entry,task));
        if(actions.diagram)entry.actions.appendChild(button('查看本任务运行图与时刻表',async()=>{
            const response=await api('/'+task.id+'/candidate-view');
            if(token!==generation)return;
            if(response.task_revision!==task.revision||response.candidate_sha256!==task.summary.candidate_sha256){entry.revision=null;throw new Error('候选版本已变化，请重新读取');}
            if(!window.KARailTimetable)throw new Error('运行图展示组件未加载');
            if(!entry.diagramContainer){entry.diagramContainer=document.createElement('div');entry.root.appendChild(entry.diagramContainer);}
            entry.diagram?.destroy();entry.diagramSha=response.candidate_sha256;
            entry.diagram=window.KARailTimetable.mount(entry.diagramContainer,response.diagram_view);
        }));
        if(actions.manual)renderManual(entry,task,token);
        if(actions.show_handoff) {
            try{await showHandoff(entry,task,token);}
            catch(error){if(token===generation&&entry.revision===task.revision){
                entry.handoffTitle.textContent='人工交接诊断读取失败';entry.handoffContent.textContent=error.message+'；可点击“查看自动流程诊断”重试。';
                entry.handoffSource.hidden=true;entry.handoff.hidden=false;
            }}
        }
        return task;
    }
    function subscribe(read) {
        const token=++generation;
        function report(error) {
            if(token!==generation)return;
            console.warn('持久任务查看：',error.message);
            onError?.(error);
        }
        async function poll(){
            if(token!==generation)return;
            try {
                const identifiers=await read();
                for(const taskId of identifiers) {
                    if(token!==generation)return;
                    // A revision conflict belongs to this task, not the entire subscription.
                    try {
                        const task=await update(taskId,token);
                        if(token!==generation)return;
                        if(task)onTask?.(task);
                    } catch(error) {
                        report(error);
                    }
                }
            } catch(error) {
                report(error);
            } finally {
                if(token===generation)setTimeout(poll,2000);
            }
        }
        poll();
    }
    function stopWatching(){generation++;for(const entry of cache.values()){entry.diagram?.destroy();entry.diagram=null;}}
    return {watch:session=>subscribe(async()=> (await api('?view=workbench&session_id='+encodeURIComponent(session))).tasks.map(task=>task.id)),
        watchTask:taskId=>subscribe(()=>[taskId]),stopWatching,
        clear:()=>{stopWatching();cache.clear();document.getElementById(containerId)?.replaceChildren();}};
    }
    window.KARailTasks=Object.assign(createViewer(),{createViewer,newCommandKey});
})();
