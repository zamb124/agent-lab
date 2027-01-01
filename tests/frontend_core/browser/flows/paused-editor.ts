import { fixture, html, waitUntil, elementUpdated } from '../helpers/render.js';
import { ensureTokensLoaded, qs, type TestEl } from '../helpers/dom.js';
import { DebugSnapshot } from '../../../../apps/flows/ui/components/editors/flows-debug-inspector.js';
import '../../../../apps/flows/ui/components/editors/flows-code-editor.js';
import type { DebugPause } from '@platform/lib/events/wire/flows.gen.js';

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
