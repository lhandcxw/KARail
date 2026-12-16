// Rolling adapter lifecycle uses a viewer fixture; shared command rendering is
// exercised in dispatch_tasks_test.cjs and actual browser/HTTP acceptance.
const fs=require('node:fs');
const vm=require('node:vm');
const assert=require('node:assert/strict');
const nodes=new Map();
function node(id){if(!nodes.has(id))nodes.set(id,{hidden:false,textContent:''});return nodes.get(id);}
let options,created=0,cleared=0,refreshes=0;
const watched=[];
const context=vm.createContext({document:{getElementById:node},console,
    window:{KARailTasks:{createViewer:value=>{options=value;created++;return {
        watchTask:id=>watched.push(id),clear:()=>{cleared++;}};}}},
    });
vm.runInContext(fs.readFileSync('web/static/rolling_workspace_controls.js','utf8'),context);
for(const value of ['00:00','19:30','23:59:59'])assert.equal(context.rhValidEventTime(value),true);
for(const value of ['24:00','27:30','19:60','12:00:60',''])assert.equal(context.rhValidEventTime(value),false);
for(const handler of ['rhAddEvent','rhRefreshState','rhReset','rhSaveDiagram','rhQuery']){
    assert.equal(typeof context[handler],'function');
}
context.rhRefreshState=()=>{refreshes++;};
const task={id:'owned-rolling',revision:2,state:'recovery_pending'};
context.rhRenderPending({task_panel:{...task,panel_context:'active'},pending_task:task});
assert.equal(created,1);assert.deepEqual(watched,[task.id]);
assert.equal(options.containerId,'rhManagedTask');assert.equal(options.idPrefix,'managed-rolling-');
assert.equal(options.publishStages,false,'rolling events must not overwrite the chat stage panel');
const clears=cleared;
context.rhRenderPending({task_panel:task});
assert.equal(watched.length,1,'workspace refresh must preserve live task fields and subscription');
assert.equal(cleared,clears);
options.onTask({...task,revision:3,state:'awaiting_confirmation'});
assert.equal(refreshes,1,'task transition refreshes effective workspace facts');
options.onTask({...task,revision:3,state:'awaiting_confirmation'});
assert.equal(refreshes,1,'unchanged polling must not cause a workspace/viewer refresh loop');
context.rhRenderPending({task_panel:{...task,revision:4,state:'completed',panel_context:'recent'},pending_task:null});
assert.equal(node('rhCandidatePanel').hidden,false,'recent submitted task remains readable');
assert.equal(watched.length,1,'completed history uses the same viewer instance');
const next={id:'next-task',revision:1,state:'queued'};
context.rhRenderPending({task_panel:next});
assert.deepEqual(watched,[task.id,next.id]);assert.equal(cleared,clears+1);
options.onTask({...task,revision:99,state:'completed'});
assert.equal(refreshes,1,'late previous task notification cannot refresh the current workspace view');
options.onError(new Error('actual query failure'));
assert.ok(node('rhTaskState').textContent.includes('actual query failure'));
context.rhRenderPending({task_panel:null,pending_task:null});
assert.equal(node('rhCandidatePanel').hidden,true);assert.equal(cleared,clears+2);
context.window.KARailTasks=null;
context.rhRenderPending({task_panel:task});
assert.ok(node('rhTaskState').textContent.includes('任务组件未加载'));
console.log('Shared rolling task mount, history, transition refresh and subscription isolation passed.');
