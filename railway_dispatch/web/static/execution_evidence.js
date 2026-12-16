/* Render returned execution evidence without generating sources or interpreting HTML. */
(function (root) {
    'use strict';
    const object = value => value !== null && typeof value === 'object' && !Array.isArray(value);
    function groups(data) {
        if (!object(data)) return [];
        const result = [];
        const add = (label, context) => {
            if (!object(context)) return;
            result.push({label, status: typeof context.status === 'string' ? context.status : '',
                sources: Array.isArray(context.sources) ? context.sources.filter(object) : []});
        };
        add('本次检索', data.knowledge_context);
        if (object(data.knowledge_contexts)) {
            Object.entries(data.knowledge_contexts).forEach(([layer, context]) => add(layer, context));
        }
        return result;
    }
    function renderToolObservations(records, container, document) {
        if (!Array.isArray(records) || !container) return false;
        const text = (parent, tag, value) => {
            const node = document.createElement(tag); node.textContent = value;
            parent.appendChild(node); return node;
        };
        records.filter(object).forEach(record => {
            const details = document.createElement('details');
            details.className = 'source-evidence';
            text(details, 'summary', `${record.tool || ''} · ${record.call_id || ''} · ${record.presentation || ''}`);
            text(details, 'p', '实际送入规划的工具预览');
            text(details, 'pre', JSON.stringify(record.model_observation, null, 2));
            const source = document.createElement('details');
            text(source, 'summary', '完整工具返回（按本次调用保留）');
            text(source, 'pre', JSON.stringify(record.result, null, 2));
            details.appendChild(source); container.appendChild(details);
        });
        return records.some(object);
    }
    function render(data, document) {
        const section = document.getElementById('executionEvidenceSection');
        const content = document.getElementById('executionEvidenceContent');
        if (!section || !content) return false;
        content.replaceChildren();
        const contexts = groups(data);
        const records = ['fact_evidence', 'planner_tool_evidence', 'tool_results']
            .filter(key => data && data[key] !== undefined && data[key] !== null);
        section.hidden = contexts.length === 0 && records.length === 0;
        if (section.hidden) return false;
        const text = (parent, tag, value) => {
            const node = document.createElement(tag);
            node.textContent = value;
            parent.appendChild(node);
            return node;
        };
        const statuses = {retrieved: '已返回检索记录', unavailable: '检索不可用', disabled: '检索未启用'};
        contexts.forEach(group => {
            const details = document.createElement('details');
            details.className = 'source-evidence';
            text(details, 'summary', `${group.label} · ${statuses[group.status] || '状态待核对'} · ${group.sources.length} 条`);
            group.sources.forEach(source => {
                text(details, 'p', `[${source.citation_id || '未提供引用标识'}] ${source.title || '未提供标题'}`);
                if (source.source_path) text(details, 'p', `来源：${source.source_path}`);
                if (object(source.locator)) text(details, 'p', `位置：${JSON.stringify(source.locator)}`);
                if (source.content_sha256) text(details, 'p', `内容指纹：${source.content_sha256}`);
                text(details, 'blockquote', source.excerpt || '未提供可展示摘录');
            });
            content.appendChild(details);
        });
        const labels = {fact_evidence: '事故事实依据', planner_tool_evidence: '规划工具执行记录', tool_results: '工具返回记录'};
        records.forEach(key => {
            const details = document.createElement('details');
            details.className = 'source-evidence';
            text(details, 'summary', labels[key]);
            const value = data[key];
            if (key === 'planner_tool_evidence' && object(value) && Array.isArray(value.observations)) {
                const {observations, ...metadata} = value;
                text(details, 'pre', JSON.stringify(metadata, null, 2));
                renderToolObservations(observations, details, document);
            } else text(details, 'pre', JSON.stringify(value, null, 2));
            content.appendChild(details);
        });
        return true;
    }
    function recordStage(event, document) {
        const list = document.getElementById('stageEventList');
        if (!list || typeof event.stage !== 'string' || typeof event.status !== 'string') return;
        const row = document.createElement('li');
        const statuses = {running: '执行中', completed: '已结束', failed: '执行失败', canceled: '已取消',canceled_or_timed_out:'取消或超时'};
        row.textContent = `${Number.isInteger(event.attempt) ? `第 ${event.attempt} 轮 · ` : ''}` +
            (event.execution_context?.label ? `${event.execution_context.label} · ` : '') +
            `${event.stage} · ${statuses[event.status] || event.status}` +
            (event.message ? ` · ${event.message}` : '') +
            (event.error ? ` · ${event.error}` : '');
        list.appendChild(row);
        // This is a bounded page view, not a replacement for durable business events.
        while (list.children.length > 200) list.removeChild(list.firstChild);
    }
    function reset(document) {
        render({}, document);
        document.getElementById('stageEventList')?.replaceChildren();
    }
    const api = {groups, render, renderToolObservations, recordStage, reset};
    if (typeof module !== 'undefined' && module.exports) module.exports = api;
    else root.KARailEvidence = api;
})(typeof window !== 'undefined' ? window : globalThis);
