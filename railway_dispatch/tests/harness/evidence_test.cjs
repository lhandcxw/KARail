const assert = require('node:assert/strict');
const {groups, render, recordStage, reset} = require('../../web/static/execution_evidence.js');
class Element {
    constructor(tag) { this.tag = tag; this.children = []; this.textContent = ''; this.hidden = false; }
    appendChild(node) { this.children.push(node); return node; }
    get firstChild() { return this.children[0]; }
    removeChild(node) { this.children.splice(this.children.indexOf(node), 1); }
    replaceChildren() { this.children = []; }
}
const section = new Element('section'), content = new Element('div'), stages = new Element('ol');
const document = {
    createElement: tag => new Element(tag),
    getElementById: id => id === 'executionEvidenceSection' ? section : id === 'stageEventList' ? stages : content
};
const allText = node => node.textContent + node.children.map(allText).join('\n');
assert.deepEqual(groups(null), []);
assert.deepEqual(groups({knowledge_contexts: []}), []);
assert.equal(render({}, document), false);
assert.equal(section.hidden, true);
const payload = {
    knowledge_contexts: {L1: {status: 'unavailable'}, L2: {status: 'retrieved', sources: [null, {
        citation_id: 'L2-KB-x', title: '<img src=x onerror=alert(1)>',
        excerpt: '<script>bad()</script>', content_sha256: 'fixture-hash', source_path: 'fixture.md'
    }]}},
    fact_evidence: {train: 'fixture'}, planner_tool_evidence: {actor: 'program_prequery'}
};
assert.equal(render(payload, document), true);
assert.equal(section.hidden, false);
assert.match(allText(content), /L2-KB-x/);
assert.match(allText(content), /检索不可用/);
assert.match(allText(content), /program_prequery/);
assert.match(allText(content), /<script>bad\(\)<\/script>/);
// The minimal DOM has no HTML parser or innerHTML setter: rendering only creates text.
assert.equal(content.children[1].children[1].children.length, 0);
render({tool_results: [{success: false, error: 'fixture failure'}]}, document);
assert.doesNotMatch(allText(content), /L2-KB-x/);
assert.match(allText(content), /fixture failure/);
render({planner_tool_evidence:{observations:[{tool:'query_timetable',call_id:'original-call',
    presentation:'有省略的结构化预览',model_observation:{result:{truncated:true,content_sha256:'source-hash'}},
    result:{stops:['<script>source-only</script>']}}]}},document);
assert.match(allText(content),/original-call/);
assert.match(allText(content),/实际送入规划的工具预览/);
assert.match(allText(content),/完整工具返回/);
assert.match(allText(content),/有省略的结构化预览/);
assert.match(allText(content),/source-hash/);
assert.match(allText(content),/<script>source-only<\/script>/);
render({}, document);
assert.equal(section.hidden, true);
assert.equal(content.children.length, 0);
recordStage({stage: 'L2', status: 'running', attempt: 2, message: '<b>fixture</b>'}, document);
recordStage({stage: 'L2', status: 'completed', attempt: 2}, document);
assert.equal(stages.children.length, 2);
assert.match(allText(stages), /第 2 轮/);
assert.match(allText(stages), /<b>fixture<\/b>/);
recordStage({stage:'L3',status:'canceled_or_timed_out',execution_context:{label:'人工方案核验'},error:'<b>controlled stop</b>'},document);
assert.match(allText(stages),/人工方案核验/);
assert.match(allText(stages),/取消或超时/);
assert.match(allText(stages),/<b>controlled stop<\/b>/);
for (let attempt = 1; attempt <= 205; attempt++) recordStage({stage: 'L3', status: 'running', attempt}, document);
assert.equal(stages.children.length, 200);
assert.match(allText(stages.children[199]), /第 205 轮/);
reset(document);
assert.equal(stages.children.length, 0);
console.log('Evidence grouping, failure records, text rendering and reset checks passed.');
