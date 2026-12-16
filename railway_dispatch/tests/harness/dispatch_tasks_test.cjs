// Minimal DOM fixtures exercise viewer retry/confirmation, not model behavior.
const assert=require('node:assert/strict');
const vm=require('node:vm');
const fs=require('node:fs');
class Element {
    constructor(tag){this.tag=tag;this.children=[];this.textContent='';this.id='';this.value='';this.style={};}
    append(...nodes){this.children.push(...nodes);}
    appendChild(node){this.children.push(node);return node;}
    replaceChildren(...nodes){this.children=[...nodes];}
    setAttribute(){}
}
const root=new Element('div');root.id='chatMessages';
const find=(node,predicate)=>predicate(node)?node:node.children.map(child=>find(child,predicate)).find(Boolean);
let candidateCalls=0;
let commands=[],usageGate=null,handoffGate=null,denyConfirmation=false;
let diagramMounts=0,diagramDestroys=0;
const posts=[],timers=[];
const renderedMemory=[],renderedObservations=[];
const task={id:'fixture-task',state:'awaiting_confirmation',input_version:'1',revision:2,summary:{candidate_sha256:'fixture-hash'}};
const window={KARailEvidence:{renderToolObservations:records=>renderedObservations.push(records)},KARailMemory:{render:(container,record,document,preview)=>renderedMemory.push({record,preview})},KARailTimetable:{mount:(container,view)=>{
    assert.equal(view.contract_version,'karail.timetable-view.v1');diagramMounts++;
    return {destroy:()=>{diagramDestroys++;}};
}}};
const context=vm.createContext({window,document:{createElement:tag=>new Element(tag),getElementById:id=>find(root,node=>node.id===id)},
    console:{warn:()=>{}},setTimeout:fn=>timers.push(fn),showToast:()=>{},
    fetch:async(url,options)=>{
        if(options?.method==='POST'&&url.includes('/manual-proposals')){
            posts.push({url,body:JSON.parse(options.body)});
            commands=[{id:'cmd-manual',kind:'manual',revision:2,state:'completed',
                result:{proposal:{state:'rejected',summary:{validation_result:{is_valid:false}}}}}];
            return {ok:true,status:202,json:async()=>({success:true,command:{id:'cmd-manual',state:'queued'}})};
        }
        if(url.endsWith('/memory/search')){
            posts.push({url,body:JSON.parse(options.body)});
            return {ok:true,json:async()=>({success:true,preview_only:true,memory:{query:JSON.parse(options.body).query}})};
        }
        if(options?.method==='POST'){posts.push({url,body:JSON.parse(options.body)});return {ok:true,json:async()=>({success:true})};}
        if(url.endsWith('/memory'))return {ok:true,json:async()=>({success:true,memory:{task_revision:task.revision,context:{contract_version:'karail_memory_context_v1'}}})};
        if(url.includes('/workbench?')){
            const state=task.state, busy=commands.some(row=>['queued','running'].includes(row.state));
            const candidate=['awaiting_confirmation','completed'].includes(state);
            const actions={
                queue:state==='queued'?(task.queue_review_required?'review':'activate'):null,
                input:state==='running'&&task.input_revision_supported!==false?'correct':null,
                stop:!['completed','terminated'].includes(state),
                recovery:state==='recovery_pending'&&!busy,
                manual:['needs_manual','awaiting_confirmation'].includes(state)&&!busy,
                confirm:state==='awaiting_confirmation'&&!busy&&!denyConfirmation,
                sync_receipt:state==='completed'&&task.summary.checkpoint_commit_ack?.recorded!==true,
                candidate:candidate&&!busy,diagram:candidate,
                handoff:['needs_manual','recovery_pending','awaiting_confirmation','completed'].includes(state),
                show_handoff:state==='needs_manual',
                retry_commands:commands.filter(row=>row.state==='interrupted').map(row=>row.id)
            };
            return {ok:true,json:async()=>({success:true,task,commands,actions,events:[],
                operator_notice:state==='needs_manual'?'等待人工接管（后端投影）':null})};
        }
        if(url.endsWith('/handoff')) {
            const handoff=handoffGate?await handoffGate:{task_revision:task.revision,
                display_text:'后端诊断：terminal_fcfs失败 <文本保持原样>',historical:task.state==='completed',
                source_url:'/api/dispatch/tasks/fixture-task/handoff/source?run_id=recorded-run'};
            return {ok:true,json:async()=>({success:true,handoff})};
        }
        if(url==='/api/dispatch/tasks/fixture-task')return {ok:true,json:async()=>({success:true,task})};
        if(url.endsWith('/usage')){
            const usage=usageGate?await usageGate:{recorded_calls:1};
            return {ok:true,json:async()=>({success:true,usage})};
        }
        if(url.endsWith('/tools'))return {ok:true,json:async()=>({success:true,audit:{recorded_calls:2,
            calls:[{execution_id:'tool-fixture',call_id:'original-model-id',error_code:'invalid_result'}]}})};
        if(url.includes('/manual-template'))return {ok:true,json:async()=>({success:true,task_revision:6,template:{schedule:{fixture:[]}}})};
        if(url.includes('/candidate-view'))return {ok:true,json:async()=>({success:true,task_revision:task.revision,
            candidate_sha256:task.summary.candidate_sha256,diagram_view:{contract_version:'karail.timetable-view.v1'}})};
        if(url.includes('/queue-review'))return {ok:true,json:async()=>({success:true,review:{task_id:task.id,
            revision:task.revision,review_token:'current-service-token',request:{user_input:'cold queue input'}}})};
        if(url.includes('/recovery'))return {ok:true,json:async()=>({success:true,recovery:{
            resume_allowed:true,expected_next_stage:'L3',next_nodes:['L1'],revision:4,
            display_text:'后端恢复摘要：记录的执行异常；继续L3，不重算上游。'}})};
        if(url.includes('/candidate')){
            candidateCalls++;
            if(candidateCalls===1)return {ok:false,json:async()=>({success:false,message:'transient candidate error'})};
            return {ok:true,json:async()=>({success:true,task,candidate:{l4_result:{natural_language_plan:'program facts'},
                l2_result:{tool_evidence:{observations:[{call_id:'actual-backend-id',model_observation:{result:{truncated:true}}}]}}}})};
        }
        return {ok:true,json:async()=>url.includes('/events')?{success:true,events:[]}:{success:true,tasks:[task]}};
    }});
vm.runInContext(fs.readFileSync('web/static/dispatch_tasks.js','utf8'),context);
const settle=()=>new Promise(resolve=>setImmediate(resolve));
async function main(){
    window.KARailTasks.watch('fixture-chat');await settle();await settle();
    assert.equal(candidateCalls,1);
    await timers.shift()();await settle();
    assert.equal(candidateCalls,2,'failed candidate retrieval must retry at the same task revision');
    const confirm=find(root,node=>node.tag==='button'&&node.textContent==='确认提交此版本');
    assert.ok(confirm);
    assert.equal(find(root,node=>node.tag==='a'&&node.textContent==='查看任务事件原始记录').href,
        '/api/dispatch/tasks/fixture-task/events?after=0');
    const candidateExplanation=find(root,node=>node.tag==='pre'&&node.textContent==='program facts');
    await find(root,node=>node.tag==='button'&&node.textContent==='查看模型调用与用量记录').onclick();
    assert.equal(candidateExplanation.textContent,'program facts','usage lookup must preserve the candidate explanation');
    const usageDetails=find(root,node=>node.tag==='pre'&&node.textContent.includes('"recorded_calls": 1'));
    assert.ok(usageDetails,'usage remains accessible in its own view');
    assert.notEqual(usageDetails,candidateExplanation);
    find(root,node=>node.tag==='details').hidden=true;
    window.KARailTasks.watch('fixture-chat');await settle();await settle();
    await find(root,node=>node.tag==='button'&&node.textContent==='查看模型调用与用量记录').onclick();
    assert.ok(find(root,node=>node.tag==='details'&&!node.hidden&&node.open),
        'resubscribing at the same task revision must bind inspection actions to the active subscription');
    await find(root,node=>node.tag==='button'&&node.textContent==='查看本轮工具预览与完整返回').onclick();
    assert.equal(renderedObservations[0][0].call_id,'actual-backend-id');
    assert.equal(renderedObservations[0][0].model_observation.result.truncated,true);
    await confirm.onclick();
    assert.equal(posts[0].body.expected_revision,2);
    assert.equal(posts[0].body.candidate_sha256,'fixture-hash');
    await find(root,node=>node.tag==='button'&&node.textContent==='查看本任务运行图与时刻表').onclick();
    assert.equal(diagramMounts,1);
    window.KARailTasks.stopWatching();
    assert.equal(diagramDestroys,1);
    const calls=candidateCalls;
    await timers.shift()();await settle();
    assert.equal(candidateCalls,calls,'stopped subscriptions must not continue polling');
    task.state='recovery_pending';task.revision=4;
    window.KARailTasks.watch('fixture-chat');await settle();await settle();
    await find(root,node=>node.tag==='button'&&node.textContent==='核对恢复摘要').onclick();
    assert.ok(find(root,node=>node.tag==='pre'&&node.textContent.startsWith('后端恢复摘要：记录的执行异常')),
        'recovery view directly presents backend diagnostic text');
    await find(root,node=>node.tag==='button'&&node.textContent==='按此摘要继续').onclick();
    assert.equal(posts[1].body.expected_next_stage,'L3','viewer must submit backend choice, not derive a node');
    assert.equal(posts[1].body.expected_revision,4);
    window.KARailTasks.stopWatching();
    task.state='awaiting_confirmation';task.revision=6;
    window.KARailTasks.watch('fixture-chat');await settle();await settle();
    await find(root,node=>node.tag==='button'&&node.textContent==='读取人工方案模板').onclick();
    await find(root,node=>node.tag==='button'&&node.textContent==='核验人工时刻表（尚不提交有效图）').onclick();
    assert.equal(posts[2].body.expected_revision,6);
    const rejectedCommand=commands[0];
    commands=[];
    const manualControl=()=>find(root,node=>node.tag==='button'&&node.textContent==='核验人工时刻表（尚不提交有效图）');
    assert.equal(manualControl(),undefined,'a 202 receipt immediately removes competing validation actions');
    assert.ok(find(root,node=>node.tag==='button'&&node.textContent==='显式终止任务'));
    window.KARailTasks.watch('fixture-chat');await settle();await settle();
    assert.equal(manualControl(),undefined,'a stale poll cannot re-enable validation before the accepted command appears');
    commands=[rejectedCommand];
    window.KARailTasks.watch('fixture-chat');await settle();await settle();
    assert.ok(find(root,node=>node.tag==='pre'&&node.textContent.includes('"is_valid": false')),'backend rejection details must remain visible');
    assert.ok(manualControl(),'a terminal command returns the manual controls');
    window.KARailTasks.stopWatching();
    task.state='running';task.revision=8;
    window.KARailTasks.watch('fixture-chat');await settle();await settle();
    find(root,node=>node.tag==='textarea').value='时长改为8分钟';
    await find(root,node=>node.tag==='button'&&node.textContent==='纠正并请求旧执行停止').onclick();
    assert.equal(posts[3].body.user_input,'时长改为8分钟');
    assert.equal(posts[3].body.expected_revision,8);
    await find(root,node=>node.tag==='button'&&node.textContent==='查看本次使用的记忆与证据').onclick();
    assert.equal(renderedMemory.length,0,'locally invalidated task revision must reject the old memory response');
    window.KARailTasks.watch('fixture-chat');await settle();await settle();
    await find(root,node=>node.tag==='button'&&node.textContent==='查看本次使用的记忆与证据').onclick();
    assert.equal(renderedMemory[0].record.context.contract_version,'karail_memory_context_v1');
    assert.equal(renderedMemory[0].preview,false);
    find(root,node=>node.tag==='input').value='用户检索原文';
    await find(root,node=>node.tag==='button'&&node.textContent==='检索参考（不重算任务）').onclick();
    assert.equal(posts[4].body.query,'用户检索原文');
    assert.equal(renderedMemory[1].preview,true,'read-only preview must be displayed separately from used context');
    await find(root,node=>node.tag==='button'&&node.textContent==='查看工具执行与失败记录').onclick();
    assert.ok(find(root,node=>node.tag==='pre'&&node.textContent.includes('original-model-id')),'display backend tool audit without recomputing its counts');
    window.KARailTasks.stopWatching();
    task.state='recovery_pending';task.revision=9;
    commands=[{id:'cmd-interrupted',kind:'resume',state:'interrupted',revision:7}];
    window.KARailTasks.watch('fixture-chat');await settle();await settle();
    await find(root,node=>node.tag==='button'&&node.textContent==='核对后继续后台命令 cmd-interrupted').onclick();
    assert.equal(posts.at(-1).body.expected_command_revision,7);
    assert.equal(posts.at(-1).body.expected_task_revision,9);
    commands[0].state='running';commands[0].revision=8;
    window.KARailTasks.watch('fixture-chat');await settle();await settle();
    assert.equal(find(root,node=>node.tag==='button'&&node.textContent==='核对恢复摘要'),undefined);
    assert.ok(find(root,node=>node.tag==='button'&&node.textContent==='显式终止任务'));
    window.KARailTasks.stopWatching();
    task.state='queued';task.queue_review_required=true;commands=[];
    window.KARailTasks.watch('fixture-chat');await settle();await settle();
    await find(root,node=>node.tag==='button'&&node.textContent==='核对排队恢复摘要').onclick();
    assert.ok(find(root,node=>node.tag==='pre'&&node.textContent.includes('cold queue input')));
    await find(root,node=>node.tag==='button'&&node.textContent==='按此摘要继续排队').onclick();
    assert.equal(posts.at(-1).body.expected_revision,task.revision);
    assert.equal(posts.at(-1).body.review_token,'current-service-token');
    window.KARailTasks.stopWatching();
    task.state='awaiting_confirmation';task.revision=11;task.queue_review_required=false;commands=[];
    window.KARailTasks.watch('fixture-chat');await settle();await settle();
    let releaseUsage;
    usageGate=new Promise(resolve=>{releaseUsage=resolve;});
    const pendingUsage=find(root,node=>node.tag==='button'&&node.textContent==='查看模型调用与用量记录').onclick();
    await settle();
    task.revision=12;
    window.KARailTasks.watch('fixture-chat');await settle();await settle();
    releaseUsage({recorded_calls:99});await pendingUsage;
    assert.equal(find(root,node=>node.tag==='pre'&&node.textContent.includes('"recorded_calls": 99')),undefined,
        'late records from an older subscription must not replace the current task view');
    assert.ok(find(root,node=>node.tag==='pre'&&node.textContent==='program facts'));
    window.KARailTasks.stopWatching();
    task.state='completed';task.revision=13;task.summary.committed_version='historical-version';
    window.KARailTasks.watch('fixture-chat');await settle();await settle();
    assert.ok(find(root,node=>node.tag==='pre'&&node.textContent.includes('已提交历史方案')&&
        node.textContent.includes('program facts')&&node.textContent.includes('historical-version')),
        'reopening a completed task must preserve its submitted historical explanation');
    assert.equal(find(root,node=>node.tag==='button'&&node.textContent==='确认提交此版本'),undefined,
        'historical viewing must not offer a new confirmation');
    assert.ok(find(root,node=>node.tag==='pre'&&node.textContent.includes('检查点回执待同步')));
    await find(root,node=>node.tag==='button'&&node.textContent==='补记检查点回执').onclick();
    assert.deepEqual(posts.at(-1).body,{action:'sync_receipt',expected_revision:13});
    task.summary.checkpoint_commit_ack={recorded:true};
    window.KARailTasks.watch('fixture-chat');await settle();await settle();
    assert.equal(find(root,node=>node.tag==='button'&&node.textContent==='补记检查点回执'),undefined);
    await find(root,node=>node.tag==='button'&&node.textContent==='查看自动流程诊断').onclick();
    assert.ok(find(root,node=>node.textContent==='历史自动流程诊断（后端记录）'));
    assert.ok(find(root,node=>node.textContent==='后端诊断：terminal_fcfs失败 <文本保持原样>'));
    assert.ok(find(root,node=>node.tag==='pre'&&node.textContent.includes('已提交历史方案')),
        'handoff inspection must preserve the submitted candidate');
    window.KARailTasks.stopWatching();
    task.state='needs_manual';task.revision=14;
    window.KARailTasks.watch('fixture-chat');await settle();await settle();
    assert.ok(find(root,node=>node.textContent==='人工交接诊断（后端记录）'),'manual boundary automatically displays backend evidence');
    assert.ok(find(root,node=>node.textContent==='等待人工接管（后端投影）'),'render the operator notice supplied by the server');
    let releaseHandoff;
    handoffGate=new Promise(resolve=>{releaseHandoff=resolve;});
    const pendingHandoff=find(root,node=>node.tag==='button'&&node.textContent==='查看自动流程诊断').onclick();
    task.state='running';task.revision=15;
    window.KARailTasks.watch('fixture-chat');await settle();await settle();
    releaseHandoff({task_revision:14,display_text:'superseded diagnosis'});await pendingHandoff;
    assert.equal(find(root,node=>node.textContent==='superseded diagnosis'),undefined,
        'late diagnosis must not overwrite a newer input version');
    usageGate=null;
    const rollingRoot=new Element('div');rollingRoot.id='rhManagedTask';root.appendChild(rollingRoot);
    const observed=[];
    const rolling=window.KARailTasks.createViewer({containerId:'rhManagedTask',idPrefix:'managed-rolling-',
        publishStages:false,onTask:row=>observed.push(row.id)});
    rolling.watchTask(task.id);await settle();await settle();
    assert.ok(find(rollingRoot,node=>node.id==='managed-rolling-fixture-task'));
    assert.ok(observed.includes(task.id));
    rolling.clear();
    assert.equal(rollingRoot.children.length,0);
    const chatPanel=find(root,node=>node.id==='managed-fixture-task');
    await find(chatPanel,node=>node.tag==='button'&&node.textContent==='查看模型调用与用量记录').onclick();
    assert.ok(find(chatPanel,node=>node.tag==='pre'&&node.textContent.includes('"recorded_calls": 1')),
        'clearing the rolling viewer must not cancel the independent chat subscription');
    task.input_revision_supported=false;task.revision=16;
    window.KARailTasks.watch('fixture-chat');await settle();await settle();
    assert.equal(find(chatPanel,node=>node.tag==='button'&&node.textContent==='纠正并请求旧执行停止'),undefined,
        'backend-declared unsupported revisions must not be offered by the shared viewer');
    task.state='awaiting_confirmation';task.revision=17;denyConfirmation=true;
    window.KARailTasks.watch('fixture-chat');await settle();await settle();
    assert.equal(find(chatPanel,node=>node.tag==='button'&&node.textContent==='确认提交此版本'),undefined,
        'the browser must follow server action availability even when the task state normally permits confirmation');
    window.KARailTasks.stopWatching();
    const seen=[],errors=[],previousFetch=context.fetch;
    context.fetch=async(url,options)=>{
        if(url.includes('?view=workbench'))return {ok:true,json:async()=>({success:true,tasks:[{id:'stale'},task]})};
        if(url.includes('/stale/workbench'))return {ok:false,json:async()=>({success:false,message:'revision changed'})};
        return previousFetch(url,options);
    };
    const viewer=window.KARailTasks.createViewer({idPrefix:'independent-',onTask:t=>seen.push(t.id),onError:e=>errors.push(e.message)});
    viewer.watch('fixture-chat');await settle();await settle();
    viewer.stopWatching();
    assert.deepEqual(errors,['revision changed']);
    assert.deepEqual(seen,[task.id],'a conflict on one task must not block updates for later tasks');
    console.log('Task/candidate, async command review, explicit retry and manual rejection rendering passed.');
}
main().catch(error=>{console.error(error);process.exitCode=1;});
