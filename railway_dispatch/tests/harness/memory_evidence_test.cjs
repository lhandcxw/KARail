const assert = require('node:assert/strict');
const {render} = require('../../web/static/memory_evidence.js');
class Element {
    constructor(tag) { this.tag=tag; this.children=[]; this.textContent=''; }
    appendChild(node) { this.children.push(node); }
    replaceChildren() { this.children=[]; }
}
const document={createElement:tag=>new Element(tag)}, parent=new Element('div');
const text=node=>node.textContent+'\n'+node.children.map(text).join('\n');
render(parent,{status:'not_recorded',context:null},document);
assert.match(text(parent),/尚无本输入版本/);
const packet={short_term:{messages:[{content:'<script>unsafe()</script>'}]},working:{input_version:'3'},
    prompt_selection:{episode_ids:['episode-fixture']},long_term:{experiences:{status:'degraded',backend:'keyword_fallback',
        error:'explicit fixture outage',sources:[{citation_id:'MEM-fixture',committed_version:'version-fixture',advisory_only:true}]}}};
const raw=JSON.stringify(packet);
render(parent,{context:packet,input_version:'3',task_revision:5},document);
assert.match(text(parent),/本次 L2 已记录/);
assert.match(text(parent),/MEM-fixture/);
assert.match(text(parent),/keyword_fallback/);
assert.match(text(parent),/<script>unsafe\(\)<\/script>/);
assert.equal(JSON.stringify(packet),raw,'viewer must not modify backend evidence');
render(parent,packet,document,true);
assert.match(text(parent),/未写入本次规划/);
assert.doesNotMatch(text(parent),/本次 L2 已记录/);
console.log('Memory evidence record/preview/degradation rendering passed.');
