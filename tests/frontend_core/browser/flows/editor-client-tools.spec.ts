/**
 * Editor client tools против живого редактора: handler из реального <flows-node-ai-helper>
 * (useOp-контроллер flows/editor, не unit-double) читает выделение из slice, двигает viewBox
 * через reducer и выставляет multiSelection живыми transition'ами состояния.
 */

import type { FlowsNodeAiHelper } from '../../../../apps/flows/ui/components/editor/flows-node-ai-helper.js';
import { createFlowsEditorClientTools } from '../../../../apps/flows/ui/components/editor/flows-editor-client-tools.js';
import { agentFeedback } from '../../../../apps/flows/ui/components/editor/flows-node-draft.js';
import { asObject } from '../../../../apps/flows/ui/_helpers/flows-resolvers.js';
import { buildSendMessageBody } from '@platform/lib/a2a/a2a-codec.js';
import type { PlatformFlowUI } from '@platform/lib/flow-ui/components/platform-flow-ui.js';
import { q, qs } from '../helpers/dom.js';
import { fixture, fixtureCleanup, html, expect, waitUntil, elementUpdated } from '../helpers/render.js';
import { resetPlatformState } from '../helpers/reset.js';
import { bootstrapFlowsEditor } from '../../helpers/flows-dataflow-fixtures.js';
import '../../../../apps/flows/ui/components/editor/flows-node-ai-helper.js';
import type { ClientToolsInterruptWire } from '@platform/lib/a2a/client-tools.js';

function seedEditorWithPositions(bus: { dispatch: (type: string, payload: unknown) => void }, kind: string) {
    bus.dispatch('flows/editor/flow_loaded', {
        branchId: 'default',
        flow: {
            flow_id: 'flow_editor_ct',
            name: 'Editor client tools',
            entry: 'n1',
            nodes: {
                n1: { node_type: kind, name: 'One', pos_x: 1000, pos_y: 500 },
                n2: { node_type: 'code', name: 'Two', pos_x: 1400, pos_y: 500 },
                n3: { node_type: 'code', name: 'Three', pos_x: 600, pos_y: 500 },
            },
            edges: [
                { from_node: 'n3', to_node: 'n1' },
                { from_node: 'n1', to_node: 'n2' },
            ],
        },
    });
}

function interruptOf(calls: Array<{ name: string; arguments?: Record<string, unknown> }>): ClientToolsInterruptWire {
    return {
        kind: 'client_tools',
        question: 'q',
        phase: 'executing',
        device: null,
        deadlineAt: null,
        calls: calls.map((call, index) => ({
            tool_call_id: `tc-${index}`,
            name: call.name,
            arguments: call.arguments ?? {},
            node_id: 'main',
        })),
    };
}

function tools(el: HTMLElement) {
    const handler = el.shadowRoot?.querySelector<PlatformFlowUI>('platform-flow-ui')?.clientToolsHandler;
    if (!handler) throw new Error('Expected editor tools');
    return handler;
}

describe('flows editor client tools — живой редактор', () => {
    beforeEach(() => resetPlatformState());
    afterEach(() => {
        fixtureCleanup();
    });

    async function mountHelper(kind = 'code') {
        const { bus, getState } = bootstrapFlowsEditor();
        seedEditorWithPositions(bus, kind);
        const el = await fixture<FlowsNodeAiHelper>(html`
            <flows-node-ai-helper flow-id="flow_editor_ct" branch-id="default" node-id="n1"></flows-node-ai-helper>
        `);
        return { el, bus, getState };
    }

    const groups = {
        code_helper: ['code', 'map'],
        node_helper: ['datasource', 'llm_node', 'flow', 'remote_flow', 'code_agent', 'external_api',
            'mcp', 'channel', 'hitl_node', 'reflection', 'resource'],
    };
    for (const [branch, kinds] of Object.entries(groups)) {
        for (const kind of kinds) {
            it(`передаёт цель ${kind} в сообщение Lara`, async () => {
                const { el } = await mountHelper(kind);
                const chat = el.shadowRoot?.querySelector<PlatformFlowUI>('platform-flow-ui');
                if (!chat?.getExtraMetadataVariables) throw new Error('Node context is required');
                const body = buildSendMessageBody(
                    { role: 'ROLE_USER', messageId: 'question', parts: [{ text: 'Объясни этот шаг' }] },
                    { branchId: chat.branchId, variables: await chat.getExtraMetadataVariables() },
                );
                expect(body.params.metadata).to.have.property('branch', branch);
                expect(body.params.metadata).to.have.property('variables').that.includes({
                    flow_id: 'flow_editor_ct', node_id: 'n1', node_type: kind, assistant_branch_id: branch,
                });
            });
        }
    }

    it('handler заявляет editor tool names и deviceName=null', async () => {
        const { el } = await mountHelper();
        const handler = tools(el);
        expect(handler.deviceName).to.equal(null);
        expect(handler.clientToolNames).to.deep.equal([
            'flows_editor_get_selection',
            'flows_editor_focus_node',
            'flows_editor_highlight_dataflow',
            'flows_get_node', 'flows_list_nodes', 'flows_read_context', 'flows_patch_node',
        ]);
    });

    it('сохраняет инспектор Lara при обновлении графа и закрывает его при удалении ноды', async () => {
        const { bus, getState } = await mountHelper();
        bus.dispatch('flows/editor/node_selected', { nodeId: 'n1' });
        seedEditorWithPositions(bus, 'code');
        const refreshed = getState().flowsEditor;
        expect(refreshed.openNodePanelIds).to.deep.equal(['n1']);
        expect(refreshed.selectedNodeId).to.equal('n1');
        expect(refreshed.panelOpen).to.equal(true);
        bus.dispatch('flows/editor/flow_loaded', {
            branchId: 'default',
            flow: { flow_id: 'flow_editor_ct', name: 'Editor client tools', nodes: {}, edges: [] },
        });
        const empty = getState().flowsEditor;
        expect(empty.openNodePanelIds).to.deep.equal([]);
        expect(empty.selectedNodeId).to.equal(null);
        expect(empty.panelOpen).to.equal(false);
    });

    it('get_selection читает выделение из живого slice после node_selected', async () => {
        const { el, bus } = await mountHelper();
        bus.dispatch('flows/editor/multi_selection_changed', { nodeIds: ['n1', 'n2'] });
        const handler = tools(el);
        const results = await handler.execute(interruptOf([{ name: 'flows_editor_get_selection' }]), null);
        expect(results[0]!.outcome).to.equal('ok');
        const output = JSON.parse(String(results[0]!.output));
        expect(output.flow_id).to.equal('flow_editor_ct');
        expect(output.multi_selection).to.deep.equal(['n1', 'n2']);
    });

    it('focus_node двигает viewBox живым reducer и выбирает ноду', async () => {
        const { el, getState } = await mountHelper();
        const before = getState().flowsEditor.viewBox;
        const handler = tools(el);
        const results = await handler.execute(interruptOf([{ name: 'flows_editor_focus_node', arguments: { node_id: 'n2' } }]), null);
        expect(results[0]!.outcome).to.equal('ok');
        const slice = getState().flowsEditor;
        expect(slice.selectedNodeId).to.equal('n2');
        expect(slice.viewBox.x).to.not.equal(before.x);
        // Центрирование: pos_x + NODE_W/2 - w/2 с сохранением zoom.
        expect(slice.viewBox.w).to.equal(before.w);
        if (typeof before.w !== 'number') throw new Error('Expected numeric canvas width');
        expect(slice.viewBox.x).to.equal(1400 + 100 - before.w / 2);
    });

    it('highlight_dataflow выставляет multiSelection ноды и соседей живым reducer', async () => {
        const { el, getState } = await mountHelper();
        const handler = tools(el);
        await handler.execute(interruptOf([{ name: 'flows_editor_focus_node', arguments: { node_id: 'n1' } }]), null);
        const results = await handler.execute(interruptOf([{ name: 'flows_editor_highlight_dataflow', arguments: { node_id: 'n1' } }]), null);
        expect(results[0]!.outcome).to.equal('ok');
        const slice = getState().flowsEditor;
        expect(slice.multiSelection).to.deep.equal(['n1', 'n3', 'n2']);
        expect(slice.propertyPanelLayouts.n1).to.include({ collapsed: true });
        const output = JSON.parse(String(results[0]!.output));
        expect(output.upstream).to.deep.equal(['n3']);
        expect(output.downstream).to.deep.equal(['n2']);
    });

    it('отклоняет посторонние инструменты и запросы без ноды', async () => {
        const { el } = await mountHelper();
        const results = await tools(el).execute(interruptOf([
            { name: 'local_command' }, { name: 'flows_editor_focus_node' },
        ]), null, 'turn');
        expect(results.map(item => item.outcome)).to.deep.equal(['error', 'error']);
        expect(results[1]!.output).to.contain('node_id');
    });

    it('missing node — error result без throw, slice не тронут', async () => {
        const { el, getState } = await mountHelper();
        const before = getState().flowsEditor.selectedNodeId;
        const handler = tools(el);
        const results = await handler.execute(interruptOf([{ name: 'flows_editor_focus_node', arguments: { node_id: 'ghost' } }]), null);
        expect(results[0]!.outcome).to.equal('error');
        expect(String(results[0]!.output)).to.contain('ghost');
        expect(getState().flowsEditor.selectedNodeId).to.equal(before);
    });

    async function openDraft() {
        const { bus, el, getState } = await mountHelper();
        const code = 'async def run(args, state): return 42';
        const change = (source: string) => bus.dispatch('flows/editor/branch_data_updated', { data: {
            nodes: { n1: { node_type: 'code', code: source, language: 'python', headers: { secret: 'private' } },
                n2: { node_type: 'code', code: 'unrelated' } }, edges: [], entry: 'n1',
        } });
        change(code);
        bus.dispatch('flows/editor/node_selected', { nodeId: 'n1' });
        await elementUpdated(el);
        const handler = tools(el);
        const target = { flow_id: 'flow_editor_ct', branch_id: 'base', node_id: 'n1' };
        async function send(name: string, args: Record<string, unknown> = {}, task = 'turn', signal?: AbortSignal) {
            const [r] = await handler.execute(interruptOf([{ name, arguments: { ...target, ...args } }]), null, task, undefined, signal);
            return r!;
        }
        const targetNode = asObject(getState().flowsEditor.branchData?.nodes).n1;
        await fixture(html`<platform-draft-review .revision=${targetNode}></platform-draft-review>`);
        const read = await send('flows_get_node');
        expect(read.outcome, read.output).to.equal('ok');
        const snapshot = JSON.parse(read.output!);
        const proposal = { revision: snapshot.revision, patch: { code: 'return 99' } };
        return { bus, el, getState, code, snapshot, send, proposal, change };
    }

    async function inlineReview() {
        await waitUntil(() => !!q(document, 'platform-draft-review[active]'), 'expected inline review');
        expect(q(document, 'platform-confirm-modal[open]')).to.equal(null);
        return qs(document, 'platform-draft-review[active]').renderRoot;
    }

    it('проверяет область, ревизию, ход и состав правки настроек агента', async () => {
        const { bus, el, getState } = await mountHelper();
        const editor = el.useOp('flows/editor');
        const target = { flow_id: 'flow_editor_ct', branch_id: 'base' };
        const graph = createFlowsEditorClientTools(editor, () => ({ flowId: target.flow_id, branchId: 'default' }), key => key);
        expect(graph.clientToolNames).to.include('flows_patch_flow');
        expect(tools(el).clientToolNames).not.to.include('flows_patch_flow');
        const send = async (name: string, args: Record<string, unknown>, task = 'turn') => {
            const [reply] = await graph.execute(interruptOf([{ name, arguments: { ...target, ...args } }]), null, task);
            return reply!;
        };
        const read = async () => {
            const result = await send('flows_read_context', {});
            expect(result.outcome).to.equal('ok');
            const fields = JSON.parse(result.output!);
            expect(fields.flow).not.to.have.property('variables');
            expect(fields.flow_revision).to.be.a('string');
            expect(fields).not.to.have.property('revision');
            return { revision: fields.flow_revision, patch: { name: 'План', description: 'На неделю', tags: ['план'] } };
        };
        const draft = await read();
        const patch = 'flows_patch_flow';
        expect((await send(patch, draft, 'another')).outcome).to.equal('error');
        for (const invalid of [{ name: '  ' }, { tags: [123] }, { variables: {} }, { nodes: {} }]) {
            expect((await send(patch, { ...draft, patch: invalid })).outcome).to.equal('error');
        }
        const config = getState().flowsEditor.flowConfig;
        await fixture(html`<platform-draft-review .revision=${config}></platform-draft-review>`);
        const pending = send(patch, draft);
        const root = await inlineReview();
        expect(qs(root, '.review').textContent).to.include('На неделю');
        bus.dispatch('flows/editor/name_set', { name: 'Ручная правка' });
        qs(root, '[data-action="apply"]').click();
        expect((await pending).outcome).to.equal('error');
        expect(getState().flowsEditor.flowConfig?.name).to.equal('Ручная правка');
        expect((await send(patch, draft)).outcome).to.equal('error');
        const next = await read();
        await fixture(html`<platform-draft-review .revision=${getState().flowsEditor.flowConfig}></platform-draft-review>`);
        const accept = send(patch, next);
        qs(await inlineReview(), '[data-action="apply"]').click();
        expect((await accept).output).to.contain('applied_to_draft');
        expect(editor.state.flowConfig).to.deep.include(next.patch);
        const feedback = agentFeedback(editor);
        expect(feedback?.renamed).to.equal(true);
        bus.dispatch('flows/editor/name_set', { name: 'Новый план' });
        feedback?.undo();
        expect(editor.state.flowConfig?.name).to.equal('Новый план');
        expect(agentFeedback(editor)).to.equal(undefined);
    });

    it('читает код черновика только по запросу и применяет подтверждённую правку с отменой', async () => {
        const { bus, el, getState, code, snapshot, send, proposal } = await openDraft();
        const chat = el.shadowRoot!.querySelector<PlatformFlowUI>('platform-flow-ui')!;
        const variables = await chat.getExtraMetadataVariables!();
        expect(variables).to.include({ editor_dirty: true, node_language: 'python', branch_node_count: 2 });
        expect(JSON.stringify(variables)).not.to.include(code);
        expect(snapshot.node.code).to.equal(code);
        expect(JSON.stringify(snapshot)).not.to.include('private').and.not.to.include('unrelated');
        const index = await send('flows_list_nodes', { node_id: null });
        expect(index.output).not.to.include(code).and.not.to.include('unrelated');
        const before = getState().flowsEditor.branchData;
        const pending = send('flows_patch_node', proposal);
        const root = await inlineReview();
        expect(qs(root, '.review').textContent).to.include(code).and.to.include('return 99');
        expect(getState().flowsEditor.branchData).to.equal(before);
        qs(root, '[data-action="apply"]').click();
        const applied = await pending;
        expect(applied.output).to.include('applied_to_draft');
        expect(getState().flowsEditor.branchData?.nodes).to.deep.include({ n1: {
            node_type: 'code', language: 'python', code: 'return 99', headers: { secret: 'private' },
        } });
        bus.dispatch('flows/editor/history_undone', {});
        expect(getState().flowsEditor.branchData).to.deep.equal(before);
        expect((await send('flows_patch_node', proposal)).outcome).to.equal('error');
    });

    it('защищает выбор ноды, ветку, текущий ход и изменения во время просмотра', async () => {
        const { send, proposal, change, getState } = await openDraft();
        for (const invalid of [{ node_id: 'n2' }, { branch_id: 'other' }, { flow_id: 'other' }]) {
            expect((await send('flows_get_node', invalid)).outcome).to.equal('error');
        }
        expect((await send('flows_patch_node', proposal, 'another')).outcome).to.equal('error');
        const pending = send('flows_patch_node', proposal);
        const root = await inlineReview();
        change('newer');
        qs(root, '[data-action="apply"]').click();
        expect((await pending).outcome).to.equal('error');
        expect(JSON.stringify(getState().flowsEditor.branchData)).to.include('newer');
    });

    it('видит новую ноду, которой нет в опубликованном графе', async () => {
        const { bus, el, getState } = await mountHelper();
        const code = 'async def run(args, state): return args';
        const id = 'new_node';
        bus.dispatch('flows/editor/branch_data_updated', { data: {
            nodes: { [id]: { name: 'docs_search', node_type: 'code', code } }, edges: [], entry: id,
        } });
        bus.dispatch('flows/editor/node_selected', { nodeId: id });
        el.setAttribute('node-id', id);
        await elementUpdated(el);
        expect(getState().flowsEditor.flowConfig?.nodes).not.to.have.property(id);
        const [result] = await tools(el).execute(interruptOf([{ name: 'flows_get_node', arguments: {
            flow_id: 'flow_editor_ct', branch_id: 'base', node_id: id,
        } }]), null, 'turn');
        expect(result!.outcome, result!.output).to.equal('ok');
        expect(JSON.parse(result!.output!).node.code).to.equal(code);
    });

    it('после отказа не повторяет предложение по прежней ревизии', async () => {
        const { send, proposal, getState } = await openDraft();
        const before = getState().flowsEditor.branchData;
        const pending = send('flows_patch_node', proposal);
        qs(await inlineReview(), '[data-action="reject"]').click();
        expect((await pending).outcome).to.equal('rejected');
        expect(getState().flowsEditor.branchData).to.equal(before);
        expect((await send('flows_patch_node', proposal)).outcome).to.equal('error');
    });

    it('не применяет правку при отмене запроса', async () => {
        const { send, proposal, getState } = await openDraft();
        const before = getState().flowsEditor.branchData;
        const abort = new AbortController();
        const pending = send('flows_patch_node', proposal, 'turn', abort.signal);
        await inlineReview();
        abort.abort();
        expect((await pending).outcome).to.equal('cancelled');
        expect(getState().flowsEditor.branchData).to.equal(before);
    });
});
