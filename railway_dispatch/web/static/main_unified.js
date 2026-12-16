// KARail 智能调度决策平台 - 统一前端脚本
// 会话、持久调度任务、运行依据展示与滚动工作区交互

// ── 反向代理路径支持: 自动为所有 /api/ 和 /static/ 请求添加代理前缀 ──
(function() {
    var _origFetch = window.fetch;
    var _prefix = (typeof window.APP_ROOT !== 'undefined' && window.APP_ROOT)
        ? window.APP_ROOT.replace(/\/$/, '') : '';
    if (_prefix) {
        window.fetch = function(url, options) {
            if (typeof url === 'string' && (url.indexOf('/api/') === 0 || url.indexOf('/static/') === 0)) {
                url = _prefix + url;
            }
            return _origFetch.call(window, url, options);
        };
    }
    // 同时暴露给其他需要的地方
    window.API_PREFIX = _prefix;
})();

// ==================== 全局状态 ====================
let isProcessing = false;
let chatSessionId = null;
let lastSubmittedPrompt = '';
let requestTimer = null;
let requestStartedAt = 0;
let streamTerminal = null;
let diagramRequestController = null;
let diagramRequestId = 0;
let activeTimetableWorkspace = null;
let activeChatPromise = null;
let activeRequestId = null;
let lastStopConfirmed = false;
let savedConversations = [];
let conversationReady = null;
let cancelBeforeStart = false;
let conversationBusy = false;
let conversationListGeneration = 0;
let correctionBusy = false;
let pendingStop = null;
let chatFollowLatest = true;
let chatReadingAnchor = null;
let chatPreviousOverflow = '';
// Preserve the initial guide for new or empty conversations; it has no application IDs.
const conversationWelcomeTemplate = document.querySelector('.welcome-workspace')?.cloneNode(true);

function showConversationWelcome() {
    if (conversationWelcomeTemplate) {
        const messages = document.getElementById('chatMessages');
        messages.appendChild(conversationWelcomeTemplate.cloneNode(true));
        messages.scrollTop = 0;
    }
}

const quickPrompts = {
    'query_train': '查询G1563列车的运行情况',
    'query_station': '查询石家庄站的时刻表',
    'limit_speed': 'G1563在石家庄站因大风临时限速，预计延误15分钟',
    'failure': 'G1563在石家庄站发生设备故障，预计延误15分钟',
    'block': '涿州东到高碑店东区间因施工封锁，预计影响多列列车',
    'delay': 'G1215在石家庄站发车延误5分钟，需要调整后续时刻'
};

// ==================== 标签页切换 ====================
function showTab(tabId, event) {
    if (event) event.preventDefault();
    if (tabId !== 'smart_dispatch') toggleChatReading(false);
    document.querySelectorAll('.nav-tab').forEach(t => t.classList.remove('active'));
    document.querySelectorAll('.tab-panel').forEach(c => c.classList.remove('active'));
    if (event && event.target) {
        const selected = event.target.closest('.nav-tab');
        if (selected) selected.classList.add('active');
    } else {
        const tab = document.querySelector(`.nav-tab[onclick*="'${tabId}'"]`);
        if (tab) tab.classList.add('active');
    }
    const panel = document.getElementById(tabId);
    if (panel) panel.classList.add('active');
    if (tabId === 'rolling_horizon_tab') rhRefreshState();
}

// ==================== 智能调度（流式Chat）====================
function fillQuickPrompt(type) {
    const prompt = quickPrompts[type];
    if (prompt) {
        document.getElementById('chatInput').value = prompt;
        document.getElementById('chatInput').dispatchEvent(new Event('input'));
        document.getElementById('chatInput').focus();
    }
}

function restoreLastPrompt() {
    const input = document.getElementById('chatInput');
    if (!lastSubmittedPrompt || input.value) return;
    input.value = lastSubmittedPrompt;
    input.dispatchEvent(new Event('input'));
    input.focus();
    document.getElementById('restoreBtn').hidden = true;
}

function requestStatus(message, state) {
    const status = document.getElementById('requestStatus');
    status.textContent = message;
    status.dataset.state = state;
    status.parentElement.hidden = state === 'idle';
}

// ==================== 语音识别（双引擎: Realtime STT + Web Speech 回退）====================
let speechRecognition = null;       // Web Speech API 实例（备选引擎）
let audioContext = null;            // AudioContext 实例（WAV 录音）
let scriptProcessor = null;        // ScriptProcessorNode
let micStream = null;              // 麦克风流
let isRecording = false;
let pcmSamples = [];               // Float32 PCM 采样缓冲
let originalInputText = '';
let webSpeechText = '';
let engineUsed = null;

// ──── WAV 编码工具 ────
function _encodeWAV(samples, sampleRate) {
    /** Float32Array -> WAV Blob (16-bit PCM, mono) */
    const buf = new ArrayBuffer(44 + samples.length * 2);
    const v = new DataView(buf);
    const writeStr = (off, s) => { for (let i = 0; i < s.length; i++) v.setUint8(off + i, s.charCodeAt(i)); };
    writeStr(0, 'RIFF');
    v.setUint32(4, 36 + samples.length * 2, true);
    writeStr(8, 'WAVE');
    writeStr(12, 'fmt ');
    v.setUint32(16, 16, true);          // PCM chunk size
    v.setUint16(20, 1, true);           // format = PCM
    v.setUint16(22, 1, true);           // mono
    v.setUint32(24, sampleRate, true);
    v.setUint32(28, sampleRate * 2, true);
    v.setUint16(32, 2, true);
    v.setUint16(34, 16, true);          // bits per sample
    writeStr(36, 'data');
    v.setUint32(40, samples.length * 2, true);
    for (let i = 0; i < samples.length; i++) {
        const s = Math.max(-1, Math.min(1, samples[i]));
        v.setInt16(44 + i * 2, s < 0 ? s * 0x8000 : s * 0x7FFF, true);
    }
    return new Blob([buf], { type: 'audio/wav' });
}

function _isSecureContext() {
    var loc = window.location;
    return loc.protocol === 'https:' ||
           loc.hostname === 'localhost' ||
           loc.hostname === '127.0.0.1' ||
           loc.hostname === '[::1]';
}

function _checkSpeechSupport() {
    var result = { recorder: false, webspeech: false };
    if (navigator.mediaDevices && navigator.mediaDevices.getUserMedia &&
        (window.AudioContext || window.webkitAudioContext)) {
        result.recorder = true;
    }
    if (window.SpeechRecognition || window.webkitSpeechRecognition) {
        result.webspeech = true;
    }
    return result;
}

function toggleSpeech() {
    if (!_isSecureContext()) {
        var httpsUrl = 'https://' + window.location.hostname + (window.location.port ? ':' + window.location.port : '') + window.location.pathname;
        showToast('语音输入需要安全上下文(HTTPS或localhost)。请将地址栏 http:// 改为 https:// 后重新打开: ' + httpsUrl, 'error');
        return;
    }
    if (isRecording) {
        stopSpeech();
    } else {
        startSpeech();
    }
}

async function startSpeech() {
    const micBtn = document.getElementById('micBtn');
    const chatInput = document.getElementById('chatInput');

    if (!_isSecureContext()) {
        showToast('语音输入需通过 localhost 或 HTTPS 访问。请使用 https:// 协议打开当前页面', 'error');
        return;
    }

    const support = _checkSpeechSupport();
    if (!support.recorder && !support.webspeech) {
        showToast('当前浏览器不支持语音功能，请使用 Chrome 或 Edge 浏览器', 'error');
        return;
    }

    originalInputText = chatInput.value;
    webSpeechText = '';
    pcmSamples = [];
    engineUsed = null;

    // 未配置云端识别时不录制或上传PCM，浏览器识别可用则直接使用该入口。
    if (window.SPEECH_SERVER_CONFIGURED === false) {
        if (support.webspeech) {
            _startWebSpeechOnly(chatInput, micBtn);
        } else {
            showToast('语音识别未配置且当前浏览器未提供识别引擎，请使用文字输入。', 'warning');
        }
        return;
    }

    // ──── 步骤1: 申请麦克风 ────
    micStream = null;
    let micError = null;
    try {
        micStream = await navigator.mediaDevices.getUserMedia({ audio: true });
    } catch (e) { micError = e; }

    if (micError) {
        const errName = micError.name || '';
        if (errName === 'NotAllowedError' || errName === 'PermissionDeniedError') {
            showToast('麦克风权限被拒绝，请在地址栏左侧点击锁图标 → 允许麦克风', 'error');
            return;
        } else if (errName === 'NotFoundError' || errName === 'DevicesNotFoundError') {
            showToast('未检测到麦克风设备，请检查设备连接', 'error');
        } else {
            showToast('无法访问麦克风 (' + errName + ')，请检查浏览器设置', 'error');
        }
        if (support.webspeech) _startWebSpeechOnly(chatInput, micBtn);
        return;
    }

    // ──── 步骤2: AudioContext + ScriptProcessor → WAV (Realtime STT) ────
    let recorderStarted = false;
    if (support.recorder) {
        try {
            const AudioCtx = window.AudioContext || window.webkitAudioContext;
            audioContext = new AudioCtx({ sampleRate: 16000 });  // Realtime API 支持 16kHz
            const source = audioContext.createMediaStreamSource(micStream);
            // ScriptProcessorNode: bufferSize=4096, 1in, 1out
            scriptProcessor = audioContext.createScriptProcessor(4096, 1, 1);
            scriptProcessor.onaudioprocess = function(event) {
                if (!isRecording) return;
                const input = event.inputBuffer.getChannelData(0);
                // 将新的 Float32 采样追加到缓冲
                const chunk = new Float32Array(input.length);
                chunk.set(input);
                pcmSamples.push(chunk);
            };
            source.connect(scriptProcessor);
            scriptProcessor.connect(audioContext.destination);  // 必须连接才能触发 onaudioprocess
            recorderStarted = true;
        } catch (e) {
            console.warn('[AudioContext] error:', e.message);
            micStream.getTracks().forEach(t => t.stop());
        }
    }

    // ──── 步骤3: Web Speech API（实时回显 + 回退）────
    if (support.webspeech) {
        _startWebSpeech(chatInput, recorderStarted);
    }

    if (recorderStarted || support.webspeech) {
        isRecording = true;
        micBtn.classList.add('recording');
        micBtn.querySelector('.mic-icon').innerHTML = '<svg class="ui-icon" width="20" height="20" fill="none" stroke="currentColor" stroke-width="1.7" aria-hidden="true"><use href="#icon-stop"></use></svg>';
        micBtn.title = '正在录音，点击停止';
        showToast('正在聆听...（再次点击停止）', 'info');
    } else {
        micStream.getTracks().forEach(t => t.stop());
        showToast('语音引擎启动失败，请重试', 'error');
    }
}

function _startWebSpeech(chatInput, recorderStarted) {
    /** 启动 Web Speech API（有麦克风权限的情况） */
    const SpeechRecognition = window.SpeechRecognition || window.webkitSpeechRecognition;
    if (!SpeechRecognition) return;

    speechRecognition = new SpeechRecognition();
    speechRecognition.lang = 'zh-CN';
    speechRecognition.interimResults = true;
    speechRecognition.continuous = true;
    speechRecognition.maxAlternatives = 1;

    speechRecognition.onresult = function(event) {
        let interim = '', added = '';
        for (let i = event.resultIndex; i < event.results.length; i++) {
            const r = event.results[i];
            if (r.isFinal) { added += r[0].transcript; }
            else { interim += r[0].transcript; }
        }
        webSpeechText += added;
        chatInput.value = originalInputText + webSpeechText + interim;
        chatInput.dispatchEvent(new Event('input'));
    };

    speechRecognition.onerror = function(event) {
        console.warn('[WebSpeech] error:', event.error);
        // Web Speech 失败不是致命问题 — Realtime STT 仍在工作，静默处理
    };

    speechRecognition.onend = function() {
        if (!recorderStarted && webSpeechText) {
            engineUsed = 'webspeech';
            chatInput.value = originalInputText + webSpeechText;
            chatInput.dispatchEvent(new Event('input'));
            showToast('语音识别完成 (浏览器引擎)', 'info');
            resetMicUI();
        }
    };

    try { speechRecognition.start(); } catch (e) { /* 静默 */ }
}

function _startWebSpeechOnly(chatInput, micBtn) {
    /** 无麦克风权限时的降级方案：仅尝试 Web Speech API */
    const SpeechRecognition = window.SpeechRecognition || window.webkitSpeechRecognition;
    if (!SpeechRecognition) {
        showToast('语音功能不可用，请使用 Chrome 浏览器并通过 localhost 访问', 'error');
        return;
    }

    speechRecognition = new SpeechRecognition();
    speechRecognition.lang = 'zh-CN';
    speechRecognition.interimResults = true;
    speechRecognition.continuous = true;
    speechRecognition.maxAlternatives = 1;
    speechRecognition.onresult = function(event) {
        let interim = '', added = '';
        for (let i = event.resultIndex; i < event.results.length; i++) {
            const r = event.results[i];
            if (r.isFinal) { added += r[0].transcript; }
            else { interim += r[0].transcript; }
        }
        webSpeechText += added;
        chatInput.value = originalInputText + webSpeechText + interim;
        chatInput.dispatchEvent(new Event('input'));
    };
    speechRecognition.onerror = function(event) {
        if (event.error === 'not-allowed' || event.error === 'service-not-allowed') {
            showToast('浏览器语音权限未开启，请在 Chrome 设置 → 隐私 → 网站设置 → 麦克风中允许', 'error');
        }
    };
    speechRecognition.onend = function() {
        if (webSpeechText) {
            engineUsed = 'webspeech';
            chatInput.value = originalInputText + webSpeechText;
            chatInput.dispatchEvent(new Event('input'));
            showToast('语音识别完成 (浏览器引擎)', 'info');
        } else {
            showToast('未检测到语音，请重试', 'warning');
        }
        resetMicUI();
    };

    try {
        speechRecognition.start();
        isRecording = true;
        micBtn.classList.add('recording');
        micBtn.querySelector('.mic-icon').innerHTML = '<svg class="ui-icon" width="20" height="20" fill="none" stroke="currentColor" stroke-width="1.7" aria-hidden="true"><use href="#icon-stop"></use></svg>';
        micBtn.title = '正在录音，点击停止 (浏览器引擎)';
        showToast('正在聆听...（再次点击停止）', 'info');
    } catch (e) {
        showToast('语音引擎启动失败，请使用 Chrome 浏览器', 'error');
    }
}

function stopSpeech() {
    isRecording = false;  // 先置标志位，使 onaudioprocess 停止采集

    // 停止 AudioContext 录音
    if (scriptProcessor) {
        try { scriptProcessor.disconnect(); } catch (e) {}
        scriptProcessor = null;
    }
    if (audioContext) {
        try { audioContext.close(); } catch (e) {}
        audioContext = null;
    }
    // 释放麦克风流
    if (micStream) {
        micStream.getTracks().forEach(t => t.stop());
        micStream = null;
    }
    // 停止 Web Speech
    if (speechRecognition) {
        try { speechRecognition.stop(); } catch (e) {}
    }

    // 处理录音结果
    _finalizeRecording();
}

async function _finalizeRecording() {
    /** 将 PCM 采样编码为 WAV，发送到 Realtime STT */
    const chatInput = document.getElementById('chatInput');

    if (pcmSamples.length === 0) {
        if (webSpeechText) {
            engineUsed = 'webspeech';
            chatInput.value = originalInputText + webSpeechText;
            chatInput.dispatchEvent(new Event('input'));
            showToast('语音识别完成 (浏览器引擎)', 'info');
        } else {
            showToast('未检测到语音，请重试', 'warning');
        }
        resetMicUI();
        return;
    }

    // 合并所有 PCM 采样块 → 单个 Float32Array
    let totalLen = 0;
    for (const chunk of pcmSamples) totalLen += chunk.length;
    const merged = new Float32Array(totalLen);
    let offset = 0;
    for (const chunk of pcmSamples) { merged.set(chunk, offset); offset += chunk.length; }

    const wavBlob = _encodeWAV(merged, 16000);

    const paraformerText = await sendAudioToParaformer(wavBlob);

    if (paraformerText !== null) {
        engineUsed = 'api';
        chatInput.value = originalInputText + paraformerText;
        chatInput.dispatchEvent(new Event('input'));
        showToast('语音识别完成 (API引擎)', 'success');
    } else if (webSpeechText) {
        engineUsed = 'webspeech';
        chatInput.value = originalInputText + webSpeechText;
        chatInput.dispatchEvent(new Event('input'));
        showToast('语音识别完成 (浏览器引擎)', 'info');
    } else {
        showToast('语音识别失败，请重试或手动输入', 'warning');
    }
    resetMicUI();
}

async function sendAudioToParaformer(audioBlob) {
    /** 将 WAV 音频发送到 Flask -> Realtime STT，返回识别文本或 null */
    try {
        const formData = new FormData();
        formData.append('file', audioBlob, 'recording.wav');

        const response = await fetch('/api/speech_to_text', {
            method: 'POST',
            body: formData
        });

        if (!response.ok) {
            console.warn('[STT] HTTP ' + response.status);
            return null;
        }

        const result = await response.json();
        if (result.success && result.text) {
            return result.text;
        } else {
            console.warn('[STT] 失败: ' + (result.message || 'unknown'));
            return null;
        }
    } catch (e) {
        console.warn('[STT] 网络错误: ' + e.message);
        return null;
    }
}

function resetMicUI() {
    isRecording = false;
    const micBtn = document.getElementById('micBtn');
    if (micBtn) {
        micBtn.classList.remove('recording');
        micBtn.querySelector('.mic-icon').innerHTML = '<svg class="ui-icon" width="20" height="20" fill="none" stroke="currentColor" stroke-width="1.7" aria-hidden="true"><use href="#icon-mic"></use></svg>';
        if (engineUsed === 'api') {
            micBtn.title = '语音输入 — 上次使用 API 引擎';
        } else if (engineUsed === 'webspeech') {
            micBtn.title = '语音输入 — 上次使用浏览器引擎';
        } else {
            micBtn.title = '语音输入（点击开始/停止）';
        }
    }
    pcmSamples = [];
    speechRecognition = null;
    audioContext = null;
    scriptProcessor = null;
    micStream = null;
}

function sendChat(requestKind = 'message') {
    if (conversationBusy) {
        showToast('正在切换会话，请稍后发送', 'info');
        return Promise.resolve(false);
    }
    if (isProcessing) {
        showToast('可在输入框填写新方向，再点击「纠正并继续」', 'info');
        return Promise.resolve(false);
    }
    isProcessing = true;
    cancelBeforeStart = false;
    updateSendButton(true);
    const task = executeChat(requestKind);
    activeChatPromise = task;
    return task.finally(() => {
        if (activeChatPromise === task) { activeChatPromise = null; isProcessing = false; updateSendButton(false); }
    });
}

async function executeChat(requestKind = 'message') {
    const input = document.getElementById('chatInput');
    const prompt = input.value;
    if (!prompt.trim()) {
        showToast('请输入您的问题（查询车次、调度场景、高铁知识等）', 'warning');
        return;
    }
    if (prompt.length > 8000) { showToast('输入超过8000字符，请分轮补充', 'warning'); return; }
    try {
        if (conversationReady) await conversationReady;
        if (!chatSessionId) await createChatSession();
    } catch (error) { showToast(error.message, 'error'); return; }
    if (!chatSessionId) return;
    if (cancelBeforeStart) return;
    appendChatMessage('user', prompt);
    lastSubmittedPrompt = prompt;
    document.getElementById('restoreBtn').hidden = true;
    input.value = '';
    input.dispatchEvent(new Event('input'));
    input.style.height = '44px';
    isProcessing = true;
    document.getElementById('restoreBtn').hidden = true;
    updateSendButton(true);
    showStopButton(true);
    resetProgress();
    streamTerminal = null;
    requestStartedAt = performance.now();
    document.getElementById('requestElapsed').textContent = '已用时 0 秒';
    requestStatus('请求已发送，等待服务处理', 'running');
    requestTimer = setInterval(() => {
        document.getElementById('requestElapsed').textContent =
            `已用时 ${Math.floor((performance.now() - requestStartedAt) / 1000)} 秒`;
    }, 1000);

    // 创建新的 AbortController
    abortController = new AbortController();
    activeRequestId = crypto.randomUUID ? crypto.randomUUID() :
        'req_' + Date.now() + '_' + Math.random().toString(36).slice(2);
    lastStopConfirmed = false;

    try {
        const response = await fetch('/api/agent_chat_stream', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ prompt: prompt, session_id: chatSessionId,
                optimization_objective:document.getElementById('chatObjective')?.value||null,
                request_id: activeRequestId, request_kind: requestKind }),
            signal: abortController.signal
        });
        if (!response.ok) {
            const failure = await response.json().catch(() => ({}));
            throw new Error(failure.message || '服务器响应异常 (HTTP ' + response.status + ')');
        }
        if (!response.body || !response.headers.get('Content-Type')?.includes('text/event-stream')) {
            throw new Error('服务未返回预期的事件流');
        }

        const reader = response.body.getReader();
        const decoder = new TextDecoder();
        let buffer = '';
        while (true) {
            const { done, value } = await reader.read();
            if (done) break;
            buffer += decoder.decode(value, { stream: true });
            const lines = buffer.split('\n');
            buffer = lines.pop() || '';
            for (const line of lines) {
                if (line.startsWith('data: ')) {
                    const data = line.slice(6);
                    if (data.trim()) {
                        handleStreamEvent(JSON.parse(data));
                        if (streamTerminal) break;
                    }
                }
            }
            if (streamTerminal) {
                // 明确终态后释放读取器，不依赖代理或服务器的连接关闭时机。
                await reader.cancel();
                break;
            }
        }
        if (!streamTerminal) throw new Error('连接结束，尚未收到处理结果；请重试');
    } catch (error) {
        if (error.name === 'AbortError') {
            requestStatus(lastStopConfirmed ? '停止请求已登记；可填写纠正方向' : '连接已停止，后台停止状态未确认', 'canceled');
            interruptProgress('已停止接收结果');
            appendChatMessage('system', lastStopConfirmed ?
                '本轮已中断。可保留上下文，输入纠正方向并继续；后台计算将在可中断边界退出。' :
                '连接已停止。尚未确认后台停止，可稍后重试；当前输入已保留。');
            if (thinkingBlock) {
                markThinkingBlockError(thinkingBlock, '用户中断');
                thinkingBlock = null;
                thinkingContent = null;
            }
        } else {
            showChatFailureStatus();
            console.error('请求失败:', error);
            appendChatMessage('error', '处理失败：' + error.message);
        }
    } finally {
        clearInterval(requestTimer);
        requestTimer = null;
        document.getElementById('requestElapsed').textContent =
            `用时 ${((performance.now() - requestStartedAt) / 1000).toFixed(1)} 秒`;
        document.getElementById('restoreBtn').hidden = streamTerminal === 'result' || !!input.value;
        isProcessing = false;
        abortController = null;
        activeRequestId = null;
        updateSendButton(false);
        showStopButton(false);
        refreshConversationList().catch(error => { console.warn('历史刷新失败', error); showToast(error.message, 'warning'); });
    }
}

function stopProcessing() {
    if (!activeRequestId) {
        // Preparing a session has no server request yet. Never send an empty cancel.
        if (isProcessing) cancelBeforeStart = true;
        return Promise.resolve(true);
    }
    const session = chatSessionId;
    const id = activeRequestId;
    if (pendingStop?.id === id && pendingStop.session === session) return pendingStop.task;
    const task = registerStop(session, id, abortController).finally(() => {
        if (pendingStop?.task === task) pendingStop = null;
    });
    pendingStop = {session, id, task};
    return task;
}

async function registerStop(session, id, controller) {
    const stillCurrent = () => chatSessionId === session && activeRequestId === id;
    try {
        const receipt = await conversationApi('/api/conversations/' + encodeURIComponent(session) + '/cancel', {
            method: 'POST', body: JSON.stringify({request_id: id})
        });
        if (receipt.stop_registered !== true) throw new Error('未收到停止登记回执');
        if (!stillCurrent()) return !activeRequestId;
        lastStopConfirmed = true;
        if (controller) {
            controller.abort();
        } else {
            // A request recovered from history has no local SSE reader or finally block.
            activeRequestId = null;
            isProcessing = false;
            updateSendButton(false);
            showStopButton(false);
            requestStatus('停止请求已登记，可刷新历史核对最终状态', 'canceled');
        }
        return true;
    } catch (error) {
        if (!stillCurrent()) return !activeRequestId;
        requestStatus('停止状态未确认，请重试或核对历史', 'failed');
        showToast(error.message, 'warning');
        return false;
    }
}

function showStopButton(show) {
    const stopBtn = document.getElementById('stopBtn');
    if (stopBtn) {
        stopBtn.style.display = show ? 'flex' : 'none';
    }
}

// ── 思考过程追踪（Thinking Block，类似 ChatGPT/DeepSeek）──
let abortController = null;
let thinkingBlock = null;      // 当前思考过程块 DOM
let thinkingContent = null;    // 思考过程文本容器

function showChatFailureStatus() {
    // A failed chat receipt can coexist with a registered dispatch task.
    requestStatus('请查看本轮提示，可恢复原输入', 'failed');
    interruptProgress('会话未正常完成，请查看提示');
}

function handleStreamEvent(event) {
    switch (event.type) {
        case 'start':
            activeRequestId = event.request_id || activeRequestId;
            thinkingBlock = null;
            thinkingContent = null;
            break;
        case 'canceled':
            streamTerminal = 'canceled';
            requestStatus(event.message || '停止请求已登记', 'canceled');
            interruptProgress('本轮已中断');
            if (thinkingBlock) markThinkingBlockError(thinkingBlock, '本轮已中断');
            appendChatMessage('system', '本轮已中断，可填写纠正方向并继续。');
            break;

        case 'thinking_start':
            // 创建思考过程块（始终展开，用户可手动折叠）
            thinkingBlock = createThinkingBlock(event.label || '思考中...');
            thinkingContent = thinkingBlock.querySelector('.thinking-block-content');
            break;

        case 'thinking_end':
            // 标记完成但保持展开，让用户看到完整思考过程
            if (thinkingBlock) {
                finalizeThinkingBlock(thinkingBlock);
                // 不置 null，保留引用以便后续 thought 事件（如 L1-L4 结构化步骤）
            }
            break;

        case 'thought':
        case 'thinking':
            {
                const title = event.title || '';
                const detail = event.detail || '';

                if (!title && detail) {
                    // 流式 token：追加到 thinking block
                    if (!thinkingContent) {
                        thinkingBlock = createThinkingBlock('思考中...');
                        thinkingContent = thinkingBlock.querySelector('.thinking-block-content');
                    }
                    if (thinkingContent.textContent.length < 64000) thinkingContent.textContent += detail.slice(0, 64000-thinkingContent.textContent.length);
                    scrollChatToBottom();
                } else if (title) {
                    // 结构化步骤：也追加到 thinking block
                    if (!thinkingContent) {
                        thinkingBlock = createThinkingBlock('思考中...');
                        thinkingContent = thinkingBlock.querySelector('.thinking-block-content');
                    }
                    const icon = event.icon || '';
                    thinkingContent.textContent += '\n\n' + (icon ? icon + ' ' : '') + title;
                    if (detail) thinkingContent.textContent += ': ' + detail;
                    scrollChatToBottom();
                }
            }
            break;

        case 'progress':
            // 旧摘要事件只描述已返回的记录，不驱动实时阶段状态。
            break;

        case 'stage': {
            window.KARailEvidence?.recordStage(event, document);
            const layer = /^L[1-4]$/.test(event.stage) ? Number(event.stage.slice(1)) : null;
            if (layer) {
                if (event.status === 'running') {
                    for (let i = layer; i <= 4; i++) setStepState(i, 'pending');
                }
                setStepState(layer, event.status === 'completed' ? 'done' : 'active');
            }
            document.getElementById('progressText').textContent = event.message || event.stage;
            requestStatus((event.attempt ? `第 ${event.attempt} 轮 · ` : '') + (event.message || event.stage), 'running');
            break;
        }

        case 'result':
            streamTerminal = 'result';
            if(event.data.mode==='dispatch_task') {
                if(thinkingBlock){finalizeThinkingBlock(thinkingBlock);thinkingBlock=null;thinkingContent=null;}
                appendChatMessage('agent',event.data.chat_message);
                requestStatus('任务已登记，后台执行与页面连接分离','completed');
                window.KARailTasks?.watch(event.data.session_id||chatSessionId);
                break;
            }
            requestStatus(event.data.mode === 'incomplete' ? '需要补充信息' : '处理完成', 'completed');
            // 标记思考完成
            if (thinkingBlock) {
                finalizeThinkingBlock(thinkingBlock);
                thinkingBlock = null;
                thinkingContent = null;
            }
            const uiAction = event.data.ui_action || 'render_dispatch';
            const chatMessage = event.data.chat_message || '处理完成';
            if (uiAction === 'render_chat') {
                displayChatResult(event.data);
            } else if (uiAction === 'render_query') {
                displayQueryResult(event.data);
            } else {
                displayResult(event.data);
            }
            displayAdmissionRecord(event.data);
            window.KARailEvidence?.render(event.data, document);
            // 终态由本次返回类型确定；不把结果回放或轻量问答伪装成实时四层进度。
            document.getElementById('progressText').textContent = event.data.mode === 'incomplete'
                ? '请补充场景信息'
                : (uiAction === 'render_query' ? '查询已完成'
                    : (uiAction === 'render_chat' ? '回答已完成' : '方案已返回，请查看准入记录'));
            appendChatMessage('agent', chatMessage);
            break;

        case 'error':
            streamTerminal = 'error';
            displayAdmissionRecord(event);
            if (window.KARailEvidence?.render(event, document)) {
                document.getElementById('detailSection')?.classList.add('visible');
            }
            showChatFailureStatus();
            if (thinkingBlock) {
                markThinkingBlockError(thinkingBlock, event.message);
                thinkingBlock = null;
                thinkingContent = null;
            }
            appendChatMessage('error', event.message || '处理失败');
            break;
    }
}

// ── Thinking Block 工具函数 ──

function createThinkingBlock(label) {
    // 使用 msg-thinking 类作为容器，保证在消息流中可见
    const chatMessages = document.getElementById('chatMessages');
    if (!chatMessages) {
        console.error('[Thinking] chatMessages 容器不存在!');
        return null;
    }
    const wrapper = document.createElement('div');
    wrapper.className = 'msg msg-thinking';
    const block = document.createElement('div');
    block.className = 'thinking-block';
    block.innerHTML = `
        <div class="thinking-block-header" onclick="this.parentElement.classList.toggle('collapsed')">
            <span class="thinking-dot"></span>
            <span class="thinking-block-label">${escapeHtml(label)}</span>
            <span class="thinking-arrow">&#9660;</span>
        </div>
        <div class="thinking-block-content"></div>
    `;
    wrapper.appendChild(block);
    chatMessages.appendChild(wrapper);
    scrollChatToBottom();
    return block;
}

function finalizeThinkingBlock(block) {
    if (!block) return;
    block.classList.add('collapsed');
    const dot = block.querySelector('.thinking-dot');
    const label = block.querySelector('.thinking-block-label');
    if (dot) dot.classList.add('done');
    if (label) {
        label.classList.add('done');
        label.textContent = '思考完成';
    }
}

function markThinkingBlockError(block, errorMsg) {
    if (!block) return;
    const dot = block.querySelector('.thinking-dot');
    const label = block.querySelector('.thinking-block-label');
    if (dot) {
        dot.classList.add('done');
        dot.style.background = 'var(--danger)';
        dot.style.boxShadow = '0 0 4px var(--danger)';
        dot.style.animation = 'none';
    }
    if (label) {
        label.textContent = '思考中断: ' + (errorMsg || '未知错误');
        label.style.color = 'var(--danger)';
        label.classList.add('done');
    }
}

function createChatAvatar(type) {
    const avatar = document.createElement('span');
    avatar.className = 'msg-avatar';
    // Role text remains visible in metadata; the icon is decorative and local.
    avatar.setAttribute('aria-hidden', 'true');
    const ns = 'http://www.w3.org/2000/svg';
    const svg = document.createElementNS(ns, 'svg');
    svg.setAttribute('class', 'ui-icon');
    svg.setAttribute('viewBox', '0 0 24 24');
    if (type === 'user') {
        const head = document.createElementNS(ns, 'circle');
        head.setAttribute('cx', '12'); head.setAttribute('cy', '8'); head.setAttribute('r', '4');
        const shoulders = document.createElementNS(ns, 'path');
        shoulders.setAttribute('d', 'M4 21v-2a8 8 0 0 1 16 0v2');
        svg.append(head, shoulders);
    } else {
        const use = document.createElementNS(ns, 'use');
        use.setAttribute('href', type === 'agent' ? '#icon-train' : type === 'error' ? '#icon-warning' : '#icon-info');
        svg.appendChild(use);
    }
    avatar.appendChild(svg);
    return avatar;
}

function appendChatMessage(type, content, returnElement, recordedAt) {
    const chatMessages = document.getElementById('chatMessages');
    if (type === 'user') chatMessages.querySelector('.welcome-workspace')?.remove();
    const msgDiv = document.createElement('div');
    msgDiv.className = `msg msg-${type} msg-with-avatar`;
    msgDiv.appendChild(createChatAvatar(type));
    const messageContent = document.createElement('div');
    messageContent.className = 'msg-content';
    const bubble = document.createElement('div');
    bubble.className = 'msg-bubble';
    bubble.textContent = content;
    messageContent.appendChild(bubble);
    const meta = document.createElement('div');
    meta.className = 'msg-meta';
    const role = document.createElement('span');
    role.className = 'msg-role';
    role.textContent = ({user: '您', agent: '调度助手', system: '会话提示', error: '请求未完成'})[type] || '消息';
    meta.appendChild(role);
    if (type === 'agent') {
        const copy = document.createElement('button');
        copy.className = 'copy-message';
        copy.textContent = '复制内容';
        copy.onclick = async () => {
            try { await navigator.clipboard.writeText(bubble.textContent); showToast('内容已复制', 'success'); }
            catch (_) { showToast('当前浏览器无法复制，请选择文本复制', 'warning'); }
        };
        meta.appendChild(copy);
    }
    const timeDiv = document.createElement('div');
    timeDiv.className = 'msg-time';
    const historical = typeof recordedAt === 'number' && Number.isFinite(recordedAt);
    const now = historical ? new Date(recordedAt * 1000) : new Date();
    timeDiv.textContent = (historical ? `${now.getMonth()+1}/${now.getDate()} ` : '') +
        `${now.getHours().toString().padStart(2,'0')}:${now.getMinutes().toString().padStart(2,'0')}`;
    if (historical) timeDiv.title = '历史请求创建时间';
    meta.appendChild(timeDiv);
    messageContent.appendChild(meta);
    msgDiv.appendChild(messageContent);
    chatMessages.appendChild(msgDiv);
    scrollChatToBottom(type === 'user');
    if (returnElement) return bubble;
}

function scrollChatToBottom(force = false) {
    const chatMessages = document.getElementById('chatMessages');
    // Follow user intent captured before content grows, rather than measuring after appending.
    if (force || chatFollowLatest) {
        chatFollowLatest = true;
        chatMessages.scrollTop = chatMessages.scrollHeight;
    }
    document.getElementById('chatLatestBtn').hidden = chatFollowLatest;
}

function toggleChatReading(open) {
    const dialog = document.getElementById('chatReadingDialog');
    const button = document.getElementById('chatReadingBtn');
    const expanded = open === undefined ? !dialog.open : open;
    if (expanded === dialog.open) return;
    const messages = document.getElementById('chatMessages');
    const position = messages.scrollTop;
    if (expanded) {
        const card = document.querySelector('.chat-panel');
        chatReadingAnchor = document.createComment('chat reading return position');
        card.before(chatReadingAnchor);
        dialog.appendChild(card);
        chatPreviousOverflow = document.body.style.overflow;
        document.body.style.overflow = 'hidden';
        dialog.showModal();
    } else {
        dialog.close();
        chatReadingAnchor.replaceWith(dialog.querySelector('.chat-panel'));
        chatReadingAnchor = null;
        document.body.style.overflow = chatPreviousOverflow;
    }
    button.textContent = expanded ? '收起阅读' : '展开阅读';
    button.setAttribute('aria-expanded', String(expanded));
    messages.scrollTop = position;
    if (chatFollowLatest) scrollChatToBottom(true);
    button.focus({preventScroll: true});
}

function updateSendButton(processing) {
    const sendBtn = document.getElementById('sendBtn');
    const correctBtn = document.getElementById('correctBtn');
    if (correctBtn) correctBtn.textContent = processing ? '中断并纠正' : '纠正并继续';
    if (processing) {
        sendBtn.disabled = true;
        sendBtn.innerHTML = '<span class="loading-dots"></span>处理中';
        sendBtn.style.opacity = '0.7';
    } else {
        sendBtn.disabled = false;
        sendBtn.innerHTML = '<svg class="ui-icon" width="20" height="20" fill="none" stroke="currentColor" stroke-width="1.7" aria-hidden="true"><use href="#icon-send"></use></svg> 发送';
        sendBtn.style.opacity = '1';
    }
}

function resetProgress() {
    window.KARailEvidence?.reset(document);
    clearOperationalMetrics();
    // A new request/conversation must not retain a prior scenario's line overlays.
    if (typeof window._optDelayMap !== 'undefined') window._optDelayMap = {};
    if (typeof window._refreshLineMap === 'function') window._refreshLineMap();
    diagramRequestId++;
    if (activeTimetableWorkspace) { activeTimetableWorkspace.destroy(); activeTimetableWorkspace = null; }
    if (diagramRequestController) diagramRequestController.abort();
    diagramRequestController = null;
    for (let i = 1; i <= 4; i++) {
        const step = document.getElementById(`step${i}`);
        if (step) {
            step.className = 'progress-step';
            const st = step.querySelector('.step-status');
            if (st) st.textContent = '';
        }
    }
    document.getElementById('progressText').textContent = '等待输入...';
    document.getElementById('metricTotalDelay').textContent = '-';
    document.getElementById('metricMaxDelay').textContent = '-';
    document.getElementById('metricAvgDelay').textContent = '-';
    document.getElementById('metricOnTime').textContent = '-';
    document.getElementById('metricGrade').textContent = '-';
    document.getElementById('metricAffected').textContent = '-';
    document.getElementById('metricTerminalOnTime').textContent = '-';
    document.getElementById('metricRecoveryRate').textContent = '-';
    document.getElementById('metricStationPressure').textContent = '-';
    document.getElementById('metricStationPressure').title = '';
    if (document.getElementById('metricPopulation')) document.getElementById('metricPopulation').textContent = '等待本次方案 · 统计范围待确认';
    // 重置指标颜色
    ['mb-total','mb-max','mb-avg'].forEach(id => {
        const el = document.getElementById(id);
        if (el) { el.className = 'metric-box'; }
    });
    document.getElementById('riskWarnings').innerHTML = '<div class="risk-empty">尚未进行方案评估</div>';
    const detailSection = document.getElementById('detailSection');
    if (detailSection) detailSection.classList.remove('visible');
    const detailContent = document.getElementById('detailContent');
    if (detailContent) detailContent.classList.remove('open');
    const detailToggle = document.getElementById('detailToggle');
    if (detailToggle) detailToggle.classList.remove('open');
    ['admissionSection', 'naturalPlanSection', 'solverInfoSection', 'comparisonResultsSection', 'opsGuideSection', 'scheduleSection', 'diagramSection']
        .forEach(id => { const section = document.getElementById(id); if (section) section.style.display = 'none'; });
    const arrow = document.getElementById('detailArrow');
    if (arrow) arrow.innerHTML = '&#9660;';
}

function setStepState(stepNum, state) {
    const step = document.getElementById(`step${stepNum}`);
    if (!step) return;
    const st = step.querySelector('.step-status');
    if (state === 'done') {
        step.classList.remove('active');
        step.classList.add('done');
        if (st) st.textContent = '已完成';
    } else if (state === 'active') {
        step.classList.remove('done');
        step.classList.add('active');
        if (st) st.textContent = '进行中';
    } else if (state === 'pending') {
        step.classList.remove('done', 'active');
        if (st) st.textContent = '';
    }
}

function interruptProgress(message) {
    document.querySelectorAll('.progress-step.active').forEach(step => {
        step.classList.remove('active');
        step.classList.add('interrupted');
        const status = step.querySelector('.step-status');
        if (status) status.textContent = '已中断';
    });
    document.getElementById('progressText').textContent = message;
}

function admissionRecordText(data) {
    const policy = data.policy_decision;
    const validation = data.validation_result;
    if (!policy && !validation && data.explanation_admitted === undefined) return '';
    const status = value => value === true ? '通过' : value === false ? '未通过' : '缺少记录';
    const decision = policy?.decision === 'accept' ? '接受' : (policy?.decision || '缺少记录');
    const lines = [`约束检查：${status(validation?.is_valid)}`,
        `方案准入：${decision}${policy?.reason ? ' · ' + policy.reason : ''}`,
        `最终说明检查：${status(data.explanation_admitted)}`];
    if (data.llm_response_type === 'grounded_fallback') {
        lines.push('说明来源：程序事实说明；原始模型草稿未通过检查。');
    }
    if (validation?.scope) lines.push(`检查范围：${validation.scope}`);
    lines.push('以上为项目配置下的检查记录，执行前须人工复核。');
    return lines.join('\n');
}

function displayAdmissionRecord(data) {
    const section = document.getElementById('admissionSection');
    const content = document.getElementById('admissionContent');
    if (!section || !content) return;
    const text = admissionRecordText(data);
    section.style.display = text ? 'block' : 'none';
    content.textContent = text;
}

function clearOperationalMetrics() {
    ['opsArrivalOnTime','opsArrivalAvg','opsArrivalMax','opsArrivalLate','opsArrivalTotal','opsAdjusted'].forEach(id => {
        const node = document.getElementById(id); if (node) node.textContent = '—';
    });
    const scope = document.getElementById('opsPopulation');
    if (scope) {scope.textContent = '等待方案 · 到达统计尚不可用';scope.title = '';}
}

function renderOperationalMetrics(data) {
    clearOperationalMetrics();
    const metrics = data.operational_metrics;
    if (!metrics || metrics.contract_version !== 'karail_arrival_quality_20261009' || metrics.measurement_point !== 'last_modelled_arrival_per_train') return;
    const population = metrics.total_trains, measured = metrics.measured_trains, threshold = metrics.on_time_threshold_seconds;
    if (!Number.isInteger(population) || population <= 0 || !Number.isInteger(measured) || measured < 0 || measured > population || !Number.isFinite(threshold) || threshold < 0 || metrics.on_time_operator !== '<=') return;
    const available = metrics.arrival_available === true && measured === population;
    const set = (id,value) => {const node=document.getElementById(id);if(node) node.textContent=value;};
    const delay = value => available && typeof value==='number' && Number.isFinite(value) && value>=0 ? value.toFixed(2) : '未提供';
    const count = (value,enabled) => enabled && Number.isInteger(value) && value>=0 && value<=population ? String(value) : '未提供';
    const rate = metrics.arrival_on_time_rate;
    set('opsArrivalOnTime',available && typeof rate==='number' && Number.isFinite(rate) && rate>=0 && rate<=1 ? (rate*100).toFixed(1)+'%' : '未提供');
    set('opsArrivalAvg',delay(metrics.avg_arrival_delay_minutes));
    set('opsArrivalMax',delay(metrics.max_arrival_delay_minutes));
    set('opsArrivalTotal',delay(metrics.total_arrival_delay_minutes));
    set('opsArrivalLate',count(metrics.late_arrival_train_count,available));
    set('opsAdjusted',count(metrics.adjusted_train_count,metrics.adjustment_comparison_available===true));
    set('opsPopulation',`${population} 列 · 到达依据 ${measured}/${population} · 正点阈值 ≤${threshold/60}分（配置）`);
    const points = Array.isArray(metrics.measurement_points) ? metrics.measurement_points.filter(point=>point && typeof point.train_id==='string' && typeof point.station_code==='string') : [];
    document.getElementById('opsPopulation').title='统计点为各列最后建模到达节点：'+points.map(point=>`${point.train_id}/${point.station_name||point.station_code}`).join('、');
}

function displayResult(data) {
    if (!data) return;
    try {
        renderOperationalMetrics(data);
        const stats = data.delay_statistics || {};
        const evalReport = data.evaluation_report || {};
        const dm = data.dispatcher_metrics || {};

        // Display only the current metric contract. Old persisted payloads must
        // not relabel an incompatible historical average as the new objective.
        const currentMetrics = data.metric_contract_version === 'karail_timetable_metrics_20261009';
        const validRate = value => Number.isFinite(value) && value >= 0 && value <= 1;
        const finiteDelay = value => Number.isFinite(value) && value >= 0 ? value : null;
        const totalDelay = finiteDelay(stats.total_delay_minutes);
        const maxDelay = finiteDelay(stats.max_delay_minutes);
        const avgDelay = currentMetrics ? finiteDelay(stats.fixed_population_avg_max_delay_minutes) : null;
        const set = (id, text) => { const el = document.getElementById(id); if (el) el.textContent = text; };
        set('metricTotalDelay', totalDelay === null ? '待确认' : totalDelay.toFixed(1));
        set('metricMaxDelay', maxDelay === null ? '待确认' : maxDelay.toFixed(1));
        set('metricAvgDelay', avgDelay === null ? '待确认' : avgDelay.toFixed(2));
        set('metricOnTime', currentMetrics && validRate(data.on_time_rate) ? (data.on_time_rate * 100).toFixed(1) + '%' : '待确认');
        set('metricGrade', currentMetrics && ['A','B','C','D'].includes(evalReport.evaluation_grade) ? evalReport.evaluation_grade : '待确认');
        set('metricAffected', Number.isInteger(stats.affected_trains_count) && stats.affected_trains_count >= 0 ? stats.affected_trains_count : '待确认');
        // Neutral metric colours: project scores and delay thresholds are not a
        // certified safety classification or a substitute for admission records.
        ['mb-total','mb-max','mb-avg'].forEach(id => { const el = document.getElementById(id); if (el) el.className = 'metric-box'; });
        const terminal = currentMetrics && validRate(dm.terminal_on_time_rate) ? (dm.terminal_on_time_rate * 100).toFixed(1) + '%' : '待确认';
        const recovery = currentMetrics && validRate(dm.delay_recovery_rate) ? (dm.delay_recovery_rate * 100).toFixed(1) + '%' :
            (currentMetrics && dm.available && stats.affected_trains_count === 0 ? '不适用' : '待确认');
        set('metricTerminalOnTime', terminal);
        set('metricRecoveryRate', recovery);
        const pressure = currentMetrics && Number.isInteger(dm.station_pressure_max) && dm.station_pressure_max >= 0 ? dm.station_pressure_max : null;
        set('metricStationPressure', pressure === null ? '待确认' : pressure + '列');
        const pressureEl = document.getElementById('metricStationPressure');
        if (pressureEl) pressureEl.title = pressure === null ? '缺少本次指标依据' : (dm.station_pressure_max_name || '-') + ' · 全方案累计，不是并发占用';
        const population = Number.isInteger(data.total_trains) && data.total_trains > 0 ? data.total_trains : null;
        const threshold = finiteDelay(data.on_time_threshold_seconds);
        set('metricPopulation', currentMetrics && population !== null && threshold !== null ?
            `本次 ${population} 列 · 准点阈值 ≤ ${threshold / 60} 分钟 · 到发时刻核算` +
            (data.metric_scope?.not_returned_train_count > 0 ? ` · 原图 ${data.metric_scope.reference_total_trains} 列，${data.metric_scope.not_returned_train_count} 列未返回，不计入指标` : '')
            + (data.metric_scope?.partial_train_count > 0 ? ` · ${data.metric_scope.partial_train_count} 列按模型窗口节点统计，窗口外节点未返回` : '')
            : '指标版本或统计范围待确认');

        // 风险提示
        const risks = evalReport.risk_warnings || [];
        const riskContainer = document.getElementById('riskWarnings');
        if (risks.length > 0) {
            riskContainer.innerHTML = risks.map(risk =>
                `<div class="risk-tag"><span class="risk-icon">&#9888;</span><span>${escapeHtml(String(risk))}</span></div>`
            ).join('');
        } else {
            riskContainer.innerHTML = '<div class="risk-empty">本次方案未返回风险提示；请查看约束与准入检查记录</div>';
        }

        // 详细方案 - 自动展开
        const detailSection = document.getElementById('detailSection');
        const detailContent = document.getElementById('detailContent');
        const detailToggle = document.getElementById('detailToggle');
        const detailArrow = document.getElementById('detailArrow');
        if (detailSection) detailSection.classList.add('visible');
        if (detailContent && !detailContent.classList.contains('open')) {
            detailContent.classList.add('open');
            if (detailToggle) detailToggle.classList.add('open');
            if (detailArrow) detailArrow.innerHTML = '&#9650;';
        }

        const naturalPlanSection = document.getElementById('naturalPlanSection');
        const naturalPlanContent = document.getElementById('naturalPlanContent');
        if (data.natural_language_plan && naturalPlanSection && naturalPlanContent) {
            naturalPlanSection.querySelector('.info-card-title').textContent = '调度方案说明';
            naturalPlanSection.style.display = 'block';
            naturalPlanContent.textContent = data.natural_language_plan;
            naturalPlanContent.style.whiteSpace = 'pre-wrap';
        } else if (naturalPlanSection) {
            naturalPlanSection.style.display = 'none';
            if (naturalPlanContent) naturalPlanContent.textContent = '';
        }
        const opsGuideSection = document.getElementById('opsGuideSection');
        const opsGuideContent = document.getElementById('opsGuideContent');
        const opsGuide = data.operations_guide;
        if (opsGuide && (opsGuide.steps || opsGuide.operations) && opsGuideSection && opsGuideContent) {
            opsGuideSection.style.display = 'block';
            const guide = opsGuide;
            let html = `<p style="margin-bottom:10px;font-size:13px;">以下为相似知识条目，不表示本次已确认为该条目中的专门故障；须核对原文、设备和适用条件。</p><div style="margin-bottom:12px;font-size:15px;font-weight:600;color:#ffab00;">检索条目：${escapeHtml(guide.scene_name || '调度操作参考')}</div>`;

            // 优先使用新结构 steps
            if (guide.steps && guide.steps.length > 0) {
                guide.steps.forEach((step, idx) => {
                    const phase = step.phase || `步骤 ${idx + 1}`;
                    const priority = step.priority || 'medium';
                    const timeLimit = step.time_limit || '';
                    const actions = step.actions || [];

                    let badgeClass = 'ops-badge-medium';
                    let badgeText = '一般';
                    if (priority === 'critical') { badgeClass = 'ops-badge-critical'; badgeText = '关键'; }
                    else if (priority === 'high') { badgeClass = 'ops-badge-high'; badgeText = '高优'; }

                    html += `<div class="ops-step-card">`;
                    html += `<div class="ops-step-header">`;
                    html += `<span class="ops-step-phase">${escapeHtml(phase)}</span>`;
                    html += `<span class="ops-badge ${badgeClass}">${badgeText}</span>`;
                    if (timeLimit) {
                        html += `<span class="ops-time-limit">时限：${escapeHtml(timeLimit)}</span>`;
                    }
                    html += `</div>`;
                    html += `<ul class="ops-action-list">`;
                    actions.forEach(action => {
                        html += `<li>${escapeHtml(action)}</li>`;
                    });
                    html += `</ul></div>`;
                });
            } else if (guide.operations && guide.operations.length > 0) {
                // 兼容旧结构：扁平 operations 列表
                html += guide.operations.map((op) => {
                    const trimmed = op.trim();
                    if (/^\d+[\.、\s]/.test(trimmed)) { return `<div style="margin:4px 0;">${escapeHtml(trimmed)}</div>`; }
                    return `<div style="margin:4px 0;">${escapeHtml(trimmed)}</div>`;
                }).join('');
            }

            html += `<div style="margin-top:12px;font-size:12px;color:#5a6a7f;border-top:1px dashed #1e3a5f;padding-top:8px;">`;
            html += `来源：${escapeHtml(guide.source || '系统生成')} | 匹配度：${guide.match_score || 0}`;
            html += `</div>`;
            opsGuideContent.innerHTML = html;
        }

        // ── 求解器选择与Portfolio推荐 ──
        const solverInfoSection = document.getElementById('solverInfoSection');
        const solverInfoContent = document.getElementById('solverInfoContent');
        const selectedSolver = data.selected_solver || '待确认';
        const reasoning = data.reasoning || '';
        const comparisonResults = data.comparison_results;
        if (solverInfoSection && solverInfoContent) {
            solverInfoSection.style.display = 'block';
            let solverHtml = `<div style="display:flex;align-items:center;gap:10px;flex-wrap:wrap;">`;
            solverHtml += `<span style="font-weight:600;color:var(--accent);font-size:15px;">${escapeHtml(selectedSolver.toUpperCase())}</span>`;
            solverHtml += `<span style="color:var(--text-muted);font-size:12px;">求解器</span>`;
            if (data.eval_grade) {
                solverHtml += `<span class="ops-badge ops-badge-critical" style="margin-left:8px;">评级 ${escapeHtml(data.eval_grade)}</span>`;
            }
            solverHtml += `</div>`;
            if (reasoning) {
                // 提取Portfolio策略信息
                const strategyMatch = reasoning.match(/【Portfolio.*?】[^【]*/);
                const solverReasonMatch = reasoning.match(/【L2求解器推荐】[^【]*/);
                solverHtml += `<div style="margin-top:8px;font-size:13px;color:var(--text-secondary);">`;
                if (solverReasonMatch) {
                    solverHtml += `<div>${escapeHtml(solverReasonMatch[0])}</div>`;
                }
                if (strategyMatch) {
                    solverHtml += `<div style="color:var(--accent);margin-top:4px;">${escapeHtml(strategyMatch[0])}</div>`;
                }
                solverHtml += `</div>`;
            }
            solverInfoContent.innerHTML = solverHtml;
        }

        // ── 多求解器对比结果 ──
        const comparisonSection = document.getElementById('comparisonResultsSection');
        const comparisonContent = document.getElementById('comparisonResultsContent');
        if (comparisonResults && comparisonSection && comparisonContent) {
            const allResults = comparisonResults.all_results || [];
            const pareto = comparisonResults.pareto_solvers || [];
            const tradeOff = comparisonResults.trade_off_analysis;
            if (allResults.length > 0 || comparisonResults.comparison_summary) {
                comparisonSection.style.display = 'block';
                let compHtml = '<p>候选方案用于比较；主解准入见上方记录，Pareto标记不表示候选已逐项通过准入。</p>';
                if (comparisonResults.comparison_summary) {
                    compHtml += `<div style="margin-bottom:10px;color:var(--text-secondary);font-size:13px;">${escapeHtml(comparisonResults.comparison_summary)}</div>`;
                }
                if (allResults.length > 0) {
                    compHtml += `<table style="width:100%;border-collapse:collapse;font-size:12px;"><thead><tr style="color:var(--text-muted);">`;
                    compHtml += `<th style="text-align:left;padding:4px 8px;">求解器</th>`;
                    compHtml += `<th style="text-align:right;padding:4px 8px;">总延误(min)</th>`;
                    compHtml += `<th style="text-align:right;padding:4px 8px;">最大延误(min)</th>`;
                    compHtml += `<th style="text-align:right;padding:4px 8px;">耗时(s)</th>`;
                    compHtml += `<th style="text-align:center;padding:4px 8px;">Pareto</th></tr></thead><tbody>`;
                    allResults.forEach(r => {
                        const isPareto = pareto.includes(r.scheduler || r.solver || '');
                        const isBest = r.scheduler === comparisonResults.best_scheduler || r.solver === comparisonResults.best_scheduler;
                        compHtml += `<tr style="${isBest ? 'color:var(--accent);font-weight:600;' : ''}border-top:1px solid var(--border-color);">`;
                        compHtml += `<td style="padding:4px 8px;">${escapeHtml(r.scheduler || r.solver || '?')}${isBest ? ' &#11088;' : ''}</td>`;
                        compHtml += `<td style="text-align:right;padding:4px 8px;">${formatFiniteMetric(r.total_delay_minutes ?? r.total_delay_min)}</td>`;
                        compHtml += `<td style="text-align:right;padding:4px 8px;">${formatFiniteMetric(r.max_delay_minutes ?? r.max_delay_min)}</td>`;
                        compHtml += `<td style="text-align:right;padding:4px 8px;">${formatFiniteMetric(r.solving_time_seconds ?? r.time_s, 1)}</td>`;
                        compHtml += `<td style="text-align:center;padding:4px 8px;">${isPareto ? '&#9989;' : '-'}</td></tr>`;
                    });
                    compHtml += `</tbody></table>`;
                }
                if (tradeOff && tradeOff.has_trade_off) {
                    compHtml += `<div style="margin-top:8px;padding:8px;background:rgba(255,171,0,0.05);border-radius:6px;font-size:12px;color:var(--warning);">`;
                    compHtml += `<strong>多目标权衡:</strong> ${escapeHtml(tradeOff.trade_off_message || '')}</div>`;
                }
                comparisonContent.innerHTML = compHtml;
            }
        }

        // 时刻表对比 + 运行图
        const hasOptSchedule = data.optimized_schedule && Object.keys(data.optimized_schedule).length > 0;
        const hasOrigSchedule = data.original_schedule && Object.keys(data.original_schedule).length > 0;
        document.getElementById('scheduleTitle').textContent = '优化后时刻表';
        document.getElementById('scheduleSection').style.display = hasOptSchedule ? 'block' : 'none';
        document.getElementById('diagramSection').style.display = hasOptSchedule && hasOrigSchedule ? 'block' : 'none';
        if (hasOptSchedule && hasOrigSchedule) {
            displayScheduleComparison(data.original_schedule, data.optimized_schedule);
            generateDiagram(data.original_schedule, data.optimized_schedule);
        } else if (hasOptSchedule) {
            displayScheduleTable(data.optimized_schedule);
        }

        // 更新线路运行态势
        if (hasOptSchedule) {
            updateLineMapFromSchedule(data.optimized_schedule, data.original_schedule);
        }
    } catch (error) {
        console.error('显示结果失败:', error);
    }
}

function displayQueryResult(data) {
    try {
        clearOperationalMetrics();
        expandResultDetails();
        // 清空调度指标
        document.getElementById('metricTotalDelay').textContent = '-';
        document.getElementById('metricMaxDelay').textContent = '-';
        document.getElementById('metricAvgDelay').textContent = '-';
        document.getElementById('metricOnTime').textContent = '-';
        document.getElementById('metricGrade').textContent = '-';
        document.getElementById('metricAffected').textContent = '-';
        document.getElementById('metricTerminalOnTime').textContent = '-';
        document.getElementById('metricRecoveryRate').textContent = '-';
        document.getElementById('metricStationPressure').textContent = '-';
    document.getElementById('metricStationPressure').title = '';
    if (document.getElementById('metricPopulation')) document.getElementById('metricPopulation').textContent = '等待本次方案 · 统计范围待确认';
        ['mb-total','mb-max','mb-avg'].forEach(id => {
            const el = document.getElementById(id);
            if (el) el.className = 'metric-box';
        });
        document.getElementById('riskWarnings').innerHTML = '<div class="risk-empty">本次查询未进行调度风险评估</div>';

        // 显示查询结果
        const detailSection = document.getElementById('detailSection');
        if (detailSection) detailSection.classList.add('visible');

        const naturalPlanSection = document.getElementById('naturalPlanSection');
        const naturalPlanContent = document.getElementById('naturalPlanContent');
        if (naturalPlanSection && naturalPlanContent) {
            naturalPlanSection.style.display = 'block';
            const queryTypeLabel = {
                timetable: '列车时刻表查询',
                status: '列车状态查询',
                station_load: '车站负荷查询'
            }[data.query_type] || '信息查询';
            naturalPlanSection.querySelector('.info-card-title').textContent = '查询结果';
            naturalPlanContent.innerHTML = `<div style="margin-bottom:8px;font-size:13px;color:#00d4ff;font-weight:600;">&#128270; ${escapeHtml(queryTypeLabel)}</div><div style="line-height:1.7;">${escapeHtml(data.content || '').replace(/\n/g, '<br>')}</div>`;
        }

        // 隐藏操作指南
        const opsGuideSection = document.getElementById('opsGuideSection');
        if (opsGuideSection) opsGuideSection.style.display = 'none';

        // 如果有原始数据，尝试展示为表格
        const raw = data.raw_data || {};
        let tableHtml = '';
        if (raw.stops && Array.isArray(raw.stops) && raw.stops.length > 0) {
            // 列车时刻表
            tableHtml = '<table class="data-table"><thead><tr><th>车站</th><th>到达</th><th>发车</th><th>停站标记</th></tr></thead><tbody>';
            for (const stop of raw.stops) {
                const stopMark = stop.is_stopped === true ? '是' : stop.is_stopped === false ? '否' : '待确认';
                tableHtml += `<tr><td>${escapeHtml(stop.station_name || stop.station_code || '-')}</td><td style="text-align:center;">${escapeHtml(stop.arrival_time || '-')}</td><td style="text-align:center;">${escapeHtml(stop.departure_time || '-')}</td><td style="text-align:center;">${stopMark}</td></tr>`;
            }
            tableHtml += '</tbody></table>';
        } else if (raw.trains && Array.isArray(raw.trains) && raw.trains.length > 0) {
            // 车站时刻表
            const total = Number.isFinite(raw.total_trains) ? raw.total_trains : raw.trains.length;
            tableHtml = `<p>运行图共${escapeHtml(String(total))}列；当前返回${raw.trains.length}列。</p><table class="data-table"><thead><tr><th>车次</th><th>到达</th><th>发车</th><th>停站标记</th></tr></thead><tbody>`;
            for (const t of raw.trains) {
                const stopMark = t.is_stopped === true ? '是' : t.is_stopped === false ? '否' : '待确认';
                tableHtml += `<tr><td>${escapeHtml(t.train_id || '-')}</td><td style="text-align:center;">${escapeHtml(t.arrival_time || '-')}</td><td style="text-align:center;">${escapeHtml(t.departure_time || '-')}</td><td style="text-align:center;">${stopMark}</td></tr>`;
            }
            tableHtml += '</tbody></table>';
        }
        document.getElementById('scheduleTable').innerHTML = tableHtml || '<p style="color:#5a6a7f;text-align:center;padding:20px;">无结构化数据</p>';
        document.getElementById('scheduleTitle').textContent = '查询时刻表';
        document.getElementById('scheduleSection').style.display = tableHtml ? 'block' : 'none';

        // 隐藏运行图
        const diagramContainer = document.getElementById('diagramContainer');
        if (activeTimetableWorkspace) { activeTimetableWorkspace.destroy(); activeTimetableWorkspace = null; }
        if (diagramContainer) diagramContainer.innerHTML = '';

    } catch (error) {
        console.error('显示查询结果失败:', error);
    }
}

function displayChatResult(data) {
    try {
        clearOperationalMetrics();
        expandResultDetails();
        // 清空调度指标
        document.getElementById('metricTotalDelay').textContent = '-';
        document.getElementById('metricMaxDelay').textContent = '-';
        document.getElementById('metricAvgDelay').textContent = '-';
        document.getElementById('metricOnTime').textContent = '-';
        document.getElementById('metricGrade').textContent = '-';
        document.getElementById('metricAffected').textContent = '-';
        document.getElementById('metricTerminalOnTime').textContent = '-';
        document.getElementById('metricRecoveryRate').textContent = '-';
        document.getElementById('metricStationPressure').textContent = '-';
    document.getElementById('metricStationPressure').title = '';
    if (document.getElementById('metricPopulation')) document.getElementById('metricPopulation').textContent = '等待本次方案 · 统计范围待确认';
        ['mb-total','mb-max','mb-avg'].forEach(id => {
            const el = document.getElementById(id);
            if (el) el.className = 'metric-box';
        });
        document.getElementById('riskWarnings').innerHTML = '<div class="risk-empty">本次问答未进行调度风险评估</div>';

        // 显示回答
        const detailSection = document.getElementById('detailSection');
        if (detailSection) detailSection.classList.add('visible');

        const naturalPlanSection = document.getElementById('naturalPlanSection');
        const naturalPlanContent = document.getElementById('naturalPlanContent');
        const displayText = data.content || data.chat_message || '';
        if (naturalPlanSection && naturalPlanContent) {
            naturalPlanSection.style.display = 'block';
            naturalPlanSection.querySelector('.info-card-title').textContent = '回答与说明';
            naturalPlanContent.innerHTML = `<div style="line-height:1.7;">${escapeHtml(displayText).replace(/\n/g, '<br>')}</div>`;
        }

        const opsGuideSection = document.getElementById('opsGuideSection');
        if (opsGuideSection) opsGuideSection.style.display = 'none';
        document.getElementById('scheduleTable').innerHTML = '';
        const diagramContainer = document.getElementById('diagramContainer');
        if (activeTimetableWorkspace) { activeTimetableWorkspace.destroy(); activeTimetableWorkspace = null; }
        if (diagramContainer) diagramContainer.innerHTML = '';

    } catch (error) {
        console.error('显示聊天结果失败:', error);
    }
}

function expandResultDetails() {
    document.getElementById('detailSection').classList.add('visible');
    document.getElementById('detailContent').classList.add('open');
    document.getElementById('detailToggle').classList.add('open');
    document.getElementById('detailArrow').innerHTML = '&#9650;';
}

function displayScheduleTable(schedule) {
    let tableHtml = '<table class="data-table"><thead><tr><th>车次</th><th>车站</th><th>到达</th><th>发车</th><th>延误</th></tr></thead><tbody>';
    for (const [trainId, stops] of Object.entries(schedule)) {
        if (Array.isArray(stops)) {
            for (const stop of stops) {
                const delay = stop.delay_seconds || 0;
                const delayClass = delay > 0 ? 'delay-red' : 'delay-green';
                const delayText = delay > 0 ? `+${Math.round(delay/60)}分` : '准点';
                tableHtml += `<tr class="${delay > 0 ? 'highlight-row' : ''}"><td>${escapeHtml(trainId)}</td><td>${escapeHtml(stop.station_name || stop.station_code)}</td><td style="text-align:center;">${escapeHtml(stop.arrival_time || '-')}</td><td style="text-align:center;">${escapeHtml(stop.departure_time || '-')}</td><td style="text-align:center;" class="${delayClass}">${delayText}</td></tr>`;
            }
        }
    }
    tableHtml += '</tbody></table>';
    document.getElementById('scheduleTable').innerHTML = tableHtml;
}

function displayScheduleComparison(originalSchedule, optimizedSchedule) {
    let tableHtml = '<table class="data-table"><thead><tr><th>车次</th><th>车站</th><th>原计划到达</th><th>优化后到达</th><th>原计划发车</th><th>优化后发车</th><th>变化</th></tr></thead><tbody>';
    let shownTrains = 0;
    const maxTrains = 10;

    for (const [trainId, optStops] of Object.entries(optimizedSchedule)) {
        if (shownTrains >= maxTrains) break;
        const origStops = originalSchedule[trainId] || [];
        // 构建原始时刻表的 station_code → stop 索引
        const origByStation = {};
        for (const os of origStops) {
            origByStation[os.station_code] = os;
        }
        let hasChange = false;
        let rows = '';

        for (const opt of optStops) {
            // 【专家修复】使用 station_code 匹配，而非 index 匹配
            // 优化后的 stops 可能是原始 stops 的子集（如 Snapshot 裁剪后仅含受影响站点）
            const orig = origByStation[opt.station_code] || {};
            const optDelay = opt.delay_seconds || 0;
            const origArr = orig.arrival_time || opt.arrival_time || '-';
            const origDep = orig.departure_time || opt.departure_time || '-';
            const optArr = opt.arrival_time || '-';
            const optDep = opt.departure_time || '-';

            if (optDelay > 0) {
                hasChange = true;
                const changeText = `延误+${Math.round(optDelay/60)}分`;
                rows += `<tr class="highlight-row"><td>${escapeHtml(trainId)}</td><td>${escapeHtml(opt.station_name || opt.station_code)}</td><td style="text-align:center;">${escapeHtml(origArr)}</td><td style="text-align:center;" class="delay-red">${escapeHtml(optArr)}</td><td style="text-align:center;">${escapeHtml(origDep)}</td><td style="text-align:center;" class="delay-red">${escapeHtml(optDep)}</td><td style="text-align:center;" class="delay-red">${changeText}</td></tr>`;
            }
        }

        if (hasChange) {
            tableHtml += rows;
            shownTrains++;
        }
    }

    if (shownTrains === 0) {
        tableHtml += '<tr><td colspan="7" style="text-align:center;color:#5a6a7f;padding:24px;">所有列车均准点运行，无调整</td></tr>';
    }
    tableHtml += '</tbody></table>';
    if (shownTrains >= maxTrains) {
        tableHtml += '<p style="color:#5a6a7f;font-size:12px;text-align:center;margin-top:10px;">仅展示前10列有变化的列车</p>';
    }
    document.getElementById('scheduleTable').innerHTML = tableHtml;
}

async function generateDiagram(originalSchedule, optimizedSchedule) {
    const container = document.getElementById('diagramContainer');
    if (!container) return;
    if (activeTimetableWorkspace) { activeTimetableWorkspace.destroy(); activeTimetableWorkspace = null; }
    if (diagramRequestController) diagramRequestController.abort();
    const ticket = ++diagramRequestId;
    const controller = new AbortController();
    diagramRequestController = controller;
    let timedOut = false;
    const timer = setTimeout(() => { timedOut = true; controller.abort(); }, 60000);
    container.textContent = '正在生成运行图对比，请稍候...';
    try {
        const response = await fetch('/api/diagram', {
            method: 'POST', signal: controller.signal,
            headers: {'Content-Type': 'application/json'},
            body: JSON.stringify({original_schedule: originalSchedule, optimized_schedule: optimizedSchedule, render_image: false})
        });
        const data = await response.json();
        if (ticket !== diagramRequestId) return;
        if (!response.ok || !data.success) throw new Error(data.message || '运行图未生成');
        if (!window.KARailTimetable || !data.diagram_view || data.diagram_view.contract_version !== 'karail.timetable-view.v1') {
            throw new Error('运行图交互组件或数据契约不可用');
        }
        activeTimetableWorkspace = window.KARailTimetable.mount(container, data.diagram_view);
    } catch (error) {
        if (ticket !== diagramRequestId) return;
        const message = document.createElement('p');
        message.textContent = timedOut ? '运行图请求等待超过60秒，可单独重试，已完成的调度结果保留。' : '运行图生成失败，可单独重试，已完成的调度结果保留。';
        const retry = document.createElement('button');
        retry.className = 'btn btn-secondary';
        retry.textContent = '重新生成运行图';
        retry.addEventListener('click', () => generateDiagram(originalSchedule, optimizedSchedule));
        container.replaceChildren(message, retry);
        console.error('运行图生成异常:', error);
    } finally {
        clearTimeout(timer);
        if (ticket === diagramRequestId) diagramRequestController = null;
    }
}

function toggleDetail() {
    const content = document.getElementById('detailContent');
    const toggle = document.getElementById('detailToggle');
    const arrow = document.getElementById('detailArrow');
    if (!content.classList.contains('open')) {
        content.classList.add('open');
        toggle.classList.add('open');
        arrow.innerHTML = '&#9650;';
    } else {
        content.classList.remove('open');
        toggle.classList.remove('open');
        arrow.innerHTML = '&#9660;';
    }
}

function escapeHtml(text) {
    const div = document.createElement('div');
    div.textContent = text;
    return div.innerHTML;
}

function formatFiniteMetric(value, digits = null) {
    if (typeof value !== 'number' || !Number.isFinite(value)) return '待确认';
    return digits === null ? String(value) : value.toFixed(digits);
}

function updateClock() {
    const now = new Date();
    const timeStr = now.toLocaleTimeString('zh-CN', { hour12: false });
    const clock = document.getElementById('liveClock');
    if (clock) clock.textContent = timeStr;
}
// ==================== 后端状态检测 ====================
// 兼容性工具：创建带超时的 AbortSignal（回退到 AbortController + setTimeout）
function createTimeoutSignal(ms) {
    if (typeof AbortSignal !== 'undefined' && typeof AbortSignal.timeout === 'function') {
        try { return AbortSignal.timeout(ms); } catch (e) { /* fall through */ }
    }
    var controller = new AbortController();
    setTimeout(function() { try { controller.abort(); } catch (e) {} }, ms);
    return controller.signal;
}

async function checkServerStatus() {
    var dot = document.getElementById('statusDot');
    var text = document.getElementById('statusText');
    if (!dot || !text) return;
    try {
        var resp = await fetch('/api/health', { method: 'GET', signal: createTimeoutSignal(3000) });
        if (resp.ok) {
            dot.className = 'dot dot-online';
            text.textContent = '服务正常';
        } else {
            dot.className = 'dot dot-offline';
            text.textContent = '服务异常';
        }
    } catch (e) {
        dot.className = 'dot dot-warn';
        text.textContent = '连接中...';
    }
}
// 定期健康检查 — DOM-ready安全
if (!window.KARailHealthChecksManaged) {
setInterval(function() { try { checkServerStatus(); } catch(e) {} }, 15000);
if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', function() { try { checkServerStatus(); } catch(e) {} });
} else {
    try { checkServerStatus(); } catch(e) {}
}
}

// One data owner for the map, summary and table. Positions are timetable estimates.
const LINE_STATIONS = [
    ['BJX','北京西','hub'],['DJK','杜家坎','junction'],['ZBD','涿州东','normal'],
    ['GBD','高碑店东','normal'],['XSD','徐水东','normal'],['BDD','保定东','major'],
    ['DZD','定州东','normal'],['ZDJ','正定机场','normal'],['SJP','石家庄','hub'],
    ['GYX','高邑西','normal'],['XTD','邢台东','normal'],['HDD','邯郸东','major'],['AYD','安阳东','normal']
].map(([code,name,type],index) => ({code,name,type,x:65 + index * 92.5}));
let currentLineTrains = [];
let currentLineCatalog = [];
let lineCatalogAvailable = false;
let lineListScope = 'all';
let lineStatusTimer = null;
let lineRequest = null;
let lineReferenceTime = '';
let lineHasSnapshot = false;
let lineSelectedTrain = null;
let lineSnapshotStale = false;

function getStationX(code) {
    const station = LINE_STATIONS.find(item => item.code === code);
    return station ? station.x : null;
}

function linePlanDelay(trainId) {
    const value = window._optDelayMap && window._optDelayMap[trainId];
    return typeof value === 'number' && Number.isFinite(value) && value >= 0 ? value : null;
}

function getTrainColor(delayMinutes, status) {
    if (delayMinutes > 10) return '#b93e49';
    if (delayMinutes > 0) return '#a56b12';
    return status === 'stopped' ? '#1859a1' : '#168466';
}

function computeTrainX(train) {
    if (train.status === 'stopped') return getStationX(train.station_code);
    if (train.status !== 'running') return null;
    const from = getStationX(train.from_station), to = getStationX(train.to_station);
    if (from === null || to === null || typeof train.progress !== 'number' || !Number.isFinite(train.progress)) return null;
    return from + (to - from) * Math.max(0, Math.min(1, train.progress));
}

function linePositionText(train) {
    if (train.status === 'pending') return '计划未进入区段';
    if (train.status === 'completed') return '计划已离开区段';
    if (train.status === 'unknown') return '计划位置暂未定义';
    return train.status === 'stopped' ? (train.station_name || train.station_code || '位置缺测')
        : `${train.from_name || train.from_station || '—'} → ${train.to_name || train.to_station || '—'}`;
}

function lineDelayText(trainId) {
    const value = linePlanDelay(trainId);
    return value === null ? '未提供' : `${Number(value.toFixed(2))} 分`;
}

function lineAttribute(value) {
    return escapeHtml(value).replace(/"/g, '&quot;').replace(/'/g, '&#39;');
}

function lineSvg(tag, attributes, text) {
    const node = document.createElementNS('http://www.w3.org/2000/svg', tag);
    for (const [key,value] of Object.entries(attributes || {})) node.setAttribute(key, value);
    if (text !== undefined) node.textContent = text;
    return node;
}

function renderTrainMarkers(trains) {
    const group = document.getElementById('trainMarkers');
    const infrastructure = document.getElementById('lineInfrastructure');
    const svg = document.getElementById('lineMapSvg');
    if (!group || !infrastructure || !svg) return;
    group.replaceChildren(); infrastructure.replaceChildren();
    const items = trains.map(train => ({train,x:computeTrainX(train)})).filter(item => item.x !== null)
        .sort((a,b) => a.x - b.x || a.train.train_id.localeCompare(b.train.train_id));
    const laneEnds = [];
    // Add a lane instead of dropping a train or overwriting a colliding label.
    for (const item of items) {
        item.width = Math.max(70, item.train.train_id.length * 9 + 22);
        const left = Math.max(8, Math.min(1232 - item.width, item.x - item.width / 2));
        let lane = laneEnds.findIndex(end => end + 12 <= left);
        if (lane < 0) lane = laneEnds.length;
        laneEnds[lane] = left + item.width;
        Object.assign(item, {left,lane,y:42 + lane * 34});
    }
    const railY = Math.max(135, 85 + laneEnds.length * 34), height = railY + 75;
    svg.setAttribute('viewBox', `0 0 1240 ${height}`);
    // Let the viewBox aspect ratio scale with the full panel width.
    svg.style.height = 'auto';
    infrastructure.appendChild(lineSvg('text',{x:20,y:20,'font-size':11},'北京西 → 安阳东 · 计划位置'));
    infrastructure.appendChild(lineSvg('line',{x1:65,y1:railY,x2:1175,y2:railY,stroke:'#c7d7e5','stroke-width':7,'stroke-linecap':'round'}));
    infrastructure.appendChild(lineSvg('line',{x1:65,y1:railY,x2:1175,y2:railY,stroke:'#2684ab','stroke-width':2}));
    for (const station of LINE_STATIONS) {
        infrastructure.appendChild(lineSvg('circle',{cx:station.x,cy:railY,r:station.type==='hub'?7:5,fill:station.type==='junction'?'#a56b12':'#fff',stroke:'#2684ab','stroke-width':2}));
        infrastructure.appendChild(lineSvg('text',{x:station.x,y:railY+27,'text-anchor':'middle','font-size':12,'font-weight':600},station.name));
        infrastructure.appendChild(lineSvg('text',{x:station.x,y:railY+44,'text-anchor':'middle','font-size':10},station.code));
    }
    for (const item of items) {
        const {train,x,left,y,width} = item;
        const color = getTrainColor(linePlanDelay(train.train_id),train.status);
        group.appendChild(lineSvg('line',{x1:x,y1:y+22,x2:x,y2:railY-8,stroke:color,'stroke-width':1,'stroke-dasharray':'3 4',opacity:.35}));
        const marker = lineSvg('g',{transform:`translate(${left},${y})`,role:'button',tabindex:0,
            'aria-label':`${train.train_id}，${linePositionText(train)}，方案最大延误${lineDelayText(train.train_id)}`,
            'data-train-id':train.train_id,'aria-pressed':String(train.train_id===lineSelectedTrain),class:'line-train-marker'});
        marker.appendChild(lineSvg('rect',{width,height:24,rx:5,fill:color,stroke:train.train_id===lineSelectedTrain?'#122c46':color,'stroke-width':train.train_id===lineSelectedTrain?3:1}));
        marker.appendChild(lineSvg('text',{x:width/2,y:16,'text-anchor':'middle','font-size':12,'font-weight':600},train.train_id));
        marker.appendChild(lineSvg('title',{},`${train.train_id} · ${linePositionText(train)} · 方案最大延误 ${lineDelayText(train.train_id)}`));
        marker.addEventListener('click',() => selectLineTrain(train.train_id));
        marker.addEventListener('keydown',event => {
            if (event.key==='Enter'||event.key===' ') {event.preventDefault(); selectLineTrain(train.train_id);}
        });
        group.appendChild(marker);
    }
    document.getElementById('lineMapCoverage').textContent = `图示 ${items.length} / ${trains.length} 列 · 全部在途列车`;
}

function lineVisibleTrains() {
    const query = document.getElementById('lineTrainSearch').value.trim().toLowerCase();
    const filter = document.getElementById('lineTrainFilter').value;
    const population = lineListScope === 'all' ? currentLineCatalog : currentLineTrains;
    return population.filter(train => {
        const matches = filter==='all' || train.status===filter || (filter==='delayed' && linePlanDelay(train.train_id)>0);
        return matches && (!query || [train.train_id,linePositionText(train),train.from_station,train.to_station,train.station_code,train.entry_station,train.exit_station,train.entry_station_code,train.exit_station_code]
            .some(value => String(value || '').toLowerCase().includes(query)));
    }).sort((a,b) => (linePlanDelay(b.train_id)||0)-(linePlanDelay(a.train_id)||0) || a.train_id.localeCompare(b.train_id,undefined,{numeric:true}));
}

function renderLineTrainTable() {
    const rows = document.getElementById('lineTrainRows');
    if (!rows) return;
    const visible = lineVisibleTrains();
    const population = lineListScope === 'all' ? currentLineCatalog : currentLineTrains;
    document.getElementById('lineListCount').textContent = `显示 ${visible.length} / ${population.length} 列 · ${lineListScope==='all'?'全天运行图':'在途列车'}`;
    rows.innerHTML = visible.map(train => {
        const selected = train.train_id===lineSelectedTrain;
        const status = {stopped:'站点停靠',running:'区间运行',pending:'计划未进入',completed:'计划已离开',unknown:'位置未定义'}[train.status];
        const event = train.next_event_time ? `${train.next_event_station || ''} ${train.next_event_kind==='departure'?'出发':train.next_event_kind==='entry'?'进入':'到达'} ${train.next_event_time}`:train.status==='completed'?`计划离开 ${train.exit_time || '未提供'}`:'未提供';
        return `<tr class="${selected?'line-selected-row':''}"><td><button type="button" class="line-train-select" data-select-train="${lineAttribute(train.train_id)}" aria-pressed="${selected}">${escapeHtml(train.train_id)}</button><small>${escapeHtml(train.train_type || '车型未提供')}</small></td>`
            + `<td><span class="line-state ${train.status==='stopped'?'is-stopped':train.status==='running'?'is-running':'is-planned'}">${status}</span></td><td>${escapeHtml(linePositionText(train))}<small>${escapeHtml(train.entry_station&&train.exit_station?`${train.entry_station} → ${train.exit_station} · ${train.modelled_stop_count}节点`:'')}</small></td>`
            + `<td>${escapeHtml(event)}</td><td class="${linePlanDelay(train.train_id)>0?'line-delay-positive':''}">${escapeHtml(lineDelayText(train.train_id))}</td>`
            + `<td><button type="button" class="line-query-button" data-query-train="${lineAttribute(train.train_id)}">查看时刻</button></td></tr>`;
    }).join('') || `<tr><td colspan="6" class="line-table-empty">${population.length?'没有符合筛选条件的列车，请调整搜索或状态。':lineListScope==='all'&&!lineCatalogAvailable?'全天目录未提供，请切换在途视图或刷新。':'当前参考时刻无在途列车。'}</td></tr>`;
}

function renderLineTrainDetail() {
    const container = document.getElementById('lineTrainDetail');
    const train = [...currentLineCatalog,...currentLineTrains].find(item => item.train_id===lineSelectedTrain);
    if (!train) {container.textContent = '选择图中车次或下方列表，查看计划信息。';return;}
    const event = train.next_event_time ? `${train.next_event_station} ${train.next_event_kind==='departure'?'出发':train.next_event_kind==='entry'?'进入':'到达'} ${train.next_event_time}` : train.status==='completed'?`计划离开 ${train.exit_time || '未提供'}`:'未提供';
    container.innerHTML = `<div class="line-selected-identity"><strong>${escapeHtml(train.train_id)}</strong><span>${escapeHtml(train.train_type || '车型未提供')}</span></div>`
        + `<div><small>计划位置</small><span>${escapeHtml(linePositionText(train))}</span></div>`
        + `<div><small>下一计划事件</small><span>${escapeHtml(event)}</span></div>`
        + `<div><small>方案最大出发延误</small><span>${escapeHtml(lineDelayText(train.train_id))}</span></div>`
        + `<button type="button" class="line-query-button" data-query-train="${lineAttribute(train.train_id)}">查看完整时刻</button>`;
}

function selectLineTrain(trainId) {
    if (![...currentLineCatalog,...currentLineTrains].some(train => train.train_id===trainId)) return;
    const restoreFocus = document.activeElement?.dataset?.selectTrain === trainId;
    lineSelectedTrain = trainId;
    document.querySelectorAll('.line-train-marker').forEach(marker => {
        const selected = marker.dataset.trainId===trainId;
        marker.setAttribute('aria-pressed',String(selected));
        const rect = marker.querySelector('rect');rect.setAttribute('stroke',selected?'#122c46':rect.getAttribute('fill'));rect.setAttribute('stroke-width',selected?3:1);
    });
    renderLineTrainTable();renderLineTrainDetail();
    if (restoreFocus) restoreLineTrainFocus(trainId, '.line-train-select', 'selectTrain');
}

function restoreLineTrainFocus(trainId, selector, dataKey) {
    if (!trainId) return;
    Array.from(document.querySelectorAll(selector)).find(node => node.dataset[dataKey] === trainId)?.focus({preventScroll:true});
}

function queryLineTrain(trainId) {
    if (isProcessing) {showToast('当前正在处理请求，请先完成或停止当前任务。','warning');return;}
    const input = document.getElementById('chatInput');
    if (input.value.trim()) {showToast('输入区已有内容，请先保留或清空，再选择列车查询。','warning');return;}
    input.value = `查询${trainId}列车的运行时刻`;
    input.dispatchEvent(new Event('input',{bubbles:true}));
    input.scrollIntoView({behavior:'smooth',block:'center'});input.focus({preventScroll:true});
    showToast('已填入查询，请确认后发送。','info');
}

function renderLineOverview() {
    if (!lineHasSnapshot) return;
    const focusedTrain = document.activeElement?.dataset?.selectTrain;
    const focusedMarker = document.activeElement?.dataset?.trainId;
    document.getElementById('lineCatalogCount').textContent=lineCatalogAvailable?currentLineCatalog.length:'未提供';
    document.getElementById('lineActiveScopeCount').textContent=currentLineTrains.length;
    document.getElementById('activeTrainCount').textContent=currentLineTrains.length;
    document.getElementById('lineRunningCount').textContent=currentLineTrains.filter(train=>train.status==='running').length;
    document.getElementById('lineStoppedCount').textContent=currentLineTrains.filter(train=>train.status==='stopped').length;
    const covered = currentLineTrains.filter(train=>linePlanDelay(train.train_id)!==null).length;
    document.getElementById('lineDelayedCount').title=`方案指标覆盖当前在途列车 ${covered} / ${currentLineTrains.length} 列`;
    document.getElementById('lineDelayedCount').textContent=covered
        ? currentLineTrains.filter(train=>linePlanDelay(train.train_id)>0).length : '—';
    renderTrainMarkers(currentLineTrains);renderLineTrainTable();renderLineTrainDetail();
    restoreLineTrainFocus(focusedTrain, '.line-train-select', 'selectTrain');
    restoreLineTrainFocus(focusedMarker, '.line-train-marker', 'trainId');
}

async function loadLineStatus() {
    if (lineRequest) return lineRequest;
    const button=document.getElementById('lineRefreshBtn'), status=document.getElementById('lineMapStatus');
    if (button) button.disabled=true;
    lineRequest=(async()=>{
        try {
            const now=new Date(), time=`${String(now.getHours()).padStart(2,'0')}:${String(now.getMinutes()).padStart(2,'0')}`;
            const response=await fetch(window.APP_ROOT+'api/line_status?time='+time,{signal:createTimeoutSignal(10000)});
            if (!response.ok) throw new Error('HTTP '+response.status);
            const data=await response.json();
            if (!data || data.success!==true || !Array.isArray(data.trains) || data.trains.some(train=>!train || typeof train.train_id!=='string' || !['running','stopped'].includes(train.status))) throw new Error('运行图快照格式无效');
            currentLineTrains=data.trains;lineReferenceTime=data.reference_time;lineHasSnapshot=true;lineSnapshotStale=false;
            lineCatalogAvailable=Array.isArray(data.timetable_trains) && data.timetable_trains.every(train=>train && typeof train.train_id==='string' && ['running','stopped','pending','completed','unknown'].includes(train.status));
            currentLineCatalog=lineCatalogAvailable?data.timetable_trains:[];
            if (![...currentLineCatalog,...currentLineTrains].some(train=>train.train_id===lineSelectedTrain)) lineSelectedTrain=null;
            renderLineOverview();
            status.textContent=`参考时刻 ${lineReferenceTime} · 每30秒刷新 · 位置为计划时刻插值；方案最大延误独立展示，不表示当前位置实测晚点。`;
            status.classList.remove('is-stale');
            document.getElementById('lineSnapshotTag').textContent='运行图快照 · '+lineReferenceTime;
        } catch (error) {
            lineSnapshotStale=true;
            document.getElementById('lineSnapshotTag').textContent=lineHasSnapshot?'旧快照 · '+lineReferenceTime:'快照暂不可用';
            status.textContent=lineHasSnapshot ? `刷新失败，当前保留 ${lineReferenceTime} 的旧快照；可点击刷新重试。` : '快照暂不可用，请点击刷新重试。';
            status.classList.add('is-stale');
            if (!lineHasSnapshot) document.getElementById('lineTrainRows').innerHTML='<tr><td colspan="6" class="line-table-empty">快照暂不可用，尚无列车数据。</td></tr>';
        } finally {if(button) button.disabled=false;}
    })();
    try {await lineRequest;} finally {lineRequest=null;}
}

function updateLineMapFromSchedule(optimizedSchedule, originalSchedule) {
    if (!optimizedSchedule) return;
    const delayMap={};
    for (const [trainId,stops] of Object.entries(optimizedSchedule)) {
        if (!Array.isArray(stops)) continue;
        const values=stops.map(stop=>stop.delay_seconds).filter(value=>typeof value==='number' && Number.isFinite(value) && value>=0);
        if (values.length) delayMap[trainId]=Math.max(...values)/60;
    }
    window._optDelayMap=delayMap;renderLineOverview();
}

function startLineStatusPolling() {
    window._refreshLineMap=renderLineOverview;
    document.getElementById('lineRefreshBtn').addEventListener('click',loadLineStatus);
    document.getElementById('lineTrainSearch').addEventListener('input',renderLineTrainTable);
    document.getElementById('lineTrainFilter').addEventListener('change',renderLineTrainTable);
    document.querySelector('.line-overview').addEventListener('click',event=>{
        const select=event.target.closest('[data-select-train]'),query=event.target.closest('[data-query-train]');
        if(select) selectLineTrain(select.dataset.selectTrain);
        if(query) queryLineTrain(query.dataset.queryTrain);
    });
    for (const [id,scope] of [['lineScopeAll','all'],['lineScopeActive','active']]) {
        document.getElementById(id).addEventListener('click',()=>{
            lineListScope=scope;
            document.getElementById('lineScopeAll').setAttribute('aria-pressed',String(scope==='all'));
            document.getElementById('lineScopeActive').setAttribute('aria-pressed',String(scope==='active'));
            renderLineTrainTable();
        });
    }
    loadLineStatus();
    if(lineStatusTimer) clearInterval(lineStatusTimer);
    lineStatusTimer=setInterval(loadLineStatus,30000);
}

// ==================== 页面初始化 ====================
(function() {
    function initApp() {
        try {
            document.getElementById('chatMessages').addEventListener('scroll', function() {
                chatFollowLatest = this.scrollHeight - this.scrollTop - this.clientHeight < 40;
                document.getElementById('chatLatestBtn').hidden = chatFollowLatest;
            });
            document.getElementById('chatReadingDialog').addEventListener('cancel', function(e) {
                e.preventDefault();
                toggleChatReading(false);
            });
            // 输入框事件绑定
            var input = document.getElementById('chatInput');
            if (input) {
                input.addEventListener('input', function() {
                    const counter = document.querySelector('.char-count');
                    counter.textContent = `${this.value.length} / ${this.maxLength}`;
                    counter.hidden = !this.value;
                    document.getElementById('restoreBtn').hidden = isProcessing || !!this.value || !lastSubmittedPrompt;
                    this.style.height = 'auto';
                    this.style.height = Math.min(this.scrollHeight, 120) + 'px';
                });
                input.addEventListener('keydown', function(e) {
                    if (e.key === 'Enter' && !e.shiftKey && !e.isComposing) {
                        e.preventDefault();
                        sendChat();
                    }
                });
            }

            // index.html also runs while the main script is loading.
            if (!window.KARailClockManaged) {
                updateClock();
                setInterval(updateClock, 1000);
            }

            // 线路地图、摘要及明细使用统一快照。
            startLineStatusPolling();

            // 服务器健康检查
            if (!window.KARailHealthChecksManaged) checkServerStatus();
            conversationReady = initializeConversations();

            // 滚动时域初始化
            try { rhRefreshState(); }
            catch (e) { console.warn('滚动时域加载失败:', e.message); }

        } catch (initErr) {
            console.error('初始化异常:', initErr.message);
        }
    }

    if (document.readyState === 'loading') {
        document.addEventListener('DOMContentLoaded', initApp);
    } else {
        initApp();
    }
})();

// ==================== 本机历史与用户纠正 ====================
async function conversationApi(path, options = {}) {
    const readOnly = (options.method || 'GET').toUpperCase() === 'GET';
    const attempts = readOnly ? 3 : 1;
    for (let attempt = 0; attempt < attempts; attempt++) {
        let response;
        try {
            response = await fetch(path, {cache:'no-store', ...options,
                headers: {'Content-Type':'application/json', ...(options.headers || {})},
                signal: options.signal || createTimeoutSignal(15000)});
        } catch (error) {
            // 创建、删除、停止与纠正均不重放，避免网络响应丢失时重复修改。
            if (attempt + 1 === attempts || options.signal?.aborted) {
                throw new Error(readOnly ? '暂时无法读取会话，请检查连接后重试。' : '会话操作响应未收到，请先重新读取历史确认结果。');
            }
            await new Promise(resolve => setTimeout(resolve, 250 * (attempt + 1)));
            continue;
        }
        let data;
        try { data = await response.json(); }
        catch (_) { throw new Error('会话服务返回了无法解析的响应，请查看服务日志。'); }
        if (!response.ok || data.success !== true) throw new Error(data.message || '会话请求失败');
        return data;
    }
}

function rememberConversationId(value) {
    try { if (value) localStorage.setItem('rail_current_conversation', value);
          else localStorage.removeItem('rail_current_conversation'); }
    catch (_) { /* 历史仍在服务端；仅不记浏览器当前选择。 */ }
}

async function refreshConversationList() {
    const generation = ++conversationListGeneration;
    const data = await conversationApi('/api/conversations');
    if (generation !== conversationListGeneration) return;
    if (!Array.isArray(data.conversations)) throw new Error('历史列表响应格式无效');
    savedConversations = data.conversations;
    const current = savedConversations.find(row => row.id === chatSessionId);
    if (current) document.getElementById('conversationTitle').textContent = current.title;
    renderConversationList();
}

function renderConversationList() {
    const list = document.getElementById('conversationList');
    if (!list) return;
    list.replaceChildren();
    const query = (document.getElementById('historySearch').value || '').trim().toLowerCase();
    const rows = savedConversations.filter(row => row.title.toLowerCase().includes(query));
    rows.forEach(row => {
        const button = document.createElement('button');
        button.className = 'conversation-item' + (row.id === chatSessionId ? ' selected' : '');
        button.setAttribute('aria-current', row.id === chatSessionId ? 'true' : 'false');
        const title = document.createElement('strong');
        title.textContent = row.title;
        const timestamp = document.createElement('small');
        timestamp.textContent = new Date(row.updated * 1000).toLocaleString('zh-CN',
            {month:'2-digit',day:'2-digit',hour:'2-digit',minute:'2-digit'});
        button.append(title, timestamp);
        button.onclick = () => loadConversation(row.id).catch(error => showToast(error.message, 'error'));
        list.appendChild(button);
    });
    if (!rows.length) {
        const empty = document.createElement('p');
        empty.className = 'history-empty';
        empty.textContent = query ? '没有匹配的历史会话' : '还没有历史会话，从一个问题开始。';
        list.appendChild(empty);
    }
}

async function showConversationObservations() {
    const selected=chatSessionId;
    if(!selected){showToast('请先选择会话','warning');return;}
    try {
        const data=await conversationApi('/api/conversations/'+encodeURIComponent(selected)+'/observations');
        if(chatSessionId!==selected)return;
        window.KARailConversationObservations.render(document.getElementById('conversationObservationContent'),data.observations,document);
    } catch(error){showToast(error.message,'error');}
}

async function showDiagnosticOperations() {
    try {
        const data=await conversationApi('/api/operations');
        window.KARailConversationObservations.render(document.getElementById('conversationObservationContent'),data,document,'operations');
    } catch(error){showToast(error.message,'error');}
}

async function initializeConversations() {
    try {
        await refreshConversationList();
        let remembered = null;
        try { remembered = localStorage.getItem('rail_current_conversation'); } catch (_) {}
        if (remembered && savedConversations.some(row => row.id === remembered)) await loadConversation(remembered, true);
    } catch (error) {
        document.getElementById('conversationList').textContent = '历史读取失败，可在发送时重试。';
        showToast(error.message, 'warning');
    }
}

async function createChatSession() {
    const data = await conversationApi('/api/conversations', {method:'POST',body:'{}'});
    chatSessionId = data.session_id;
    rememberConversationId(chatSessionId);
    document.getElementById('conversationTitle').textContent = '新的会话';
    try { await refreshConversationList(); }
    catch (error) {
        // Creation was acknowledged: keep the new session even if its list
        // refresh fails, and let callers clear the old conversation display.
        renderConversationList();
        showToast('新会话已创建；历史列表暂未刷新：' + error.message, 'warning');
    }
}

async function leaveActiveConversation() {
    const task = activeChatPromise;
    if ((isProcessing || activeRequestId) && !await stopProcessing()) {
        throw new Error('停止状态未确认，已保留当前会话');
    }
    if (task) await task;
    isProcessing = false;
    updateSendButton(false);
    showStopButton(false);
}

function clearConversationDisplay() {
    document.getElementById('conversationObservationContent')?.replaceChildren();
    window.KARailTasks?.stopWatching();
    toggleChatReading(false);
    chatFollowLatest = true;
    document.getElementById('chatLatestBtn').hidden = true;
    if (activeTimetableWorkspace) { activeTimetableWorkspace.destroy(); activeTimetableWorkspace = null; }
    if (diagramRequestController) diagramRequestController.abort();
    diagramRequestId++;
    lastSubmittedPrompt = '';
    activeRequestId = null;
    document.getElementById('chatMessages').replaceChildren();
    document.getElementById('restoreBtn').hidden = true;
    resetProgress();
    document.getElementById('requestElapsed').textContent = '';
    requestStatus('等待输入', 'idle');
    document.getElementById('detailSection').style.display = '';
}

async function newConversation() {
    if (conversationBusy) return;
    conversationBusy = true;
    try {
        await leaveActiveConversation();
        await createChatSession();
        clearConversationDisplay();
        showConversationWelcome();
        document.getElementById('chatInput').focus();
    } catch (error) { showToast(error.message, 'error'); }
    finally { conversationBusy = false; }
}

async function loadConversation(identifier, initial = false) {
    if (identifier === chatSessionId) return;
    if (conversationBusy) return;
    conversationBusy = true;
    try {
    if (!initial) await leaveActiveConversation();
    const data = await conversationApi('/api/conversations/' + encodeURIComponent(identifier));
    clearConversationDisplay();
    chatSessionId = identifier;
    rememberConversationId(identifier);
    document.getElementById('conversationTitle').textContent = data.conversation.title;
    if (!data.conversation.turns.length) showConversationWelcome();
    for (const turn of data.conversation.turns) {
        appendChatMessage('user', turn.prompt, false, turn.created);
        if (turn.kind === 'correction') appendChatMessage('system', '该轮为用户纠正方向后的请求。', false, turn.created);
        if (turn.state === 'completed' && turn.reply) appendChatMessage('agent', turn.reply, false, turn.created);
        else if (turn.state === 'failed') appendChatMessage('error', turn.reply || '该轮未成功完成，未保存草稿。', false, turn.created);
        else if (turn.state !== 'completed') {
            const status = appendChatMessage('system',
                turn.state === 'running' ? '该轮仍在处理，可登记停止或纠正方向。' : '该轮已中断，未保存助手草稿。', true, turn.created);
            status.dataset.historyRequest = turn.id;
        }
    }
    const active = data.active_requests.filter(row => !row.canceled);
    if (active.length) {
        activeRequestId = active[active.length-1].request_id;
        isProcessing = true;
        updateSendButton(true);
        showStopButton(true);
        requestStatus('存在后台任务，可停止或输入纠正方向', 'running');
    } else requestStatus('已恢复本机会话；历史记录未重新计算', 'idle');
    renderConversationList();
    if (data.conversation.turns.length) scrollChatToBottom(true);
    window.KARailTasks?.watch(identifier);
    } finally { conversationBusy = false; }
}

async function correctAndContinue() {
    if (correctionBusy || conversationBusy) return;
    const input = document.getElementById('chatInput');
    const correction = input.value;
    if (!correction.trim()) {
        showToast('请先填写希望调整的方向，例如：只查询G1215时刻表，不生成调度方案。', 'info');
        input.focus();
        return;
    }
    if (correction.length > 8000) {
        showToast('输入超过8000字符，请分轮补充', 'warning');
        return;
    }
    correctionBusy = true;
    try {
        const task = activeChatPromise;
        if ((isProcessing || activeRequestId) && !await stopProcessing()) return false;
        if (task) await task;
        isProcessing = false;
        input.value = correction;
        input.dispatchEvent(new Event('input'));
        return sendChat('correction');
    } finally { correctionBusy = false; }
}

function confirmConversationDeletion() {
    if (!chatSessionId) return;
    document.getElementById('deleteConversationConfirm').hidden = false;
}

function cancelConversationDeletion() {
    document.getElementById('deleteConversationConfirm').hidden = true;
}

async function deleteCurrentConversation() {
    if (!chatSessionId || conversationBusy) return;
    conversationBusy = true;
    const identifier = chatSessionId;
    try {
        await leaveActiveConversation();
        await conversationApi('/api/conversations/' + encodeURIComponent(identifier), {method:'DELETE'});
        chatSessionId = null;
        rememberConversationId(null);
        clearConversationDisplay();
        document.getElementById('conversationTitle').textContent = '新的会话';
        cancelConversationDeletion();
        await refreshConversationList();
        appendChatMessage('system', '本机会话及关联上下文已删除。下一条输入将开启新的会话。');
    } catch (error) { showToast(error.message, 'error'); }
    finally { conversationBusy = false; }
}

// Toast 通知
function showToast(msg, type) {
    var container = document.getElementById('toastContainer');
    if (!container) return;
    var toast = document.createElement('div');
    toast.className = 'toast toast-' + (type || 'info');
    toast.textContent = msg;
    toast.style.cssText = 'background:var(--bg-card);color:var(--text-primary);padding:10px 16px;margin-bottom:8px;border-radius:var(--radius-sm);border:1px solid var(--border-color);font-size:13px;animation:fadeIn 0.3s ease;box-shadow:var(--shadow-md);';
    container.appendChild(toast);
    setTimeout(function() { toast.remove(); }, 4000);
}

