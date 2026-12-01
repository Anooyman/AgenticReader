"""回归测试：/chat 记忆检索范围按钮（🧠）与 ?namespaces=AATF 深链初始化。

背景：前端模块化拆分把 `static get DEFAULT_MEMORY_SCOPES()` 挪进了
`chat/scope-and-tools.js` 的 `_Mixin` 类，而 mixin 导出只拷贝了
`_Mixin.prototype`，导致 `ChatApp.DEFAULT_MEMORY_SCOPES` 变成 `undefined`：
  1. `loadMemoryScope()` -> `syncMemoryScopeUi()` 抛 TypeError，Promise reject，
     `/chat?namespaces=AATF` 后续的 `.then(() => this.applyMemoryScope(urlScopes))`
     永远不会执行，导致从 /briefs 进 /chat 时默认不加载 AATF 记忆；
  2. 点击左下角 🧠 按钮（`toggleMemoryScope()`）先调 `syncMemoryScopeUi()` 抛
     TypeError，浮层 `#memory-scope-modal` 永远打不开。
"""

import json
import shutil
import subprocess
from pathlib import Path

import pytest

from src.memory import gateway

REPO_ROOT = Path(__file__).resolve().parents[2]
CHAT_JS = REPO_ROOT / "src/ui/static/js/chat.js"
SCOPE_JS = REPO_ROOT / "src/ui/static/js/chat/scope-and-tools.js"


def _run_chat_vm(search: str) -> dict:
    """在 Node vm 中按页面真实顺序加载 scope-and-tools.js + chat.js，返回观测快照。"""
    node_script = r"""
const fs = require('fs');
const vm = require('vm');

const [scopePath, chatPath, locationSearch] = process.argv.slice(1);

function makeClassList() {
    const set = new Set();
    return {
        add: (...cls) => cls.forEach(c => set.add(c)),
        remove: (...cls) => cls.forEach(c => set.delete(c)),
        toggle: (c, force) => {
            if (force === undefined) {
                if (set.has(c)) { set.delete(c); return false; }
                set.add(c); return true;
            }
            if (force) set.add(c); else set.delete(c);
            return !!force;
        },
        contains: (c) => set.has(c),
        toArray: () => Array.from(set),
    };
}

function makeEl(id, extra = {}) {
    const listeners = {};
    const children = [];
    const el = {
        id,
        style: {},
        dataset: {},
        textContent: '',
        value: extra.value || '',
        checked: !!extra.checked,
        disabled: false,
        className: extra.className || '',
        classList: makeClassList(),
        children,
        _html: '',
        get innerHTML() { return this._html; },
        set innerHTML(v) {
            this._html = String(v);
            if (v === '') children.length = 0;
        },
        appendChild(child) { children.push(child); return child; },
        addEventListener(type, fn) {
            (listeners[type] = listeners[type] || []).push(fn);
        },
        click() {
            (listeners.click || []).forEach(fn => fn({ target: el, preventDefault() {} }));
        },
        querySelector(sel) {
            if (sel === '.chip-remove') {
                return el._chipRemove || (el._chipRemove = makeEl('chip-remove'));
            }
            return null;
        },
        querySelectorAll() { return []; },
        ...extra,
    };
    return el;
}

const byId = {};
const getEl = (id) => (byId[id] || (byId[id] = makeEl(id)));

// 预置 chat.html 中的关键节点
getEl('memory-scope-modal').style.display = 'none';
getEl('doc-picker-modal').style.display = 'none';
getEl('chips-bar').style.display = 'none';
getEl('btn-memory-scope');

const scopeCheckboxes = [
    makeEl('cb-ai-research', { value: 'ai-research', checked: true }),
    makeEl('cb-webapp-chat', { value: 'webapp-chat', checked: true }),
    makeEl('cb-aatf', { value: 'AATF', checked: false }),
];

const documentStub = {
    getElementById: (id) => getEl(id),
    querySelector: (sel) => {
        if (sel === '.chat-section') return getEl('chat-section');
        if (sel === '.chat-container') return getEl('chat-container');
        return null;
    },
    querySelectorAll: (sel) => {
        if (sel === '.memory-scope-cb') return scopeCheckboxes;
        return [];
    },
    createElement: (tag) => makeEl(`created-${tag}`),
    addEventListener: () => {},
    body: { style: {} },
};

const apiCalls = { setMemoryScope: [], getSession: [] };
const APIStub = {
    chat: {
        async initialize() {
            return {
                session_id: 'sess-test-1',
                enabled_tools: [],
                selected_docs: null,
                messages: [],
                message_count: 0,
                has_more_messages: false,
            };
        },
    },
    sessions: {
        async get(sessionId) {
            apiCalls.getSession.push(sessionId);
            return { session_id: sessionId, memory_namespaces: null };
        },
        async setMemoryScope(sessionId, namespaces) {
            apiCalls.setMemoryScope.push({ sessionId, namespaces });
            return { success: true };
        },
    },
};

class FakeWebSocket {
    constructor() {
        setImmediate(() => { if (this.onopen) this.onopen(); });
    }
}

const unhandled = [];
process.on('unhandledRejection', (err) => unhandled.push(String(err && err.stack || err)));

const sandbox = {
    console: { log() {}, warn() {}, error() {} },
    document: documentStub,
    URLSearchParams,
    API: APIStub,
    UIComponents: { showLoading() {}, hideLoading() {}, confirm: async () => false },
    Utils: { notify() {} },
    WebSocket: FakeWebSocket,
    setTimeout,
    clearTimeout,
};
sandbox.window = {
    location: { search: locationSearch, host: '127.0.0.1:8000' },
    devicePixelRatio: 1,
};

const ctx = vm.createContext(sandbox);
vm.runInContext(fs.readFileSync(scopePath, 'utf8'), ctx, { filename: scopePath });
vm.runInContext(
    fs.readFileSync(chatPath, 'utf8') + '\n;globalThis.__ChatApp = ChatApp; globalThis.__chatApp = chatApp;',
    ctx,
    { filename: chatPath }
);

(async () => {
    // 等待异步 initializeChat -> loadMemoryScope -> applyMemoryScope 链路落定
    await new Promise(r => setTimeout(r, 30));

    const modal = getEl('memory-scope-modal');
    const scopeBtn = getEl('btn-memory-scope');
    const modalBeforeClick = modal.style.display;
    scopeBtn.click();
    const modalAfterFirstClick = modal.style.display;
    scopeBtn.click();
    const modalAfterSecondClick = modal.style.display;

    const app = ctx.__chatApp;
    const result = {
        unhandled,
        defaultScopes: ctx.__ChatApp.DEFAULT_MEMORY_SCOPES,
        normalizedDefault: app.normalizeMemoryScope(['webapp-chat', 'ai-research']),
        memoryNamespaces: app.memoryNamespaces,
        apiCalls,
        btnActive: scopeBtn.classList.contains('active'),
        checkboxStates: Object.fromEntries(scopeCheckboxes.map(cb => [cb.value, cb.checked])),
        chipsBarDisplay: getEl('chips-bar').style.display,
        chipHtmls: getEl('chips-container').children.map(c => c.innerHTML),
        modalBeforeClick,
        modalAfterFirstClick,
        modalAfterSecondClick,
    };
    process.stdout.write(JSON.stringify(result));
})().catch((err) => {
    process.stderr.write(String(err && err.stack || err));
    process.exit(1);
});
"""
    proc = subprocess.run(
        ["node", "-e", node_script, str(SCOPE_JS), str(CHAT_JS), search],
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, f"node failed: stderr={proc.stderr!r} stdout={proc.stdout!r}"
    return json.loads(proc.stdout)


def test_js_syntax_valid():
    """scope-and-tools.js 与 chat.js 必须通过 node --check 语法校验。"""
    if shutil.which("node") is None:
        pytest.skip("node not available")
    for path in (SCOPE_JS, CHAT_JS):
        proc = subprocess.run(["node", "--check", str(path)], capture_output=True, text=True)
        assert proc.returncode == 0, proc.stderr


@pytest.mark.skipif(shutil.which("node") is None, reason="node not available")
def test_briefs_deeplink_applies_aatf_scope_and_button_toggles_modal():
    """从 /briefs 进入 /chat?namespaces=AATF 时自动应用 AATF 作用域，且 🧠 按钮可正常开关浮层。"""
    snap = _run_chat_vm("?namespaces=AATF")

    assert snap["unhandled"] == []
    assert snap["defaultScopes"] == list(gateway.DEFAULT_SEARCH_NAMESPACES)
    assert snap["normalizedDefault"] is None

    # 深链生效：前端状态、后端 PATCH、按钮高亮、checkbox 勾选、芯片栏全部就位
    assert snap["memoryNamespaces"] == ["AATF"]
    assert snap["apiCalls"]["setMemoryScope"] == [
        {"sessionId": "sess-test-1", "namespaces": ["AATF"]}
    ]
    assert snap["btnActive"] is True
    assert snap["checkboxStates"] == {
        "ai-research": False,
        "webapp-chat": False,
        "AATF": True,
    }
    assert snap["chipsBarDisplay"] == "block"
    assert any("AATF" in html for html in snap["chipHtmls"])

    # 点击 🧠 按钮可以正常打开和关闭浮层
    assert snap["modalBeforeClick"] == "none"
    assert snap["modalAfterFirstClick"] == "block"
    assert snap["modalAfterSecondClick"] == "none"


@pytest.mark.skipif(shutil.which("node") is None, reason="node not available")
def test_plain_chat_memory_scope_button_toggles_modal_with_default_scopes():
    """直接进入 /chat（缺省 memoryNamespaces=null）时，点 🧠 按钮不报错且展示缺省勾选。"""
    snap = _run_chat_vm("")

    assert snap["unhandled"] == []
    assert snap["memoryNamespaces"] is None
    assert snap["apiCalls"]["setMemoryScope"] == []
    assert snap["btnActive"] is False
    assert snap["checkboxStates"] == {
        "ai-research": True,
        "webapp-chat": True,
        "AATF": False,
    }
    assert snap["modalBeforeClick"] == "none"
    assert snap["modalAfterFirstClick"] == "block"
    assert snap["modalAfterSecondClick"] == "none"
