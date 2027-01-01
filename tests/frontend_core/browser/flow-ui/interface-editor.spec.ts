/**
 * Редактор интерфейса: каталог из ``GET /flow-ui/schema``, вставка блока из палитры на холст,
 * выделение → панель «Свойства», undo/redo, publish gate и событие ``interface-change``.
 */

import { executeServerCommand, setViewport } from '@web/test-runner-commands';
import { WsTransportError } from '@platform/lib/events/factories/_transport.js';
import { createInterfaceClientTools } from '../../../../apps/flows/ui/components/interface-editor/interface-editor-client-tools.js';
import { acknowledgeDraft, interfaceDraftDirty, readDraft, resolvedInterfaceConfig, writeDraft } from '../../../../apps/flows/ui/components/interface-editor/interface-editor-drafts.js';
import { elementUpdated, expect, fixture, fixtureCleanup, html, oneEvent, waitUntil } from '../helpers/render.js';
import { bootstrapTestBus, resetPlatformState } from '../helpers/reset.js';
import { installFetchMock } from '../helpers/fake-fetch.js';
import { CoreEvents, getPlatformBus, platformFileCreateOp } from '@platform/lib/events/index.js';
import { platformWs } from '@platform/lib/events/effects/ws.effect.js';
import { blockElement } from '@platform/lib/flow-ui/editor/selection.js';
import type { FlowUiDocument } from '../../../../apps/flows/ui/_helpers/interface-editor-domain.js';
import flowsEn from '../../../../core/i18n/translations/en/flows.json' with { type: 'json' };
import schema from '../../../fixtures/flow_ui/schema.json' with { type: 'json' };
import type { InterfaceEditorUiSlice } from '../../../../apps/flows/ui/events/editor.types.js';
import { interfaceEditorSlice } from '../../../../apps/flows/ui/events/resources/interface-editor.resource.js';
import { editorResource } from '../../../../apps/flows/ui/events/resources/editor.resource.js';
import { secretsVariablesResource } from '@platform/lib/events/resources/secrets-variables.resource.js';
import { flowUiSchemaOp } from '../../../../apps/flows/ui/events/resources/flow-ui.resource.js';
import '../../../../apps/flows/ui/components/interface-editor/flows-interface-editor.js';
import '../../../../apps/flows/ui/components/interface-editor/flows-interface-toolbar.js';
import { ensureTokensLoaded, q, qs, qsa, shadow, type TestEl } from '../helpers/dom.js';

const INTERFACE = {
    start_page_id: 'main',
    pages: [{
        page_id: 'main',
        title: 'Заявка',
        blocks: [{ block_id: 'title', type: 'heading', visible_when: null, text: 'Заявка', level: 2 }],
    }],
};

function seedTranslations(bus: ReturnType<typeof bootstrapTestBus>) {
    const locale = bus.getState().i18n.locale;
    const previous = bus.getState().i18n.translations[locale] || {};
    bus.dispatch(CoreEvents.I18N_LOCALE_LOADED, { locale, bundle: { ...previous, flows: flowsEn } }, { source: 'system' });
    bus.dispatch(CoreEvents.I18N_LOCALE_CHANGED, { locale, default_namespace: 'flows' }, { source: 'system' });
}

function editorState() {
    const state = getPlatformBus().getState().flowsInterfaceEditor as InterfaceEditorUiSlice;
    if (!state.history || !state.documentKey || !state.problems) throw new Error('editor has no active document');
    return { ...state, history: state.history, documentKey: state.documentKey, problems: state.problems };
}

function field(blockId: string, name: string, label: string, extra: Record<string, unknown> = {}) {
    return {
        block_id: blockId, type: 'text_input', visible_when: null, field: name, label,
        required: false, error_message: '', action: null, placeholder: '', default: '', pattern: '',
        multiline: false, secret: false, ...extra,
    };
}

const FORM = {
    start_page_id: 'main',
    pages: [{
        page_id: 'main',
        title: 'Регистрация',
        blocks: [
            { block_id: 'title', type: 'heading', visible_when: null, text: 'Регистрация', level: 1 },
            { block_id: 'clip', type: 'video', visible_when: null, url: 'https://example.com/intro.mp4' },
            field('name', 'name', 'Имя'),
            field('email', 'email', 'Email'),
            field('phone', 'phone', 'Телефон'),
            { block_id: 'plan', type: 'select', visible_when: null, field: 'plan', label: 'Тариф', required: false, error_message: '', action: null, options: [{ value: 'a', label: 'A' }], multiple: false, default: null },
            field('note', 'note', 'Комментарий', { multiline: true }),
            { block_id: 'send', type: 'button', visible_when: null, label: 'Зарегистрироваться', action: { name: 'submit', payload: {} }, variant: 'primary' },
        ],
    }],
};

async function mountEditor(document: FlowUiDocument = INTERFACE) {
    const element = await fixture<TestEl>(html`<flows-interface-editor
        .interfaceConfig=${structuredClone(document)}
        .flowId=${'flow-1'}
        .branchId=${'default'}
        style="display:block;width:1280px;height:760px"
    ></flows-interface-editor>`);
    await waitUntil(() => q(element.renderRoot, 'flows-interface-add-panel') !== null, 'editor did not load schema', { timeout: 8000 });
    const canvas = () => q(element.renderRoot, 'platform-flow-ui');
    await waitUntil(() => canvas() !== null && blockElement(canvas(), 'title') !== null, 'canvas did not render', { timeout: 8000 });
    return element;
}

async function showPalette(element: TestEl) {
    getPlatformBus().dispatch('flows/interface_editor/sidebar_tab_set', { tab: 'add' });
    await elementUpdated(element);
    await waitUntil(() => q(element.renderRoot, 'flows-interface-add-panel') !== null, 'palette did not open');
}

function paletteItem(element: TestEl, type: string) {
    const panel = qs(element.renderRoot, 'flows-interface-add-panel');
    const label = (flowsEn.interface_editor as Record<string, string>)[`block_${type}`];
    return [...qsa(panel.renderRoot, 'article.item')].find((item) => item.getAttribute('title') === label);
}

function paletteColumnsItem(element: TestEl, count: number) {
    const panel = qs(element.renderRoot, 'flows-interface-add-panel');
    const label = flowsEn.interface_editor.palette_columns.replace('{count}', String(count));
    return [...qsa(panel.renderRoot, 'article.item')].find((item) => item.getAttribute('title') === label);
}

describe('flows-interface-editor', () => {
    let fetchMock: ReturnType<typeof installFetchMock>;
    let originalWsRequest: typeof platformWs.request;

    beforeEach(() => {
        resetPlatformState();
        globalThis.localStorage.clear();
        const bus = bootstrapTestBus({ factories: [interfaceEditorSlice, editorResource, flowUiSchemaOp, secretsVariablesResource, platformFileCreateOp] });
        bus.dispatch(CoreEvents.AUTH_USER_LOADED, { user: { company_id: 'orchard', user_id: 'author' } });
        seedTranslations(bus);
        originalWsRequest = platformWs.request;
        platformWs.request = async (opts) => {
            if (opts.type === 'flows/flow_ui/schema_requested') {
                return schema;
            }
            return originalWsRequest.call(platformWs, opts);
        };
        fetchMock = installFetchMock();
        fetchMock.respondJson('GET', (url: string) => url.includes('/secrets/api/v1/variables'), { items: [], total: 0, limit: 200, offset: 0 });
        fetchMock.respondJson('POST', (url: string) => url.endsWith('/api/v1/files/uploads'), {
            upload_id: 'up_identity',
            file_id: 'file-agent',
            chunk_size_bytes: 5 * 1024 * 1024,
        });
        fetchMock.respondJson('PUT', (url: string) => url.includes('/api/v1/files/uploads/up_identity/parts/'), { part_number: 1, etag: 'etag-1' });
        fetchMock.respondJson('POST', (url: string) => url.endsWith('/api/v1/files/uploads/up_identity/complete'), {
            file_id: 'file-agent',
            original_name: 'agent.png',
            content_type: 'image/png',
            file_size: 3,
            url: 'https://files.test/agent.png',
            checksum: 'sha256:test',
            is_public: true,
            metadata: {},
            created_at: '2026-01-01T00:00:00Z',
        });
    });

    afterEach(() => {
        platformWs.request = originalWsRequest;
        fetchMock.uninstall();
        fixtureCleanup();
    });

    async function laraDraft() {
        const editor = await mountEditor();
        const ui = editor.useSlice('flows/interface_editor');
        const grammar = editor.useOp('flows/flow_ui_schema');
        const handler = createInterfaceClientTools(ui, () => {
            const state = editorState();
            return editor.isConnected ? {
                key: state.documentKey, flowId: 'flow-1', branchId: 'base', pageId: state.pageId!,
                blockId: state.selectedBlockId!, history: state.history, schema: grammar.lastResult,
            } : null;
        }, key => editor.t(key));
        const call = async (name: string, args: Record<string, unknown>, signal?: AbortSignal) => {
            const [result] = await handler.execute({
                kind: 'client_tools', phase: 'awaiting_device', deadlineAt: null, device: null, question: '',
                calls: [{ name, tool_call_id: 'edit', node_id: 'main',
                    arguments: { flow_id: 'flow-1', branch_id: 'base', ...args } }],
            }, null, 'task', undefined, signal);
            return result!;
        };
        const read = async () => {
            const result = await call('flows_editor_read_interface', { page_id: null, block_types: ['heading'] });
            expect(result.outcome, result.output).to.equal('ok');
            return JSON.parse(result.output!);
        };
        const propose = (revision: string, changes: unknown[], signal?: AbortSignal) =>
            call('flows_editor_propose_interface', { revision, changes }, signal);
        return { handler, editor, read, propose, call };
    }

    async function inlineReview(editor: Awaited<ReturnType<typeof mountEditor>>) {
        await waitUntil(() => !!q(editor.renderRoot, 'platform-draft-review[active]'), 'expected draft review');
        expect(q(document, 'platform-confirm-modal[open]')).to.equal(null);
        return qs(editor.renderRoot, 'platform-draft-review[active]').renderRoot;
    }

    const rename = { op: 'edit_page', page_id: 'main', page: { page_id: 'main', title: 'Orders' } };

    it('reviews a Lara page and nested block batch, then persists a single undoable draft step', async () => {
        const { editor, read, propose } = await laraDraft();
        const key = editorState().documentKey;
        const snapshot = await read();
        expect(snapshot.page).to.deep.equal(INTERFACE.pages[0]);
        expect(snapshot.properties[0].properties.some((item: { name: string }) => item.name === 'text')).to.equal(true);
        const result = propose(snapshot.revision, [
            rename,
            { op: 'create_page', page: { page_id: 'help', title: 'Help', blocks: [{ type: 'section', block_id: 'faq', blocks: [] }] } },
            { op: 'set_start_page', page_id: 'help' },
            { op: 'insert_block', page_id: 'help', container: 'faq', index: null, block: { type: 'heading', block_id: 'intro', text: 'Questions' } },
            { op: 'replace_block', page_id: 'help', block_id: 'intro', block: { type: 'heading', block_id: 'intro', text: 'Answers' } },
        ]);
        const panel = await inlineReview(editor);
        expect(qs(panel, '.review').textContent).to.include('Answers');
        expect(qs(panel, '.review').textContent).to.include('Orders');
        expect(editorState().history.present).to.deep.equal(INTERFACE);
        expect(readDraft(key)).to.equal(null);
        qs(panel, '[data-action="apply"]').click();
        const applied = await result;
        expect(applied.outcome, applied.output).to.equal('ok');
        await waitUntil(() => !!q(editor.renderRoot, '.frame[data-lara-change]'));
        expect(qs(editor.renderRoot, '.draft-feedback').textContent).to.contain('Help');
        const canvas = qs(editor.renderRoot, 'platform-flow-ui');
        await elementUpdated(canvas);
        const actualPage = qs(shadow(canvas), 'flow-ui-page');
        await elementUpdated(actualPage);
        expect(q(actualPage.renderRoot, '[data-render-error]')).to.equal(null);
        expect(blockElement(canvas, 'intro')?.textContent).to.include('Answers');
        expect(editorState().history.past).to.have.length(1);
        expect(editorState().pageId).to.equal('help');
        expect(editorState().selectedBlockId).to.equal('intro');
        const updated = editorState().history.present;
        expect(updated.pages[0]!.blocks).to.deep.equal(INTERFACE.pages[0]!.blocks);
        expect(updated.pages[1]!.blocks[0]!.blocks).to.deep.equal([{ type: 'heading', block_id: 'intro', text: 'Answers' }]);
        expect(readDraft(key)).to.deep.equal(updated);
        editor.undo();
        expect(readDraft(key)).to.deep.equal(INTERFACE);
        expect((await propose(snapshot.revision, [rename])).outcome).to.equal('error');
        editor.redo();
        expect(readDraft(key)).to.deep.equal(updated);
    });

    it('preserves a manual edit on rejection, cancellation and stale confirmation', async () => {
        const { editor, read, propose } = await laraDraft();
        const key = editorState().documentKey;
        const snapshot = await read();
        const rejected = propose(snapshot.revision, [rename]);
        const panel = await inlineReview(editor);
        qs(panel, '[data-action="reject"]').click();
        expect((await rejected).outcome).to.equal('rejected');
        expect(readDraft(key)).to.equal(null);
        expect((await propose(snapshot.revision, [rename])).outcome).to.equal('error');
        const abort = new AbortController();
        const cancelled = propose((await read()).revision, [rename], abort.signal);
        await inlineReview(editor);
        abort.abort();
        expect((await cancelled).outcome).to.equal('cancelled');
        expect(editorState().history.past).to.have.length(0);
        const stale = propose((await read()).revision, [rename]);
        await inlineReview(editor);
        paletteItem(editor, 'heading')!.click();
        const manual = editorState().history.present;
        expect((await stale).outcome).to.equal('error');
        expect(readDraft(key)).to.deep.equal(manual);
        expect((await read()).page).to.deep.equal(manual.pages[0]);
    });

    it('refuses other branches, invalid batches, changing selection and preview mode', async () => {
        const { handler, read, propose, call } = await laraDraft();
        expect((await call('flows_editor_read_interface', { branch_id: 'other', block_types: [] })).outcome).to.equal('error');
        const snapshot = await read();
        const broken = await propose(snapshot.revision, [rename, {
            op: 'insert_block', page_id: 'main', container: 'page', index: null,
            block: { type: 'link', block_id: 'more', page_id: 'missing', label: 'Link', url: '' },
        }]);
        expect(broken.output).to.include('link_page_missing');
        expect(editorState().history.past).to.have.length(0);
        getPlatformBus().dispatch('flows/interface_editor/block_selected', { blockId: 'title' });
        expect((await propose(snapshot.revision, [rename])).outcome).to.equal('error');
        getPlatformBus().dispatch('flows/interface_editor/preview_set', { preview: true });
        expect(handler.clientToolNames).to.deep.equal([]);
    });

    it('keeps a concurrent draft from another tab and rejects expired calls', async () => {
        const { handler, read, propose } = await laraDraft();
        const snapshot = await read();
        const key = editorState().documentKey;
        const elsewhere = { ...INTERFACE, pages: [{ ...INTERFACE.pages[0], title: 'Other tab' }] };
        writeDraft(key, elsewhere);
        expect((await propose(snapshot.revision, [rename])).outcome).to.equal('error');
        expect(readDraft(key)).to.deep.equal(elsewhere);
        expect(editorState().history.past).to.have.length(0);
        const [expired] = await handler.execute({
            kind: 'client_tools', phase: 'awaiting_device', deadlineAt: new Date(0).toISOString(), device: null, question: '',
            calls: [{ name: 'flows_editor_read_interface', tool_call_id: 'late', node_id: 'main', arguments: {} }],
        }, null, 'task');
        expect(expired!.outcome).to.equal('cancelled');
    });

    it('moves focus between editable pages and leaves the menu keyboard controls alone', async () => {
        const pages = ['one', 'two', 'three'].map(page_id => ({ page_id, title: page_id, blocks: [] }));
        const selected: string[] = [];
        const strip = await fixture<HTMLElement>(html`<flows-interface-pages-tabs
            .document=${{ pages, start_page_id: 'one' }} .pageId=${'one'}
            @page-select=${(event: CustomEvent<{ pageId: string }>) => selected.push(event.detail.pageId)}
        ></flows-interface-pages-tabs>`);
        const root = strip.shadowRoot!;
        const tabs = root.querySelectorAll<HTMLElement>('[role="tab"]');
        expect(Array.from(tabs, tab => tab.tabIndex)).to.deep.equal([0, -1, -1]);
        const keydown = (key: string) => new KeyboardEvent('keydown', { key, bubbles: true, cancelable: true });
        tabs.item(0).dispatchEvent(keydown('ArrowLeft'));
        expect(root.activeElement).to.equal(tabs.item(2));
        tabs.item(2).dispatchEvent(keydown('Home'));
        tabs.item(0).dispatchEvent(keydown('ArrowRight'));
        tabs.item(1).dispatchEvent(keydown('End'));
        qs(tabs.item(2), '.kebab').dispatchEvent(keydown('Enter'));
        expect(selected).to.deep.equal(['three', 'one', 'two', 'three']);
    });

    it('offers retry when schema loading fails and preserves the document', async () => {
        const request = platformWs.request;
        platformWs.request = async () => { throw new WsTransportError('offline', 'unavailable'); };
        const el = await fixture<TestEl>(html`<flows-interface-editor
            .interfaceConfig=${structuredClone(INTERFACE)} flowid="flow-1" branchid="default"
        ></flows-interface-editor>`);
        await waitUntil(() => q(el.renderRoot, '[data-action="retry-schema"]') !== null, 'retry');
        platformWs.request = request;
        qs(el.renderRoot, '[data-action="retry-schema"]').click();
        await waitUntil(() => q(el.renderRoot, 'flows-interface-add-panel') !== null, 'loaded');
        expect(editorState().history.present).to.deep.equal(INTERFACE);
    });

    it('shows the block palette with readable actions next to the preview', async () => {
        await ensureTokensLoaded();
        await setViewport({ width: 1310, height: 790 });
        const editor = await mountEditor();
        const panel = qs(editor.renderRoot, 'flows-interface-add-panel');
        const items = qsa(panel.renderRoot, 'article.item');
        expect(items.length).to.be.greaterThan(0);
        expect(items.every(item => item.title.trim().length > 0)).to.equal(true);
        expect(panel.scrollWidth).to.equal(panel.clientWidth);
        await executeServerCommand('review-screenshot', { path: '/tmp/linnex-interface-palette.png' });
    });

    it('opens the published document, inserts a palette block on the canvas and selects it', async () => {
        const element = await mountEditor();
        expect(editorState().documentKey).to.equal(JSON.stringify(['orchard', 'author', 'flow-1', 'default']));
        expect(editorState().history.present).to.deep.equal(INTERFACE);

        paletteItem(element, 'text_input')!.click();
        await elementUpdated(element);
        const canvas = qs(element.renderRoot, 'platform-flow-ui');
        await waitUntil(() => blockElement(canvas, 'text-input') !== null, 'inserted block did not render');

        const state = editorState();
        expect(state!.selectedBlockId).to.equal('text-input');
        expect(state!.sidebarTab).to.equal('properties');
        expect(state!.history.present.pages[0]!.blocks.map((block: { type: string; block_id: string }) => block.block_id)).to.deep.equal(['title', 'text-input']);
        expect(state!.history.present.pages[0]!.blocks[1]).to.include({ type: 'text_input', field: 'text_input' });
        await waitUntil(() => q(element.renderRoot, 'flows-interface-properties-panel') !== null, 'properties panel did not open');
        await waitUntil(() => q(element.renderRoot, '.selection') !== null, 'selection chrome did not render');
    });

    it('compares the active interface draft with its own branch for Lara and publishing', async () => {
        const editor = await mountEditor();
        const flow = { interface: FORM, branches: { review: { interface: INTERFACE } } };
        const published = resolvedInterfaceConfig(flow, 'review');
        const key = editorState().documentKey;
        expect(resolvedInterfaceConfig(flow, 'base')).to.equal(FORM);
        expect(published).to.equal(INTERFACE);
        expect(interfaceDraftDirty(editorState(), key, published)).to.equal(false);
        paletteItem(editor, 'button')!.click();
        await elementUpdated(editor);
        expect(interfaceDraftDirty(editorState(), key, published)).to.equal(true);
        expect(interfaceDraftDirty(editorState(), 'another-document', published)).to.equal(false);
    });

    it('undoes and redoes the draft history and keeps it in local storage', async () => {
        const element = await mountEditor();
        paletteItem(element, 'button')!.click();
        await elementUpdated(element);
        expect(editorState().history.past).to.have.length(1);

        element.undo();
        await elementUpdated(element);
        expect(editorState().history.present).to.deep.equal(INTERFACE);
        expect(readDraft(editorState().documentKey)).to.deep.equal(INTERFACE);
        element.redo();
        await elementUpdated(element);
        expect(editorState().history.present.pages[0]!.blocks).to.have.length(2);

        const key = editorState().documentKey;
        const submitted = editorState().history.present;
        expect(element.commitDraft()).to.equal(true);
        expect(readDraft(key)).to.deep.equal(submitted);
        writeDraft(key, INTERFACE);
        acknowledgeDraft(key, submitted);
        expect(readDraft(key)).to.deep.equal(INTERFACE);
        acknowledgeDraft(key, INTERFACE);
        expect(readDraft(key)).to.equal(null);
    });

    it('blocks publish while inputs have no action and publishes a valid draft', async () => {
        const element = await mountEditor();
        paletteItem(element, 'text_input')!.click();
        await elementUpdated(element);
        await waitUntil(() => editorState().problems.some((problem) => problem.code === 'inputs_without_action'), 'publish gate did not report');
        expect(q(element.renderRoot, '.problems')).to.equal(null);
        expect(element.commitDraft()).to.equal(false);

        await showPalette(element);
        expect(editorState().sidebarTab).to.equal('add');
        paletteItem(element, 'button')!.click();
        await elementUpdated(element);
        await waitUntil(() => editorState().problems.length === 0, 'problems did not clear');

        const published = oneEvent(element, 'interface-change');
        expect(element.commitDraft()).to.equal(true);
        const { detail } = await published;
        expect(detail.config.pages[0]!.blocks.map((block: { type: string; block_id: string }) => block.type)).to.deep.equal(['heading', 'text_input', 'button']);
    });

    it('publishes an inserted html block with its source', async () => {
        const element = await mountEditor();
        paletteItem(element, 'html')!.click();
        await elementUpdated(element);
        const canvas = qs(element.renderRoot, 'platform-flow-ui');
        await waitUntil(() => blockElement(canvas, 'html') !== null, 'html block did not render');
        const published = oneEvent(element, 'interface-change');
        expect(element.commitDraft()).to.equal(true);
        const { detail } = await published;
        const inserted = detail.config.pages[0]!.blocks.find((block: { type: string; block_id: string }) => block.type === 'html');
        expect(inserted.source).to.equal(flowsEn.interface_editor.default_text_html_source);
        expect(inserted.fields).to.deep.equal(['items']);
    });

    it('opens the html editor from the canvas menu with the block source', async () => {
        const element = await mountEditor();
        paletteItem(element, 'html')!.click();
        await elementUpdated(element);
        const canvas = qs(element.renderRoot, 'platform-flow-ui');
        await waitUntil(() => blockElement(canvas, 'html') !== null, 'html block did not render');
        await waitUntil(() => q(element.renderRoot, '.kebab') !== null, 'selection menu missing');
        const opened: { kind: string; props: Record<string, unknown> }[] = [];
        element.openModal = (kind: string, props: Record<string, unknown>) => { opened.push({ kind, props }); };
        qs(element.renderRoot, '.kebab').click();
        await elementUpdated(element);
        qs(element.renderRoot, 'platform-menu').dispatchEvent(new CustomEvent('menu-select', { detail: { id: 'edit_html' }, bubbles: true, composed: true }));
        const dialog = opened[0];
        if (!dialog || typeof dialog.props.onApply !== 'function') throw new Error('Missing editor action');
        expect(dialog.kind).to.equal('flows.interface_html_editor');
        expect(dialog.props.source).to.equal(flowsEn.interface_editor.default_text_html_source);
        dialog.props.onApply('<p>from-menu</p>');
        await elementUpdated(element);
        expect(editorState().history.present.pages[0]!.blocks.find((block: { type: string; block_id: string }) => block.type === 'html')?.source).to.equal('<p>from-menu</p>');
    });

    it('uploads an agent identity icon and writes the file URL into the draft', async () => {
        const element = await mountEditor();
        paletteItem(element, 'agent_identity')!.click();
        await elementUpdated(element);
        await waitUntil(() => q(element.renderRoot, 'flows-interface-properties-panel') !== null, 'properties did not open');
        const panel = q(element.renderRoot, 'flows-interface-properties-panel');
        await waitUntil(() => q(panel!.renderRoot, '[data-role="image-input"]') !== null, 'image picker missing');
        const input = q(panel!.renderRoot, '[data-role="image-input"]');
        const file = new File([new Uint8Array([1, 2, 3])], 'agent.png', { type: 'image/png' });
        const transfer = new DataTransfer();
        transfer.items.add(file);
        input!.files = transfer.files;
        input!.dispatchEvent(new Event('change', { bubbles: true }));
        await waitUntil(() => {
            const identity = editorState().history.present.pages[0]!.blocks.find((block: { type: string; block_id: string }) => block.type === 'agent_identity');
            return identity !== undefined && identity.image_url === 'https://files.test/agent.png';
        }, 'image_url was not committed');
        const init = fetchMock.calls.find((call) => call.method === 'POST' && call.url.endsWith('/api/v1/files/uploads'));
        expect(init).to.exist;
        if (typeof init?.init.body !== 'string') throw new Error('Missing upload request body');
        const body = JSON.parse(init.init.body);
        expect(body.spec.source_kind).to.equal('flow_asset');
        expect(body.spec.post_create.is_public).to.equal(true);
    });

    it('inserts a palette block into the selected columns cell', async () => {
        const element = await mountEditor();
        paletteColumnsItem(element, 2)!.click();
        await elementUpdated(element);
        await waitUntil(() => editorState().history.present.pages[0]!.blocks.some((block: { type: string; block_id: string }) => block.type === 'columns'), 'columns did not insert');
        expect(editorState().selectedBlockId).to.equal('columns');
        expect(editorState().sidebarTab).to.equal('add');
        paletteItem(element, 'heading')!.click();
        await elementUpdated(element);
        await waitUntil(() => {
            const columns = editorState().history.present.pages[0]!.blocks.find((block: { type: string; block_id: string }) => block.type === 'columns');
            return Array.isArray(columns?.columns) && columns.columns[0].blocks.some((block: { type: string; block_id: string }) => block.type === 'heading');
        }, 'heading did not land in the first column');
        const columns = editorState().history.present.pages[0]!.blocks.find((block: { type: string; block_id: string }) => block.type === 'columns');
        if (!Array.isArray(columns?.columns)) throw new Error('Missing column blocks');
        expect(columns.columns[0].blocks.map((block: { type: string; block_id: string }) => block.block_id)).to.deep.equal(['heading']);
        expect(columns.columns[1].blocks).to.deep.equal([]);
        expect(editorState().history.present.pages[0]!.blocks.map((block: { type: string; block_id: string }) => block.block_id)).to.deep.equal(['title', 'columns']);
    });

    it('opens a newly added page on the canvas without throwing', async () => {
        const element = await mountEditor();
        qs(element.renderRoot, 'flows-interface-pages-tabs').dispatchEvent(new CustomEvent('page-command', { detail: { command: 'add' } }));
        await elementUpdated(element);
        await waitUntil(() => editorState().pageId === 'page-2', 'editor did not select the new page');
        const canvas = q(element.renderRoot, 'platform-flow-ui');
        await waitUntil(() => canvas!.store.pageId === 'page-2', 'canvas did not follow page-2');
        expect(canvas!.getAttribute('page-id')).to.equal('page-2');
        expect(canvas!.store.page('page-2')).to.not.equal(null);
        expect(editorState().history.present.pages[1]?.show_title).to.equal(false);
    });

    it('starts a live test chat with base-url when preview is on', async () => {
        fetchMock.respondJson('GET', (url: string) => url.includes('/flows/api/v1/flow-1/interface'), {
            flow_id: 'flow-1',
            branch_id: 'default',
            document: INTERFACE,
            viewer: { can_edit_flow: true, can_interact: true, can_share: false, auth_mode: 'platform' },
            look: null,
            capabilities: { cancel: true, files: false, voice: false },
            flow_identity: { title: 'Flow', image_url: null },
        });
        const element = await mountEditor();
        await element.setCanvasPreview(true);
        await elementUpdated(element);
        const canvas = qs(element.renderRoot, 'platform-flow-ui');
        expect(canvas.hasAttribute('editing')).to.equal(false);
        expect(canvas.getAttribute('base-url')).to.equal('/flows');
        expect(canvas.profile).to.equal('editor_test');
        await waitUntil(() => canvas._status === 'ready', 'test chat did not open the interface');
        expect(canvas.client).to.not.equal(null);
        expect(blockElement(canvas, 'title')).to.not.equal(null);
    });

    it('keeps an inserted html block visible in the live test frame', async () => {
        fetchMock.respondJson('GET', (url: string) => url.includes('/flows/api/v1/flow-1/interface'), {
            flow_id: 'flow-1',
            branch_id: 'default',
            document: INTERFACE,
            viewer: { can_edit_flow: true, can_interact: true, can_share: false, auth_mode: 'platform' },
            look: null,
            capabilities: { cancel: true, files: false, voice: false },
            flow_identity: { title: 'Flow', image_url: null },
        });
        const element = await mountEditor();
        paletteItem(element, 'html')!.click();
        await elementUpdated(element);
        await waitUntil(() => blockElement(q(element.renderRoot, 'platform-flow-ui'), 'html') !== null, 'html block did not insert');
        await element.setCanvasPreview(true);
        await elementUpdated(element);
        const canvas = qs(element.renderRoot, 'platform-flow-ui');
        expect(canvas.hasAttribute('editing')).to.equal(false);
        await waitUntil(() => canvas._status === 'ready', 'test chat did not open the interface');
        await waitUntil(() => blockElement(canvas, 'html') !== null, 'html block disappeared in test');
        const host = q(blockElement(canvas, 'html')!, 'flow-ui-html-block');
        await waitUntil(() => host!.getBoundingClientRect().height > 80, 'html block collapsed in test', { timeout: 4000 });
        const frame = qs(element.renderRoot, '.frame').getBoundingClientRect();
        const box = host!.getBoundingClientRect();
        expect(box.top).to.be.at.least(frame.top - 2);
        expect(box.bottom).to.be.at.most(frame.bottom + 2);
        expect(canvas.store.document.pages[0]!.blocks.some((block: { type: string; block_id: string }) => block.type === 'html')).to.equal(true);
    });

    it('grows the white frame with the form instead of clipping the last button', async () => {
        const element = await mountEditor(FORM!);
        const canvas = qs(element.renderRoot, 'platform-flow-ui');
        await waitUntil(() => blockElement(canvas, 'send') !== null, 'form did not render');
        const frame = q(element.renderRoot, '.frame');
        const last = blockElement(canvas, 'send')!.getBoundingClientRect();
        const card = frame!.getBoundingClientRect();
        expect(last.bottom).to.be.at.most(card.bottom + 2);
        expect(card.height).to.be.above(480);
        const video = qs(blockElement(canvas, 'clip')!, 'video');
        expect(video.getBoundingClientRect().width).to.be.above(520);
    });

    it('aligns the selected block from the selection chrome', async () => {
        const element = await mountEditor();
        const canvas = qs(element.renderRoot, 'platform-flow-ui');
        const title = blockElement(canvas, 'title') as TestEl;
        const radius = getComputedStyle(title).borderRadius;
        expect(radius).to.equal('8px');
        title.click();
        await elementUpdated(element);
        await waitUntil(() => q(element.renderRoot, '.selection .align') !== null, 'selection chrome did not render');
        expect(getComputedStyle(blockElement(canvas, 'title')!).borderRadius).to.equal(radius);
        const alignment = qs(element.renderRoot, '.selection .align');
        for (const button of alignment.querySelectorAll('button')) {
            const rect = button.getBoundingClientRect();
            expect(rect.width).to.be.greaterThan(0);
            expect(rect.height).to.be.closeTo(rect.width, 0.5);
            expect(getComputedStyle(button).borderRadius).to.equal('9999px');
        }
        qs(alignment, '[data-align="center"]').click();
        await waitUntil(() => editorState().history.present.pages[0]!.blocks[0]!.align === 'center', 'align did not commit');
        await waitUntil(() => (blockElement(canvas, 'title') as TestEl)?.dataset.align === 'center', 'canvas did not apply align');
        expect(q(element.renderRoot, '.resize-e')).to.not.equal(null);
    });

    it('selects a narrow centered button by clicking the visible control', async () => {
        const document = {
            start_page_id: 'main',
            pages: [{
                page_id: 'main',
                title: 'Шаг',
                blocks: [
                    { block_id: 'title', type: 'heading', visible_when: null, text: 'Шаг', level: 2 },
                    {
                        block_id: 'next', type: 'button', visible_when: null, label: 'Далее',
                        action: { name: 'submit', payload: {} }, variant: 'secondary',
                        span: 1, align: 'center', valign: 'start',
                    },
                ],
            }],
        };
        const element = await mountEditor(document!);
        const canvas = qs(element.renderRoot, 'platform-flow-ui');
        await waitUntil(() => blockElement(canvas, 'next') !== null, 'button did not render');
        const block = blockElement(canvas, 'next');
        const visible = qs(block!, '.fu-button').getBoundingClientRect();
        const hit = (block!.getRootNode() as Document).elementFromPoint(visible.left + visible.width / 2, visible.top + visible.height / 2);
        expect(hit).to.equal(block);
        hit!.dispatchEvent(new MouseEvent('click', { bubbles: true, composed: true }));
        await waitUntil(() => editorState().selectedBlockId === 'next', 'button click did not select the block');
        await waitUntil(() => q(element.renderRoot, '.selection') !== null, 'selection chrome did not render');
        const frame = qs(element.renderRoot, '.selection').getBoundingClientRect();
        expect(frame.width).to.be.at.least(visible.width - 2);
    });

    it('does not render a second publish or status chip; contextual toolbar has no primary', async () => {
        const element = await mountEditor();
        expect(q(element.renderRoot, 'flows-interface-toolbar')).to.equal(null);
        expect(q(element.renderRoot, '.status')).to.equal(null);
        expect(q(element.renderRoot, '.problems')).to.equal(null);

        const toolbar = await fixture<TestEl>(html`<flows-interface-toolbar></flows-interface-toolbar>`);
        await elementUpdated(toolbar);
        expect(q(toolbar.renderRoot, '.status')).to.equal(null);
        expect(toolbar.renderRoot.textContent).to.not.contain(flowsEn.interface_editor.publish);
        expect(toolbar.renderRoot.textContent).to.contain(flowsEn.interface_editor.preview);
    });
});
