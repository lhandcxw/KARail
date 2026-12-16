let rhBusy = false;
let rhRefreshGeneration = 0;
let rhQueryGeneration = 0;
let rhMutationGeneration = 0;
let rhWorkspaceVersion = null;

function rhValidEventTime(value) {
    return /^(?:[01][0-9]|2[0-3]):[0-5][0-9](?::[0-5][0-9])?$/.test(value);
}

// Rolling pages mount the same owned task workbench as chat. No second action loop.
let rhTaskViewer = null;
let rhWatchedTask = null;
let rhObservedTaskVersion = null;

function rhTaskVersion(task) {
    return JSON.stringify([task.id,task.revision,task.state]);
}

function rhRenderPending(data) {
    const panel=document.getElementById('rhCandidatePanel');
    const status=document.getElementById('rhTaskState');
    const task=data.task_panel||data.pending_task;
    panel.hidden=!task;
    if(!task){
        rhTaskViewer?.clear();rhWatchedTask=null;rhObservedTaskVersion=null;
        return;
    }
    status.textContent=(data.task_panel?.panel_context==='recent'?'最近任务':'当前任务')+' · '+task.id+' · '+task.state;
    if(!window.KARailTasks?.createViewer){
        status.textContent+='；任务组件未加载，请刷新页面重试。';
        return;
    }
    if(!rhTaskViewer)rhTaskViewer=window.KARailTasks.createViewer({
        containerId:'rhManagedTask',idPrefix:'managed-rolling-',publishStages:false,
        onTask:current=>{
            if(current.id!==rhWatchedTask)return;
            status.textContent='任务操作与证据 · '+current.id+' · '+current.state;
            const version=rhTaskVersion(current);
            if(version!==rhObservedTaskVersion){
                rhObservedTaskVersion=version;
                // Only a task transition refreshes the separate workspace facts.
                if(!rhBusy)rhRefreshState();
            }
        },
        onError:error=>{status.textContent='任务记录读取失败：'+error.message+'；可点击刷新重试。';}
    });
    if(rhWatchedTask===task.id)return;
    rhTaskViewer.clear();rhWatchedTask=task.id;rhObservedTaskVersion=rhTaskVersion(task);
    rhTaskViewer.watchTask(task.id);
}

// ==================== 滚动时域调度 (Rolling Horizon) ====================

function rhInvalidateQuery() {
    rhQueryGeneration++;
    const result = document.getElementById('rhQueryResult');
    result.textContent = '';
    result.style.display = 'none';
}
function setRhBusy(value) {
    rhBusy = value;
    if (value) {
        rhMutationGeneration++;
        rhRefreshGeneration++;
        rhInvalidateQuery();
        document.getElementById('rhStateContext').textContent = '请求处理中；仍显示上次已提交方案，完成后刷新';
    }
    document.getElementById('rhStateDisplay').setAttribute('aria-busy', String(value));
    ['rhAddBtn', 'rhResetBtn', 'rhSaveBtn', 'rhConfirmResetBtn', 'rhRefreshBtn'].forEach(function(id) {
        const button = document.getElementById(id);
        if (button) button.disabled = value;
    });
    const button = document.getElementById('rhAddBtn');
    if (button) button.textContent = value ? '正在处理，请稍候…' : '➕ 添加事件';
}

function rhAddEvent() {
    if (rhBusy) return;
    var trainId = document.getElementById('rhTrainId').value.trim().toUpperCase();
    var station = document.getElementById('rhStation').value.trim().toUpperCase();
    var delayText = document.getElementById('rhDelayMin').value.trim();
    var delayMin = Number(delayText);
    var time = document.getElementById('rhTime').value.trim();
    var eventType = document.getElementById('rhEventType').value;
    var solver = document.getElementById('rhSolver').value;

    if (!trainId || !station) {
        showToast('请填写列车ID和车站代码', 'warning'); return;
    }
    if (!delayText || !Number.isInteger(delayMin) || delayMin <= 0) {
        showToast('延误时间须为正整数分钟', 'warning'); return;
    }
    if (!rhValidEventTime(time)) {
        showToast('事件须在当前服务日内，请输入 00:00 至 23:59:59', 'warning'); return;
    }

    setRhBusy(true);
    showToast('正在处理事件...', 'info');

    fetch('/api/rolling_horizon/dispatch', {
        method: 'POST',
        headers: {'Content-Type': 'application/json'},
        body: JSON.stringify({
            train_id: trainId, station_code: station,
            delay_minutes: delayMin, time: time,
            event_type: eventType, solver: solver, request_key: window.KARailTasks.newCommandKey()
        })
    })
    .then(function(r) { return r.json(); })
    .then(function(data) {
        if (data.success) {
            showToast(data.message || '任务已登记，方案须确认后提交', 'success');
        } else {
            showToast('处置失败: ' + (data.message || '未知错误'), 'error');
        }
    })
    .catch(function(err) {
        showToast('请求失败: ' + err.message, 'error');
    }).finally(function() { setRhBusy(false); rhRefreshState(); });
}

function rhRefreshState() {
    const generation = ++rhRefreshGeneration;
    const mutation = rhMutationGeneration;
    return fetch('/api/rolling_horizon/state', {cache: 'no-store', signal: createTimeoutSignal(8000)})
        .then(function(r) {
            if (!r.ok) throw new Error('HTTP ' + r.status);
            return r.json();
        })
        .then(function(data) {
            if (generation !== rhRefreshGeneration || mutation !== rhMutationGeneration) return null;
            if (!data.success) throw new Error(data.message || '未返回有效状态');
            rhWorkspaceVersion = data.workspace_version;
            rhRenderPending(data);
            document.getElementById('rhStage').textContent = '阶段 ' + data.stage;
            document.getElementById('rhTotalDelay').textContent = data.total_delay_min + ' min';
            document.getElementById('rhMaxDelay').textContent = data.max_delay_min + ' min';
            document.getElementById('rhSolverUsed').textContent = data.solver_used || '—';
            document.getElementById('rhOrderCount').textContent = data.dispatch_order_count;
            document.getElementById('rhDelayTrains').textContent = data.accumulated_delay_trains;
            const frozen = data.frozen_before_sec || 0;
            const clock = String(Math.floor(frozen / 3600)).padStart(2, '0') + ':' +
                String(Math.floor(frozen % 3600 / 60)).padStart(2, '0') + ':' + String(frozen % 60).padStart(2, '0');
            document.getElementById('rhStateContext').textContent = data.service_date + ' · ' + (data.stage ? '已确认调整图' : '配置基准图（未认证）') + ' · 冻结视界 ' + clock + ' · 延误按基准出发时刻统计 · 版本 ' + data.workspace_version.slice(0, 14);

            // 渲染事件时间线
            var tl = document.getElementById('rhTimeline');
            if (data.dispatch_orders && data.dispatch_orders.length > 0) {
                var html = '';
                data.dispatch_orders.forEach(function(o, i) {
                    var h = Math.floor(o.issued_at / 3600);
                    var m = Math.floor((o.issued_at % 3600) / 60);
                    var timeStr = (h < 10 ? '0' : '') + h + ':' + (m < 10 ? '0' : '') + m;
                    html += '<div class="rh-timeline-item">';
                    html += '<div><strong>#' + (i+1) + ' ' + timeStr + '</strong> ' + escapeHtml(o.trains.join(',')) + ' @' + escapeHtml(o.stations.join(',')) + '</div>';
                    html += '<span class="event-badge">' + escapeHtml(o.type) + ' ' + escapeHtml(String(o.delay_min)) + 'min</span>';
                    html += '</div>';
                });
                tl.innerHTML = html;
            } else {
                tl.innerHTML = '<p style="color:var(--text-muted);font-size:12px;text-align:center;">暂无事件</p>';
            }

            // 渲染累积延误详情
            var dd = document.getElementById('rhDelayDetail');
            var delays = data.accumulated_delays || {};
            var trainIds = Object.keys(delays).filter(function(tid) {
                return Object.values(delays[tid] || {}).some(function(seconds) { return seconds > 0; });
            });
            if (trainIds.length > 0) {
                var dhtml = '<table style="width:100%;font-size:11px;border-collapse:collapse;">';
                dhtml += '<tr style="color:var(--text-muted);"><th style="text-align:left;padding:4px;">列车</th><th style="text-align:left;padding:4px;">车站</th><th style="text-align:right;padding:4px;">延误</th></tr>';
                var count = 0;
                trainIds.slice(0, 20).forEach(function(tid) {
                    var stns = delays[tid] || {};
                    Object.keys(stns).filter(function(sc) { return stns[sc] > 0; }).slice(0, 3).forEach(function(sc) {
                        dhtml += '<tr style="border-top:1px solid var(--border-color);">';
                        dhtml += '<td style="padding:4px;color:var(--accent);">' + escapeHtml(tid) + '</td>';
                        dhtml += '<td style="padding:4px;color:var(--text-secondary);">' + escapeHtml(sc) + '</td>';
                        dhtml += '<td style="padding:4px;text-align:right;color:var(--warning);">' + Math.round(stns[sc]/60) + 'min</td>';
                        dhtml += '</tr>';
                        count++;
                    });
                });
                if (count === 0) dhtml += '<tr><td colspan="3" style="text-align:center;padding:8px;color:var(--text-muted);">延误已恢复</td></tr>';
                dhtml += '</table>';
                dd.innerHTML = dhtml + '<p style="font-size:11px;">最多展示20列车、每列3个正延误节点；完整信息可按车次查询。</p>';
            } else {
                dd.innerHTML = '<p style="color:var(--text-muted);font-size:12px;text-align:center;">暂无延误数据</p>';
            }
        }).catch(function(error) {
            if (generation !== rhRefreshGeneration || mutation !== rhMutationGeneration) return null;
            rhWorkspaceVersion = null;
            rhRenderPending({pending_task:null});
            document.getElementById('rhStateContext').textContent = '状态读取失败；本页数据暂不可用，点击刷新重试';
            document.getElementById('rhTimeline').textContent = '事件记录暂不可用';
            document.getElementById('rhDelayDetail').textContent = '延误记录暂不可用';
            rhInvalidateQuery();
            document.getElementById('rhStage').textContent = '状态暂不可用；切换至本页可重试';
            ['rhTotalDelay', 'rhMaxDelay', 'rhSolverUsed', 'rhOrderCount', 'rhDelayTrains'].forEach(function(id) {
                document.getElementById(id).textContent = '—';
            });
            console.warn('滚动状态读取失败:', error.message);
            return null;
        });
}

function rhReset(confirmed = false) {
    if (rhBusy) return;
    const confirmation = document.getElementById('rhResetConfirmation');
    if (!confirmed) {
        confirmation.hidden = false;
        document.getElementById('rhConfirmResetBtn').focus();
        return;
    }
    confirmation.hidden = true;
    setRhBusy(true);
    fetch('/api/rolling_horizon/reset', { method: 'POST', headers: {'Content-Type':'application/json'},
        body:JSON.stringify({expected_version:rhWorkspaceVersion,command_key:window.KARailTasks.newCommandKey()}) })
        .then(function(r) { return r.json(); })
        .then(function(data) {
            if (data.success) {
                showToast('已恢复到原始基本运行图', 'success');
                const queryResult = document.getElementById('rhQueryResult');
                queryResult.textContent = '';
                queryResult.style.display = 'none';
                } else {
                showToast('重置失败: ' + data.message, 'error');
            }
        }).catch(function(error) {
            showToast('重置失败：' + error.message, 'error');
        }).finally(function() { setRhBusy(false); rhRefreshState(); });
}

function rhSaveDiagram() {
    if (rhBusy) return;
    setRhBusy(true);
    fetch('/api/rolling_horizon/save', { method: 'POST' })
        .then(function(r) { return r.json(); })
        .then(function(data) {
            if (data.success) {
                showToast('运行图已存档', 'success');
            } else {
                showToast('存档失败: ' + data.message, 'warning');
            }
        }).catch(function(error) {
            showToast('存档失败：' + error.message, 'error');
        }).finally(function() { setRhBusy(false); rhRefreshState(); });
}

async function rhQuery() {
    if (rhBusy) { showToast('事件正在处理，请完成后查询', 'info'); return; }
    const q = document.getElementById('rhQueryInput').value.trim().toUpperCase();
    if (!q) { showToast('请输入列车ID或车站代码', 'warning'); return; }
    const generation = ++rhQueryGeneration;
    const mutation = rhMutationGeneration;
    const pre = document.getElementById('rhQueryResult');
    pre.style.display = 'block';
    pre.textContent = '正在查询当前方案…';
    const isTrain = /^[GCDK]\d+$/i.test(q);
    const url = (isTrain ? '/api/rolling_horizon/query_train/' : '/api/rolling_horizon/query_station/') + encodeURIComponent(q);
    try {
        const response = await fetch(url, {cache: 'no-store', signal: createTimeoutSignal(10000)});
        if (!response.ok) throw new Error('HTTP ' + response.status);
        const data = await response.json();
        if (generation !== rhQueryGeneration || mutation !== rhMutationGeneration) return;
        if (!data.success) { pre.textContent = data.message || '未找到对应列车或车站'; return; }
        const rows = isTrain ? (data.stops || []) : (data.trains || []);
        const title = isTrain ? q + ' · ' + rows.length + '个节点' : q + ' · ' + rows.length + '列经停列车';
        let html = '<p>' + escapeHtml(title) + ' · 当前方案预计时刻</p><table style="width:100%;border-collapse:collapse;"><thead><tr>';
        ['列车/车站', '原始到达', '原始出发', '当前到达', '当前出发', '到达延误(分)', '出发延误(分)'].forEach(function(label) {
            html += '<th style="text-align:left;padding:6px;">' + label + '</th>';
        });
        html += '</tr></thead><tbody>';
        rows.forEach(function(row) {
            const values = [isTrain ? (row.station_name || row.station_code) : row.train_id,
                row.original_arrival, row.original_departure, row.current_arrival || row.arrival,
                row.current_departure || row.departure, row.arrival_delay_minutes, row.departure_delay_minutes];
            html += '<tr style="border-top:1px solid var(--border-color);">';
            values.forEach(function(value) {
                html += '<td style="padding:6px;white-space:nowrap;">' + escapeHtml(value == null || value === '' ? '待确认' : String(value)) + '</td>';
            });
            html += '</tr>';
        });
        pre.innerHTML = html + '</tbody></table>';
    } catch (error) {
        if (generation !== rhQueryGeneration || mutation !== rhMutationGeneration) return;
        pre.textContent = '查询失败；请重试。' + error.message;
        showToast('查询失败：' + error.message, 'error');
    }
}
