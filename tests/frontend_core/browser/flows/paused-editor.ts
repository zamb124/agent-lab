import { getPlatformBus, CoreEvents } from '@platform/lib/events/index.js';
import { fixture, html, waitUntil, elementUpdated } from '../helpers/render.js';
import { ensureTokensLoaded, q, qs, shadow, type TestEl } from '../helpers/dom.js';
import { DebugSnapshot } from '../../../../apps/flows/ui/components/editors/flows-debug-inspector.js';
import '../../../../apps/flows/ui/components/editors/flows-code-editor.js';
import type { DebugPause } from '@platform/lib/events/wire/flows.gen.js';

export function watchCopies() {
    const copies: unknown[] = [];
    getPlatformBus().subscribeAny(event => {
        if (event.type === CoreEvents.UI_CLIPBOARD_COPY_REQUESTED) copies.push(event.payload);
    });
    return copies;
}

export function pause(): DebugPause {
    return {
        pause_id: 'p', call_id: 'call', stack: ['run'], truncated: false, remaining_ms: 90000, line: 3,
        variables: { total: 20, state: { variables: { ids: [0, false, null, ''] } } },
        values: [
            { path: ['total'], type_name: 'int', status: 'value' },
            { path: ['next_value'], type_name: '', status: 'unassigned' },
            { path: ['state'], type_name: 'State', status: 'value' },
            { path: ['state', 'variables'], type_name: 'dict', status: 'value' },
            { path: ['state', 'variables', 'ids'], type_name: 'list', status: 'value', size: 4 },
            ...['int', 'bool', 'NoneType', 'str'].map((type_name, index) => ({
                path: ['state', 'variables', 'ids', index], type_name, status: 'value' as const,
            })),
        ],
    };
}

export async function mount(language: string, source: string) {
    await ensureTokensLoaded();
    const host = await fixture<TestEl>(html`
        <div style="width:100%;height:420px;display:flex">
            <flows-code-editor fill-parent .language=${language} .value=${source}
                .disableLsp=${true} .debugScope=${'test'}></flows-code-editor>
        </div>`);
    const editor = qs(host, 'flows-code-editor');
    await waitUntil(() => editor._editorView, 'CodeMirror', { timeout: 15000 });
    editor._snapshot = new DebugSnapshot(pause(), language, null);
    await elementUpdated(editor);
    return editor;
}

export async function mountException(suffix = '') {
    const code = [
        'def average(total, count):', '    return total / count', '',
        'def summarize(xs):', '    return average(sum(xs), len(xs))', '',
        'async def run(args, state):', '    return summarize(args["rows"])',
    ].join('\n') + suffix;
    const hash = await crypto.subtle.digest('SHA-256', new TextEncoder().encode(code));
    const revision = 'sha256:' + Array.from(new Uint8Array(hash), byte => byte.toString(16).padStart(2, '0')).join('');
    const editor = await mount('python', code);
    const root = shadow(editor);
    editor._snapshot = null;
    editor.issues = {failure_count: 1, failures: [{error: {
        stage: 'user', service: 'sandbox', message: 'division by zero', exception_type: 'ZeroDivisionError',
        diagnostic: {
            source: {language: 'python', entrypoint: 'run', revision}, kind: 'exception',
            frames: [
                {scope: 'user', function: 'average', role: 'origin', location: {kind: 'range', start: [2, 12], end: [2, 25]}},
                {scope: 'user', function: 'summarize', role: 'caller', location: {kind: 'line', line: 5}},
                {scope: 'user', function: 'run', role: 'caller', location: {kind: 'line', line: 8}},
            ], truncated: false, causes: [],
        },
    }}]};
    await waitUntil(() => q(root, '.cm-exception-line-range'), 'verified range');
    return editor;
}
