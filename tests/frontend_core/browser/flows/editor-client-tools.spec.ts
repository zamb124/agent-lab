/**
 * Editor client tools против живого редактора: handler из реального <flows-node-ai-helper>
 * (useOp-контроллер flows/editor, не unit-double) читает выделение из slice, двигает viewBox
 * через reducer и выставляет multiSelection живыми transition'ами состояния.
 */

import { buildSendMessageBody } from '@platform/lib/a2a/a2a-codec.js';
import type { PlatformFlowUI } from '@platform/lib/flow-ui/components/platform-flow-ui.js';
import { fixture, fixtureCleanup, html, expect } from '../helpers/render.js';
import { resetPlatformState } from '../helpers/reset.js';
import { bootstrapFlowsEditor } from '../../helpers/flows-dataflow-fixtures.js';
import '../../../../apps/flows/ui/components/editor/flows-node-ai-helper.js';
import type { ClientToolsInterruptWire } from '@platform/lib/flow-ui/runtime/client-tools-interrupt.js';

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

interface HelperElement extends HTMLElement {
    _clientToolsHandler(): {
        deviceName: string | null;
        clientToolNames?: readonly string[];
        execute(interrupt: ClientToolsInterruptWire): Promise<Array<Record<string, unknown>>>;
    };
}

describe('flows editor client tools — живой редактор', () => {
    beforeEach(() => resetPlatformState());
    afterEach(() => fixtureCleanup());

    async function mountHelper(kind = 'code') {
        const { bus, getState } = bootstrapFlowsEditor();
        seedEditorWithPositions(bus, kind);
        const el = await fixture<HelperElement>(html`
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
        const handler = el._clientToolsHandler();
        expect(handler.deviceName).to.equal(null);
        expect(handler.clientToolNames).to.deep.equal([
            'flows_editor_get_selection',
            'flows_editor_focus_node',
            'flows_editor_highlight_dataflow',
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
        const handler = el._clientToolsHandler();
        const results = await handler.execute(interruptOf([{ name: 'flows_editor_get_selection' }]));
        expect(results[0]!.outcome).to.equal('ok');
        const output = JSON.parse(String(results[0]!.output));
        expect(output.flow_id).to.equal('flow_editor_ct');
        expect(output.multi_selection).to.deep.equal(['n1', 'n2']);
    });

    it('focus_node двигает viewBox живым reducer и выбирает ноду', async () => {
        const { el, getState } = await mountHelper();
        const before = getState().flowsEditor.viewBox;
        const handler = el._clientToolsHandler();
        const results = await handler.execute(interruptOf([{ name: 'flows_editor_focus_node', arguments: { node_id: 'n2' } }]));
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
        const handler = el._clientToolsHandler();
        const results = await handler.execute(interruptOf([{ name: 'flows_editor_highlight_dataflow', arguments: { node_id: 'n1' } }]));
        expect(results[0]!.outcome).to.equal('ok');
        const slice = getState().flowsEditor;
        expect(slice.multiSelection).to.deep.equal(['n1', 'n3', 'n2']);
        const output = JSON.parse(String(results[0]!.output));
        expect(output.upstream).to.deep.equal(['n3']);
        expect(output.downstream).to.deep.equal(['n2']);
    });

    it('missing node — error result без throw, slice не тронут', async () => {
        const { el, getState } = await mountHelper();
        const before = getState().flowsEditor.selectedNodeId;
        const handler = el._clientToolsHandler();
        const results = await handler.execute(interruptOf([{ name: 'flows_editor_focus_node', arguments: { node_id: 'ghost' } }]));
        expect(results[0]!.outcome).to.equal('error');
        expect(String(results[0]!.output)).to.contain('ghost');
        expect(getState().flowsEditor.selectedNodeId).to.equal(before);
    });
});
