const assert=require('node:assert/strict');
const {render}=require('../../web/static/conversation_observations.js');
class Element {
    constructor(tag){this.tag=tag;this.children=[];this.style={};this.textContent='';}
    appendChild(node){this.children.push(node);}
    replaceChildren(){this.children=[];}
}
const parent=new Element('div'),document={createElement:tag=>new Element(tag)};
const value={coverage:'recorded_chat_requests_only_tasks_counted_separately',models:{recorded_calls:2},
    tools:{calls:[{call_id:'<script>example</script>',cache_hit:true}]}};
const before=JSON.stringify(value);
render(parent,value,document);
assert.equal(parent.children[1].textContent,JSON.stringify(value,null,2));
assert.match(parent.children[0].textContent,/后台调度任务用量另见任务面板/);
assert.equal(JSON.stringify(value),before);
render(parent,{models:{recorded_calls:0}},document);
assert.equal(parent.children.length,2);
render(parent,{operations:[{id:'op-fixture',state:'completed',endpoint:'workflow_start',detail_url:'/api/operations/op-fixture'}]},document,'operations');
assert.equal(parent.children[2].href,'/api/operations/op-fixture');
assert.match(parent.children[0].textContent,/不表示可恢复后台调度任务/);
console.log('Conversation observation text rendering and backend count preservation passed.');
