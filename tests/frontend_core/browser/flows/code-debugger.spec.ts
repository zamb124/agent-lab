import { debugPath } from '@platform/lib/codemirror/debugger.js';
import { activateHover } from '@codemirror/view';
import { deepFindFocusable } from '@platform/lib/components/fields/platform-field-shell.js';
import { LSPPlugin } from '@codemirror/lsp-client';
import { executeServerCommand, sendKeys, sendMouse, setViewport } from '@web/test-runner-commands';
import { fixtureCleanup, expect, waitUntil, elementUpdated, nextFrame } from '../helpers/render.js';
import { bootstrapLocalizedTestBus } from '../helpers/reset.js';
import { q, qs, qsa, shadow, type TestEl } from '../helpers/dom.js';
import { codeDebugOp, codeLspSessionOp } from '../../../../apps/flows/ui/events/resources/code.resource.js';
import { DebugSnapshot } from '../../../../apps/flows/ui/components/editors/flows-debug-inspector.js';
import { mount, pause } from './paused-editor.js';
import type { DebugPage } from '@platform/lib/events/wire/flows.gen.js';

const sources = {
    python: 'def run(args, state):\n    total = 20\n    next_value = total + 1\n    return state.variables["ids"][0]',
    javascript: 'function run(args, state) {\n    let total = 20;\n    let next_value = total + 1;\n    return state;\n}',
    typescript: 'function run(args: any, state: any) {\n    let total: number = 20;\n    let next_value = total + 1;\n    return state;\n}',
    go: 'func run(args, state map[string]any) int {\n    total := 20\n    next_value := total + 1\n    return next_value\n}',
    csharp: 'int run(object args, object state) {\n    var total = 20;\n    var next_value = total + 1;\n    return next_value;\n}',
};

async function hover(editor: TestEl, position: number) {
    const view = editor._editorView;
    editor._cm.dismissHover(view);
    activateHover(view, position, 1);
    await waitUntil(() => q(document, '#flows-cm-tooltip-mount .cm-debug-inspector'), 'value hover');
    return shadow(qs(document, '#flows-cm-tooltip-mount .cm-debug-inspector'));
}

describe('flows-code-editor paused inspection', () => {
    beforeEach(async function () {
        this.timeout(20000);
        await bootstrapLocalizedTestBus('flows', { factories: [codeDebugOp, codeLspSessionOp] });
    });
    afterEach(() => fixtureCleanup());

    it('keeps icon controls stable on narrow screens and explains shortcuts on focus', async function () {
        this.timeout(18000);
        await setViewport({width: 390, height: 640});
        const editor = await mount('python', sources.python);
        const root = shadow(editor);
        const bar = qs(root, '.debug-tools');
        const command = (name: string) => qs(bar, '[data-debug="' + name + '"]');
        const ready = async (control: TestEl) => {
            const button = qs(shadow(control), 'button');
            expect(button.textContent?.trim()).to.equal('');
            expect(button.getAttribute('aria-label')).to.equal(control.getAttribute('aria-label'));
            expect(button.hasAttribute('title')).to.equal(false);
            await waitUntil(() => q(shadow(qs(button, 'platform-icon')), 'svg path'), 'loaded command icon');
            return button;
        };
        expect((await ready(command('start'))).getAttribute('aria-label')).to.equal('Запустить отладку');
        await executeServerCommand('review-screenshot', {
            path: '/tmp/flows-debug-start.png', x: 8, y: 8, width: 374, height: 150,
        });
        editor._debugId = 'running';
        editor._seconds = 97;
        await elementUpdated(editor);
        try {
            const controls = qsa(bar, '[data-debug]');
            expect(controls.map(c => c.getAttribute('icon'))).to.deep.equal(['play', 'step-over', 'step-into', 'step-out', 'stop']);
            const buttons = await Promise.all(controls.map(ready));
            expect(buttons.map(b => b.getAttribute('aria-keyshortcuts'))).to.deep.equal(['F5','F10','F11','Shift+F11','Shift+F5']);
            const positions = () => buttons.map(button => button.getBoundingClientRect().left);
            const before = positions();
            expect(new Set(buttons.map(b => b.getBoundingClientRect().top)).size).to.equal(1);
            expect(buttons.every(b => b.getBoundingClientRect().width >= 36)).to.equal(true);
            expect(bar.scrollWidth).to.be.at.most(bar.clientWidth);
            expect(qs(bar, '.debug-time').textContent).to.contain('1:37');
            const stepKey = (options: KeyboardEventInit) => {
                const event = new KeyboardEvent('keydown', {bubbles: true, composed: true, cancelable: true, key: 'F10', ...options});
                editor._editorView.contentDOM.dispatchEvent(event);
                return event.defaultPrevented;
            };
            expect(stepKey({repeat: true})).to.equal(true);
            expect(stepKey({altKey: true})).to.equal(false);
            const into = command('into');
            into.focus();
            const hint = shadow(qs(bar, 'platform-help-hint:has([data-debug="into"])'));
            await waitUntil(() => q(hint, '.platform-help-hint-portal-summary'));
            expect(qs(hint, '.platform-help-hint-portal-summary').textContent).to.equal('Шаг внутрь · F11');
            const bubble = qs(hint, '.platform-help-hint-portal-bubble');
            await waitUntil(() => bubble.getBoundingClientRect().width > 0);
            await nextFrame();
            const rect = bubble.getBoundingClientRect();
            expect(rect.top).to.be.at.least(0);
            expect(rect.right).to.be.at.most(390);
            expect(rect.bottom <= bar.getBoundingClientRect().top || rect.top >= bar.getBoundingClientRect().bottom).to.equal(true);
            await executeServerCommand('review-screenshot', {
                path: '/tmp/flows-debug-toolbar.png', x: 8, y: 8, width: 374, height: 420,
            });
            editor._snapshot = null;
            await elementUpdated(editor);
            expect(buttons.map(button => button.hasAttribute('disabled'))).to.deep.equal([true, true, true, true, false]);
            expect(positions()).to.deep.equal(before);
            expect(q(bar, '.debug-time')).to.equal(null);
            expect(stepKey({})).to.equal(true);
            editor._debugId = '';
            await elementUpdated(editor);
            expect(stepKey({})).to.equal(false);
        } finally {
            editor._debugId = '';
        }
    });

    for (const [language, source] of Object.entries(sources)) {
        it(language + ' displays live values and pending assignments with LSP offline', async function () {
            this.timeout(25000);
            const editor = await mount(language, source);
            const root = shadow(editor);
            expect(qs(root, '.cm-debug-hint').textContent).to.equal('total = 20');
            expect(qs(root, '.cm-debug-line').textContent).to.include('next_value');
            const pending = await hover(editor, source.indexOf('next_value') + 1);
            expect(qs(pending, '.note').textContent).to.equal('Значения ещё нет');
            const current = await hover(editor, source.lastIndexOf('total') + 1);
            expect(qs(current, '.value').textContent).to.equal('20');
            expect(editor._editorView.state.doc.toString()).to.equal(source);
            editor._snapshot = null;
            await elementUpdated(editor);
            await waitUntil(() => !q(document, '.cm-debug-inspector'));
            expect(q(root, '.cm-debug-hint')).to.equal(null);
        });
    }

    it('dismisses inspection before closing fullscreen on Escape', async () => {
        const editor = await mount('python', sources.python);
        editor.fullscreen = true;
        await elementUpdated(editor);
        await nextFrame();
        const current = await hover(editor, sources.python.indexOf('total') + 1);
        expect(qs(current, '.value').textContent).to.equal('20');
        await sendKeys({press:'Escape'});
        await waitUntil(() => !q(document, '.cm-debug-inspector'));
        expect(editor.fullscreen).to.equal(true);
        await sendKeys({press:'Escape'});
        await waitUntil(() => !editor.fullscreen);
    });

    it('does not attach the inner variable to an outer declaration', async () => {
        const source = 'function run() {\n let total = 90;\n if (true) {\n let total = 20;\n return total;\n }\n}';
        const editor = await mount('javascript', source);
        editor._snapshot = new DebugSnapshot({...pause(), line: 5}, 'javascript', null);
        await elementUpdated(editor);
        const outer = await hover(editor, source.indexOf('total') + 1);
        expect(qs(outer, '.note').textContent).to.equal('Вне текущей области видимости');
        expect(q(outer, '.value')).to.equal(null);
        const inner = await hover(editor, source.lastIndexOf('total') + 1);
        expect(qs(inner, '.value').textContent).to.equal('20');
    });

    it('distinguishes inactive declarations, truncated roots and quoted lookups', async () => {
        const source = [
            'def domain(url):',
            '    host = url.lower()',
            '    return host',
            'def run(args, state):',
            '    total = 20',
            '    omitted = total',
            '    message = \'state.variables["ids"]\'',
            '    return "🚀", state.variables["ids"][-1] # total',
        ].join('\n');
        const editor = await mount('python', source);
        editor._snapshot = new DebugSnapshot({...pause(), truncated:true, line:8}, 'python', null);
        await elementUpdated(editor);
        const inactive = await hover(editor, source.indexOf('host') + 1);
        expect(qs(inactive, '.note').textContent).to.equal('Вне текущей области видимости');
        const omitted = await hover(editor, source.indexOf('omitted') + 1);
        expect(qs(omitted, '.note').textContent).to.equal('Снимок ограничен');
        const last = await hover(editor, source.indexOf('-1') + 1);
        expect(qs(last, '.value').textContent).to.equal('""');
        const state = editor._editorView.state;
        expect(debugPath(state, source.indexOf('ids') + 1, 1)).to.equal(null);
        expect(debugPath(state, source.lastIndexOf('total') + 1, 1)).to.equal(null);
    });

    for (const [language, lookup] of [
        ['typescript', 'state?.variables?.["ids"]?.[0]'],
        ['javascript', 'state?.variables?.["ids"]?.[0]'],
        ['csharp', 'state?.variables?["ids"]?[0]'],
    ] as const) {
        it(language + ' resolves a null-conditional member and index at the actual UTF-16 position', async () => {
            const source = sources[language].split('\n').slice(0, 3).join('\n') +
                '\n    /* 🚀 */ return ' + lookup + ';\n}';
            const editor = await mount(language, source);
            const state = editor._editorView.state;
            const key = debugPath(state, source.indexOf('ids') + 1, 1);
            expect(key?.path).to.deep.equal(['state', 'variables', 'ids']);
            const child = await hover(editor, source.indexOf('[0]') + 1);
            expect(qs(child, '.value').textContent).to.equal('0');
        });
    }

    it('clips inline previews on Unicode code points and keeps the full inspected value', () => {
        const point = pause();
        const prefix = 'x'.repeat(35) + '🚀';
        point.values.push({path: ['message'], type_name: 'str', status: 'value'});
        point.variables.message = prefix;
        expect(new DebugSnapshot(point, 'python', null).hint('message')?.text).to.equal('"' + prefix + '"');
        point.variables.message = prefix + 'more';
        const snapshot = new DebugSnapshot(point, 'python', null);
        expect(snapshot.hint('message')?.text).to.equal('"' + prefix + '…');
        expect(snapshot.resolve(['message'], false)?.raw).to.equal(prefix + 'more');
    });

    it('inspects literal keys and preserves falsy values across steps', async () => {
        await setViewport({width: 1080, height: 480});
        const editor = await mount('python', sources.python);
        editor._debugId = 'test';
        editor._seconds = 97;
        const snapshot: DebugSnapshot = editor._snapshot;
        const path = ['state', 'variables', 'ids'];
        expect(snapshot.resolve([...path, -1], false)?.raw).to.equal('');
        expect(snapshot.resolve([...path, 4], false)?.status).to.equal('index_missing');
        expect(snapshot.resolve(path, true)?.status).to.equal('outside');
        const panel = shadow(qs(shadow(editor), 'flows-debug-inspector'));
        qs(panel, 'summary').click();
        const changed = pause();
        changed.variables.total = 21;
        editor._snapshot = new DebugSnapshot(changed, 'python', snapshot);
        await elementUpdated(editor);
        expect(qs(panel, '.changed .value').textContent).to.equal('21');
        const nested = await hover(editor, sources.python.indexOf('ids') + 1);
        expect(qsa(nested, '.children .value').map(item => item.textContent)).to.deep.equal(['0', 'False', 'None', '""']);
        editor._debugId = '';
        expect(qs(shadow(editor), '.debug-state').getBoundingClientRect().x).to.be.greaterThan(500);
        const first = await hover(editor, sources.python.lastIndexOf('0'));
        expect(qs(first, '.value').textContent).to.equal('0');
    });

    it('keeps the active row visible on narrow screens and inspects a dictionary key by mouse', async () => {
        await setViewport({width: 390, height: 640});
        const source = 'def run(args, state):\n    variables = state.variables\n    limit = variables.get("max_leads")\n    return limit';
        const editor = await mount('python', source);
        const point = pause();
        point.variables.variables = { max_leads: 41 };
        point.values.push({path:['variables'], type_name:'dict', status:'value'},
            {path:['variables', 'max_leads'], type_name:'int', status:'value'});
        editor._snapshot = new DebugSnapshot(point, 'python', null);
        await elementUpdated(editor);
        const root = shadow(editor);
        const active = qs(root, '.cm-debug-line');
        expect(qs(root, '.debug-state').getBoundingClientRect().top).to.be.greaterThan(active.getBoundingClientRect().bottom);
        const {left, top, bottom} = editor._editorView.coordsAtPos(source.indexOf('max_leads') + 2);
        await sendMouse({type: 'move', position: [Math.round(left), Math.round((top + bottom) / 2)]});
        await waitUntil(() => q(document, '.cm-debug-inspector'), 'mouse hover');
        const tooltip = qs(document, '.cm-debug-inspector');
        expect(qs(shadow(tooltip), '.value').textContent).to.equal('41');
        await waitUntil(() => tooltip.getBoundingClientRect().left >= 0);
        expect(tooltip.getBoundingClientRect().right).to.be.at.most(390);
    });

    it('shows the current lookup, preserves pending names and supports keyboard inspection', async function () {
        this.timeout(15000);
        const source = [
            'import json',
            'from urllib.parse import urlparse',
            '',
            'def _domain(url):',
            '    host = urlparse(url).hostname or ""',
            '    return host.lower().removeprefix("www.")',
            '',
            'async def run(args, state):',
            '    variables = dict(state.variables)',
            '    per_query_limit = int(variables.get("per_query_limit") or 6)',
            '    max_leads = int(variables.get("max_leads") or 25)',
            '    query_count = int(variables.get("query_count") or 6)',
            '    banned = set()',
            '    return max_leads',
        ].join('\n');
        const point = pause();
        point.line = 11;
        point.variables = {per_query_limit: 6, variables: {max_leads: 41}, args: {}, state: {variables: {max_leads: 41}}};
        point.values = [
            {path:['per_query_limit'], type_name:'int', status:'value'},
            {path:['args'], type_name:'dict', status:'value'},
            {path:['state'], type_name:'State', status:'value'},
            ...[['variables'], ['state','variables']].flatMap(path => [
                {path, type_name:'dict', status:'value' as const},
                {path:[...path,'max_leads'], type_name:'int', status:'value' as const},
            ]),
            ...['max_leads','query_count','banned'].map(name => ({path:[name], type_name:'', status:'unassigned' as const})),
        ];
        await setViewport({width: 1110, height: 440});
        const editor = await mount('python', source);
        const view = editor._editorView;
        const before = structuredClone(point);
        before.line = 10;
        before.values[0]!.status = 'unassigned';
        delete before.variables.per_query_limit;
        editor._snapshot = new DebugSnapshot(point, 'python', new DebugSnapshot(before, 'python', null));
        editor._debugId = 'test';
        editor._seconds = 97;
        editor._points = [9];
        await elementUpdated(editor);
        const original = document.documentElement.dataset.theme;
        try {
            expect(qs(shadow(editor),'.cm-debug-changed').textContent).to.equal('per_query_limit = 6');
            view.focus();
            view.dispatch({selection:{anchor: source.indexOf('variables.get("max_leads")') + 1}});
            for (const theme of ['dark','light']) {
                document.documentElement.dataset.theme = theme;
                await elementUpdated(editor);
                await nextFrame();
                await nextFrame();
                await sendKeys({press: /Mac/.test(navigator.platform) ? 'Meta+k' : 'Control+k'});
                await waitUntil(() => q(document, '.cm-debug-inspector'), 'keyboard hover');
                const tip = shadow(qs(document, '.cm-debug-inspector'));
                expect(qs(tip, '.children .value').textContent).to.equal('41');
                await new Promise(resolve => setTimeout(resolve, 220));
                expect(qs(document, '.cm-debug-inspector').getBoundingClientRect().width).to.be.greaterThan(80);
                await executeServerCommand('review-screenshot', {
                    path:'/tmp/flows-debug-' + theme + '.png', x:8, y:8, width:1094, height:420,
                });
                await sendKeys({press:'Escape'});
                await waitUntil(() => !q(document, '.cm-debug-inspector'), 'dismiss value');
            }
        } finally {
            editor._debugId = '';
            if (original === undefined) delete document.documentElement.dataset.theme;
            else document.documentElement.dataset.theme = original;
        }
    });

    it('walks an immutable three-page snapshot once for a nested hover', async () => {
        await setViewport({width: 1080, height: 480});
        const source = 'def run(args, state):\n    rows = []\n    rows[155] = other\n    return len(rows)';
        const editor = await mount('python', source);
        const point = pause();
        point.line = 4;
        point.variables = {rows: []};
        point.values = [{path: ['rows'], type_name: 'list', status: 'value', size: 192, cursor: '0'}];
        const pages = new Map<string, DebugPage>();
        for (let i = 0; i < 3; i++) {
            const values = Array.from({length: 64}, (_, offset) => {
                const index = i * 64 + offset;
                return {
                    path: ['rows', index], type_name: index === 155 ? 'dict' : 'int',
                    data: index === 155 ? {} : index, status: 'value' as const,
                    cursor: index === 155 ? 'nested' : null,
                };
            });
            pages.set(String(i), {pause_id: point.pause_id, next_cursor: i < 2 ? String(i + 1) : null, values});
        }
        pages.set('nested', {pause_id: point.pause_id, values: [
            {path: ['rows', 155, 'active'], type_name: 'bool', status: 'value', data: false},
            {path: ['rows', 155, 'secret'], type_name: '', status: 'masked', data: '•••'},
        ]});
        const snapshot = new DebugSnapshot(point, 'python', null, async key => pages.get(key) ?? null);
        editor._snapshot = snapshot;
        await elementUpdated(editor);
        const tip = await hover(editor, source.indexOf('155') + 1);
        await waitUntil(() => qsa(tip, '.children .value').length === 2, 'nested values');
        expect(qsa(tip, '.children .value').map(item => item.textContent)).to.deep.equal(['False', '•••']);
        expect(qs(tip, '.name').textContent).to.equal('rows[155]');
        expect(qs(tip, '.note').textContent).to.equal('Скрыто');
        expect(snapshot.resolve(['rows'], false)?.children.length).to.equal(192);
    });

    it('renders only opened rows and distinguishes missing from unloaded in English', async function () {
        this.timeout(15000);
        await bootstrapLocalizedTestBus('flows', { factories: [codeDebugOp, codeLspSessionOp] }, 'en');
        await setViewport({width: 390, height: 720});
        const editor = await mount('python', sources.python);
        const point = pause();
        const values = Array.from({length: 240}, (_, index) => index);
        point.variables.state = values;
        point.values = [
            {path: ['state'], type_name: 'list', status: 'value', size: 300, cursor: 'next'},
            ...values.map(index => ({path: ['state', index], type_name: 'int', status: 'value' as const})),
        ];
        const snapshot = new DebugSnapshot(point, 'python', null);
        expect(snapshot.resolve(['state', 240], false)?.status).to.equal('unloaded');
        expect(snapshot.resolve(['state', 300], false)?.status).to.equal('index_missing');
        editor._snapshot = snapshot;
        await elementUpdated(editor);
        const panel = shadow(qs(shadow(editor), 'flows-debug-inspector'));
        expect(qsa(panel, '.children .line')).to.have.length(0);
        qs(panel, 'summary').click();
        await waitUntil(() => q(panel, '.more'), 'page button');
        expect(qs(panel, '.more').textContent).to.include('Show more');
        expect(qsa(panel, '.children .line')).to.have.length(12);
        expect(qs(panel, 'summary .value').textContent).to.equal('[…]');
        expect(qs(panel, 'summary .count').textContent).to.include('300');
        qs(panel, '.more').click();
        await waitUntil(() => qsa(panel, '.children .line').length === 24, 'one more group');
        editor._snapshot = null;
        editor._previous = snapshot;
        await elementUpdated(editor);
        editor._snapshot = new DebugSnapshot({...point, pause_id: 'p2'}, 'python', snapshot);
        await elementUpdated(editor);
        expect(qsa(panel, '.children .line')).to.have.length(24);
        qs(panel, 'summary').click();
        await waitUntil(() => !q(panel, '.children'), 'release collapsed rows');
    });

    it('filters 128 locals without loading objects and isolates the next invocation', async () => {
        const editor = await mount('python', sources.python);
        const point = pause();
        point.values = Array.from({length: 128}, (_, index) => {
            const name = 'item_' + index;
            point.variables[name] = index;
            return {path: [name], type_name: 'int', status: 'value' as const};
        });
        const snapshot = new DebugSnapshot(point, 'python', null);
        editor._snapshot = snapshot;
        await elementUpdated(editor);
        const panel = shadow(qs(shadow(editor), 'flows-debug-inspector'));
        expect(qsa(panel, '.line').length).to.equal(12);
        const search = qs(panel, 'platform-modal-search-field');
        await waitUntil(() => deepFindFocusable(shadow(search)) instanceof HTMLInputElement, 'search input');
        search.focus();
        expect(search.matches(':focus-within')).to.equal(true);
        await sendKeys({type: 'ITEM_127'});
        expect(snapshot.tree.query).to.equal('ITEM_127');
        await waitUntil(() => qsa(panel, '.line').length === 1, 'specific match at the end');
        expect(qs(panel, '.value').textContent).to.equal('127');
        const next = structuredClone(point);
        next.variables.item_127 = 0;
        editor._snapshot = new DebugSnapshot(next, 'python', snapshot);
        await elementUpdated(editor);
        expect(qsa(panel, '.line').length).to.equal(1);
        expect(qs(panel, '.changed .value').textContent).to.equal('0');
        await sendKeys({type: 'X'});
        await waitUntil(() => q(panel, '[role=status]')?.textContent === 'Совпадений нет');
        expect(q(panel, '.value')).to.equal(null);
        editor._snapshot = new DebugSnapshot({...point, call_id:'new-call'}, 'python', editor._snapshot);
        await elementUpdated(editor);
        expect(qs(panel, 'platform-modal-search-field').value).to.equal('');
        expect(qsa(panel, '.line').length).to.equal(12);
        expect(q(panel, '.changed')).to.equal(null);
    });

    it('clears expired values, hints and hover on return from a background tab', async () => {
        const editor = await mount('python', sources.python);
        await hover(editor, sources.python.lastIndexOf('total') + 1);
        editor._deadline = performance.now() - 1;
        document.dispatchEvent(new Event('visibilitychange'));
        await elementUpdated(editor);
        expect(editor._outcome).to.equal('timeout');
        expect(q(shadow(editor), '.cm-debug-line, .cm-debug-hint, .debug-state')).to.equal(null);
        await waitUntil(() => !q(document, '.cm-debug-inspector'), 'expired hover');
    });

    it('keeps step decorations responsive on an unchanged long document', async function () {
        this.timeout(15000);
        const source = ['def run(args, state):', ...Array.from({length: 1500}, (_, i) =>
            '    total = ' + i), '    return total'].join('\n');
        const editor = await mount('python', source);
        const state = editor._editorView.state;
        const steps: number[] = [];
        for (let i = 0; i < 32; i++) {
            const start = performance.now();
            const point = pause();
            point.line = 1502 - i;
            point.variables.total = i;
            editor._snapshot = new DebugSnapshot(point, 'python', editor._snapshot);
            await elementUpdated(editor);
            if (i >= 2) steps.push(performance.now() - start);
        }
        expect(editor._editorView.state.doc).to.equal(state.doc);
        expect(steps.sort((a, b) => a - b)[28]).to.be.lessThan(50);
        await waitUntil(() => q(shadow(editor), '.cm-debug-hint')?.textContent === 'total = 31', 'latest step');
    });

    it('highlights sanitized LSP code blocks outside the shadow root', async () => {
        const editor = await mount('python', sources.python);
        const view = editor._editorView;
        const client = editor._cm.codeClient('file:///test', 'python', 'Другие сигнатуры');
        view.dispatch({effects: editor._lspCompartment.reconfigure(client.plugin('file:///test/main.py', 'python'))});
        const plugin = LSPPlugin.get(view)!;
        const multiline = plugin.docToHTML({kind:'markdown', value:'\x60\x60\x60python\n(method) def create(\n    *,\n    content: str,\n    original_name: str,\n) -> str\n\x60\x60\x60'});
        const signature = new DOMParser().parseFromString(multiline, 'text/html');
        expect(q(signature, 'details')).to.equal(null);
        expect(qs(signature, 'pre').textContent).to.include('original_name');
        const rendered = plugin.docToHTML({kind:'markdown', value:'```python\ndef run(x: int): return 42\n\ndef run(x: str): return x\n```\n<img src=x onerror=alert(1)>'});
        const markup = new DOMParser().parseFromString(rendered, 'text/html');
        const block = qs(markup, 'pre');
        expect(q(markup, 'img')).to.equal(null);
        expect(qs(markup, 'details summary').textContent).to.equal('Другие сигнатуры · 1');
        expect(qs(markup, 'details code').textContent).to.include('str');
        qs(document, '#flows-cm-tooltip-mount').append(block);
        try {
            expect(new Set(qsa(block, 'span').map(token => getComputedStyle(token).color)).size).to.be.greaterThan(1);
        } finally {
            block.remove();
        }
    });
});
