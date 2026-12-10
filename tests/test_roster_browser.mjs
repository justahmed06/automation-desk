// Windows browser regressions for UX-320, UX-390, UX-03 and ADD-03.
// Run with Node 22+ and Chrome: node tests/test_roster_browser.mjs [AutomationDesk.exe]
import assert from 'node:assert/strict';
import {spawn, spawnSync} from 'node:child_process';
import fs from 'node:fs';
import net from 'node:net';
import os from 'node:os';
import path from 'node:path';
import {fileURLToPath} from 'node:url';
import {setTimeout as sleep} from 'node:timers/promises';

const checkout = fileURLToPath(new URL('../', import.meta.url));
const tempRoot = fs.realpathSync(os.tmpdir());
const run = fs.mkdtempSync(path.join(tempRoot, 'automation-desk-browser-'));
const profile = path.join(run, 'chrome');
const port = await new Promise(resolve => {
    const server = net.createServer().listen(0, '127.0.0.1', () => {
        const {port} = server.address();
        server.close(() => resolve(port));
    });
});
const base = `http://127.0.0.1:${port}`;
const appEnv = {...process.env, LOCALAPPDATA:run, DESK_PORT:String(port), DESK_NO_BROWSER:'1',
    DESK_DB_PATH:path.join(run,'desk.db'), DESK_OUTPUT_ROOT:path.join(run,'output'),
    DESK_CREDENTIALS_DIR:path.join(run,'credentials')};
const children = [];
function launch(command, args, env = process.env) {
    const child = spawn(command, args, {cwd:checkout, env, windowsHide:true, stdio:'ignore'});
    child.on('error', error => { child.startError = error; });
    children.push(child);
    return child;
}
async function waitFor(check, label) {
    const expires = Date.now() + 25000;
    while (Date.now() < expires) {
        for (const child of children) {
            if (child.startError) throw child.startError;
            if (child.exitCode !== null) throw Error(`QA process exited with ${child.exitCode}`);
        }
        try { if (await check()) return; } catch (error) { if (!(error instanceof TypeError)) throw error; }
        await sleep(90);
    }
    throw Error(`Timed out waiting for ${label}`);
}

let socket;
try {
    const binary = process.argv[2];
    launch(binary ? path.resolve(binary) : 'python', binary ? [] : ['-B','main.py'], appEnv);
    await waitFor(async () => (await fetch(base)).ok, 'app');
    const result = await fetch(`${base}/api/events`, {method:'POST', headers:{'Content-Type':'application/json'},
        body:JSON.stringify({name:'Narrow viewport fixture', sender:'qa@example.invalid', subject:'Test', body:'Hello {name}',
            roster_format:'csv', text:'Name,ID,Program\nFictional Participant,000014,BSCS',
            mapping:{name:'Name',student_id:'ID',program:'Program'},
            template_base64:fs.readFileSync(path.join(checkout,'assets','automation-desk.png')).toString('base64')})});
    assert.equal(result.status, 200);
    const event = await result.json();
    const chrome = process.env.CHROME_PATH || 'C:\\Program Files\\Google\\Chrome\\Application\\chrome.exe';
    launch(chrome, ['--headless=new','--remote-debugging-port=0',`--user-data-dir=${profile}`,
        '--no-first-run','--disable-background-networking','--disable-sync','--disable-component-update',
        '--proxy-server=http://127.0.0.1:1','about:blank']);
    const activePort = path.join(profile,'DevToolsActivePort');
    await waitFor(() => fs.existsSync(activePort),'headless Chrome');
    const debuggerPort = fs.readFileSync(activePort,'utf8').split(/\r?\n/)[0];
    const pages = await (await fetch(`http://127.0.0.1:${debuggerPort}/json/list`)).json();
    socket = new WebSocket(pages.find(page => page.type === 'page').webSocketDebuggerUrl);
    await new Promise((resolve,reject) => {socket.onopen=resolve; socket.onerror=reject;});
    let sequence = 0;
    const pending = new Map();
    socket.onmessage = ({data}) => {
        const message = JSON.parse(data), call = pending.get(message.id);
        if (!call) return;
        pending.delete(message.id);
        clearTimeout(call.timer);
        if (message.error) call.reject(Error(message.error.message));
        else call.resolve(message.result);
    };
    const cdp = (method, params = {}) => new Promise((resolve,reject) => {
        const id = ++sequence;
        pending.set(id,{resolve,reject,timer:setTimeout(() => reject(Error(`CDP timeout: ${method}`)),12000)});
        socket.send(JSON.stringify({id,method,params}));
    });
    const js = async expression => {
        const response = await cdp('Runtime.evaluate',{expression,returnByValue:true});
        if (response.exceptionDetails) throw Error(response.exceptionDetails.exception?.description || response.exceptionDetails.text);
        return response.result.value;
    };
    const fill = (selector,value) => js(`{ const input=document.querySelector(${JSON.stringify(selector)});
        input.value=${JSON.stringify(value)}; input.dispatchEvent(new Event('input',{bubbles:true}));
        input.dispatchEvent(new Event('change',{bubbles:true})); }`);
    const click = selector => js(`document.querySelector(${JSON.stringify(selector)}).click()`);
    const resize = width => cdp('Emulation.setDeviceMetricsOverride',{width,height:740,deviceScaleFactor:1,mobile:false});
    await cdp('Page.navigate',{url:base});
    await waitFor(() => js(`!!document.querySelector('#eventSwitcher option[value="${event.id}"]')`), 'event selector');
    await fill('#eventSwitcher',String(event.id));
    await waitFor(() => js(`document.querySelector('#activeEvent').textContent.includes('Narrow viewport fixture')`), 'event');
    await click('[data-tab=rosterManagement]');
    await waitFor(() => js("!document.querySelector('#irmContent').hidden && !document.querySelector('#irmFields').disabled"),'roster');
    assert.match(await js("document.querySelector('#irmEvent').textContent"), /1 active participant$/);
    await click('[data-irm=add]');
    const submit = '#irmDraft button[type=submit]';
    assert.equal(await js(`document.querySelector('${submit}').disabled`),true);
    for (const width of [320,390]) {
        await resize(width);
        const {scrollWidth,eventRight,countsRight} = await js(`({scrollWidth:document.documentElement.scrollWidth,
            eventRight:document.querySelector('#eventSwitcher').getBoundingClientRect().right,
            countsRight:document.querySelector('.counts').getBoundingClientRect().right})`);
        assert.ok(Math.max(scrollWidth,eventRight,countsRight) <= width, JSON.stringify({width,scrollWidth,eventRight,countsRight}));
        console.log(`UX-${width} passed`);
    }
    for (let index=1;index<6;index++) await click('[data-add-row]');
    for (let index=1;index<=6;index++) {
        const row = `.irm-addrow:nth-child(${index})`;
        await fill(`${row} [data-add=name]`,`Draft Person ${index}`);
        await fill(`${row} [data-add=student_id]`,index===6 ? 'A/B' : `9100${index}`);
    }
    await js(`document.querySelector('${submit}').scrollIntoView({block:'center'})`);
    await click(submit);
    await waitFor(() => js("document.querySelector('#irmStatus').textContent.includes('Student ID contains')"),'validation');
    const notice = await js(`(() => {const node=document.querySelector('#irmStatus'), box=node.getBoundingClientRect();
        return {text:node.textContent, nearby:!!node.closest('#irmDraft'), visible:box.bottom>0 && box.top<innerHeight,
                focused:document.activeElement===node, previewHidden:document.querySelector('#irmPreview').hidden,
                disabled:document.querySelector('${submit}').disabled};})()`);
    assert.ok(notice.nearby && notice.visible && notice.focused && notice.previewHidden && notice.disabled,JSON.stringify(notice));
    assert.match(notice.text,/Row 6: Student ID contains an invalid character/);
    assert.doesNotMatch(notice.text,/match pattern|\^\[/);
    await fill('.irm-addrow:nth-child(6) [data-add=student_id]','91006');
    assert.equal(await js(`document.querySelector('${submit}').disabled`),false);
    console.log('UX-03 and ADD-03 passed');
} finally {
    socket?.close();
    for (const child of children.reverse()) {
        if (child.pid && child.exitCode === null) spawnSync('taskkill.exe',['/pid',String(child.pid),'/t','/f'],{stdio:'ignore',windowsHide:true});
    }
    if (fs.realpathSync(run) === run && path.dirname(run) === tempRoot) fs.rmSync(run,{recursive:true,force:true,maxRetries:4,retryDelay:100});
}
