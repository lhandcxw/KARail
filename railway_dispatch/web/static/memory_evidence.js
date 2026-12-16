/* Present backend memory packets; retrieval and prompt selection stay on the server. */
(function (root) {
    'use strict';
    function render(parent, record, document, preview = false) {
        parent.replaceChildren();
        const add = (tag, value) => {
            const node = document.createElement(tag);
            node.textContent = value;
            parent.appendChild(node);
            return node;
        };
        add('h4', preview ? '即时检索预览（未写入本次规划）' : '本次 L2 已记录的记忆与证据');
        const packet = preview ? record : record?.context;
        if (!packet) {
            add('p', '后端尚无本输入版本的 L2 记忆记录；滚动与人工方案不经过 L2。');
            return;
        }
        add('p', '历史参考不替代当前事故事实、快照、程序验证与 PolicyEngine 准入。');
        add('p', '检索原文：' + (packet.query || ''));
        if (!preview) add('pre', JSON.stringify({run_id: record.run_id, input_version: record.input_version,
            task_revision: record.task_revision, prompt_selection: packet.prompt_selection}, null, 2));
        add('h5', '短期会话与当前任务工作记忆');
        add('pre', JSON.stringify({short_term: packet.short_term, working: packet.working}, null, 2));
        for (const [key, title] of [['experiences', '长期已确认经验'], ['knowledge', '长期领域知识']]) {
            const context = packet.long_term?.[key];
            if (!context) continue;
            add('h5', title);
            add('p', '状态：' + context.status + (context.backend ? ' · 检索路径：' + context.backend : ''));
            if (context.error) add('p', context.error);
            for (const source of context.sources || []) add('pre', JSON.stringify(source, null, 2));
        }
        add('h5', '归档同步与权限范围');
        add('pre', JSON.stringify({archive_sync: packet.archive_sync, authority: packet.authority}, null, 2));
    }
    const api = {render};
    if (typeof module !== 'undefined' && module.exports) module.exports = api;
    else root.KARailMemory = api;
})(typeof window !== 'undefined' ? window : globalThis);
