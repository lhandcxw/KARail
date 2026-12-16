/* Render backend request counts; task observations are queried separately. */
(function (root) {
    'use strict';
    function render(parent, record, document, kind='chat') {
        parent.replaceChildren();
        const title=document.createElement('p');
        title.textContent=kind==='operations'?'独立调试操作记录；登记与观测不表示可恢复后台调度任务。':
            '本会话入口与 Light 调用记录；后台调度任务用量另见任务面板。';
        const body=document.createElement('pre');body.style.whiteSpace='pre-wrap';
        body.textContent=JSON.stringify(record,null,2);parent.appendChild(title);parent.appendChild(body);
        const links=kind==='operations'?(record.operations||[]).map(row=>({url:row.detail_url,label:row.endpoint+' · '+row.state+' · '+row.id})):
            record.events_url?[{url:record.events_url,label:'查看本会话原始观测事件'}]:[];
        for(const item of links){
            const link=document.createElement('a');link.href=item.url;link.target='_blank';link.rel='noopener';
            link.textContent=item.label;parent.appendChild(link);
        }
    }
    const api={render};
    if(typeof module!=='undefined'&&module.exports)module.exports=api;
    else root.KARailConversationObservations=api;
})(typeof window!=='undefined'?window:globalThis);
