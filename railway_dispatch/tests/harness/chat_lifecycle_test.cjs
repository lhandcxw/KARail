// Execute the production entry with the DOM still loading. Keep HTTP receipts
// under test control so response ordering and request identity are reproducible.
const fs = require('node:fs');
const vm = require('node:vm');
const assert = require('node:assert/strict');

function page() {
    const calls = [];
    const input = {value: '只查询时刻表', dispatchEvent() {}};
    const context = vm.createContext({
        console, Event, AbortController, AbortSignal, setInterval() {},
        document: {readyState: 'loading', addEventListener() {}, querySelector() {},
            getElementById(id) { return id === 'chatInput' ? input : {style: {}}; }},
        window: {KARailHealthChecksManaged: true},
        fetch(url, options) {
            return new Promise(resolve => calls.push({url, options, reply(data) {
                resolve({ok: true, json: async () => data});
            }}));
        }
    });
    const run = code => vm.runInContext(code, context);
    run(fs.readFileSync('web/static/main_unified.js', 'utf8'));
    run(`requestStatus = showToast = updateSendButton = () => {};
         chatSessionId = 'chat_1'; isProcessing = true; activeRequestId = 'request_1';`);
    return {run, calls, input};
}

async function test() {
    {
        const {run, calls} = page();
        run(`let statusText, errorText;
             displayAdmissionRecord = interruptProgress = () => {};
             requestStatus = text => { statusText = text; };
             appendChatMessage = (role, text) => { errorText = text; };
             handleStreamEvent({type: 'error', message: '请在任务列表核对已登记的调度任务。'});`);
        assert.equal(run('streamTerminal'), 'error');
        assert.doesNotMatch(run('statusText'), /重试|重新提交/);
        assert.match(run('errorText'), /任务列表/);
        assert.equal(calls.length, 0);
    }
    {
        const {run, calls} = page();
        const controller = run('abortController = new AbortController()');
        const first = run('stopProcessing()');
        const second = run('stopProcessing()');
        assert.equal(calls.length, 1);
        assert.equal(calls[0].url, '/api/conversations/chat_1/cancel');
        assert.equal(calls[0].options.method, 'POST');
        assert.deepEqual(JSON.parse(calls[0].options.body), {request_id: 'request_1'});
        assert.equal(controller.signal.aborted, false);
        calls[0].reply({success: true, stop_registered: true, canceled_requests: ['request_1']});
        await Promise.all([first, second]);
        assert.equal(controller.signal.aborted, true);
        assert.equal(run('lastStopConfirmed'), true);
    }
    {
        const {run, calls} = page();
        run('activeRequestId = null');
        await run('stopProcessing()');
        assert.equal(run('cancelBeforeStart'), true);
        assert.equal(calls.length, 0, 'never send a session-wide stop while preparing');
    }
    {
        const {run, calls} = page();
        const old = run('stopProcessing()');
        const next = run("activeRequestId = 'request_2'; abortController = new AbortController()");
        const current = run('stopProcessing()');
        calls[0].reply({success: true, stop_registered: true});
        await old;
        assert.equal(next.signal.aborted, false);
        assert.equal(calls.length, 2);
        calls[1].reply({success: true, stop_registered: true});
        await current;
        assert.equal(next.signal.aborted, true);
    }
    {
        const {run, calls, input} = page();
        input.value = 'a'.repeat(8001);
        await run('correctAndContinue()');
        assert.equal(calls.length, 0, 'invalid correction must leave the active request alone');
        input.value = '查询车次';
        run('sendChat = kind => kind');
        const correction = run('correctAndContinue()');
        calls[0].reply({success: true, stop_registered: true, canceled_requests: ['request_1']});
        assert.equal(await correction, 'correction');
        assert.equal(input.value, '查询车次');
    }
    {
        const {run, calls, input} = page();
        run('sendChat = kind => { throw Error("unexpected " + kind); }');
        const correction = run('correctAndContinue()');
        calls[0].reply({success: false, message: '未收到回执'});
        await correction;
        assert.equal(run('isProcessing'), true);
        assert.equal(input.value, '只查询时刻表');
        const retry = run('stopProcessing()');
        calls[1].reply({success: true, stop_registered: true, canceled_requests: ['request_1']});
        await retry;
        assert.equal(run('isProcessing'), false, 'restored history has no local stream to clean up');
        assert.equal(run('activeRequestId'), null);
    }
}

test().catch(error => { console.error(error); process.exitCode = 1; });
