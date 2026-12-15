/**
 * Исполнитель client tools браузерного редактора flow: выделение, фокус ноды с центрированием
 * канваса, подсветка dataflow-соседей мультивыделением, ошибки вместо throw — каждый вызов
 * волны получает результат канонической формы.
 */

import { describe, expect, it } from 'vitest';

import {
    createFlowsEditorClientTools,
    FLOWS_EDITOR_CLIENT_TOOL_NAMES,
} from '../../../../apps/flows/ui/components/editor/flows-editor-client-tools.js';

function fakeEditor(state: Record<string, unknown>) {
    const calls: Array<{ op: string; args: unknown }> = [];
    return {
        calls,
        editor: {
            state,
            selectNode(args: { nodeId: string }) { calls.push({ op: 'selectNode', args }); },
            setMultiSelection(args: { nodeIds: string[] }) { calls.push({ op: 'setMultiSelection', args }); },
            setViewBox(args: { viewBox: { x: number; y: number; w: number; h: number } }) { calls.push({ op: 'setViewBox', args }); },
        },
    };
}

function editorState(overrides: Record<string, unknown> = {}): Record<string, unknown> {
    return {
        selectedNodeId: 'n1',
        multiSelection: ['n1', 'n2'],
        isDirty: true,
        viewBox: { x: 0, y: 0, w: 800, h: 600 },
        branchData: {
            nodes: {
                n1: { pos_x: 1000, pos_y: 500 },
                n2: { pos_x: 1400, pos_y: 500 },
                n3: { pos_x: 600, pos_y: 500 },
            },
            edges: [
                { from_node: 'n3', to_node: 'n1' },
                { from_node: 'n1', to_node: 'n2' },
                { from_node: 'n2', to_node: 'n3' },
            ],
        },
        ...overrides,
    };
}

function interruptOf(calls: Array<{ name: string; arguments?: Record<string, unknown> }>) {
    return {
        kind: 'client_tools' as const,
        question: 'q',
        phase: 'executing' as const,
        device: null,
        deadlineAt: null,
        calls: calls.map((call, index) => ({
            tool_call_id: `tc-${index}`,
            name: call.name,
            arguments: call.arguments ?? {},
            node_id: 'node',
        })),
    };
}

describe('flows editor client tools', () => {
    it('declares exactly the editor tool names and no desktop device', () => {
        const { editor } = fakeEditor(editorState());
        const handler = createFlowsEditorClientTools(editor, { flowId: 'flow-1', branchId: 'base' });
        expect(handler.deviceName).toBeNull();
        expect(handler.clientToolNames).toEqual(FLOWS_EDITOR_CLIENT_TOOL_NAMES);
    });

    it('get_selection returns live selection state as JSON', async () => {
        const { editor } = fakeEditor(editorState());
        const handler = createFlowsEditorClientTools(editor, { flowId: 'flow-1', branchId: 'base' });
        const results = await handler.execute(interruptOf([{ name: 'flows_editor_get_selection' }]), null, 'task-1');
        expect(results).toHaveLength(1);
        expect(results[0]!.outcome).toBe('ok');
        expect(JSON.parse(String(results[0]!.output))).toEqual({
            flow_id: 'flow-1',
            branch_id: 'base',
            selected_node_id: 'n1',
            multi_selection: ['n1', 'n2'],
            dirty: true,
        });
    });

    it('focus_node selects the node and centers the viewBox on it', async () => {
        const { editor, calls } = fakeEditor(editorState());
        const handler = createFlowsEditorClientTools(editor, { flowId: 'flow-1', branchId: 'base' });
        const results = await handler.execute(interruptOf([{ name: 'flows_editor_focus_node', arguments: { node_id: 'n2' } }]), null, 'task-1');
        expect(results[0]!.outcome).toBe('ok');
        expect(calls[0]).toEqual({ op: 'selectNode', args: { nodeId: 'n2' } });
        expect(calls[1]).toEqual({
            op: 'setViewBox',
            args: { viewBox: { x: 1400 + 100 - 400, y: 500 + 36 - 300, w: 800, h: 600 } },
        });
    });

    it('focus_node on a missing node is an error result, not a throw', async () => {
        const { editor, calls } = fakeEditor(editorState());
        const handler = createFlowsEditorClientTools(editor, { flowId: 'flow-1', branchId: 'base' });
        const results = await handler.execute(interruptOf([{ name: 'flows_editor_focus_node', arguments: { node_id: 'nope' } }]), null, 'task-1');
        expect(results[0]!.outcome).toBe('error');
        expect(String(results[0]!.output)).toContain('nope');
        expect(calls).toHaveLength(0);
    });

    it('highlight_dataflow multi-selects node with upstream and downstream neighbors', async () => {
        const { editor, calls } = fakeEditor(editorState());
        const handler = createFlowsEditorClientTools(editor, { flowId: 'flow-1', branchId: 'base' });
        const results = await handler.execute(interruptOf([{ name: 'flows_editor_highlight_dataflow', arguments: { node_id: 'n1' } }]), null, 'task-1');
        expect(results[0]!.outcome).toBe('ok');
        expect(calls[0]).toEqual({ op: 'setMultiSelection', args: { nodeIds: ['n1', 'n3', 'n2'] } });
        expect(JSON.parse(String(results[0]!.output))).toEqual({ node_id: 'n1', upstream: ['n3'], downstream: ['n2'] });
    });

    it('unknown or non-editor tools get error results so the wave always completes', async () => {
        const { editor } = fakeEditor(editorState());
        const handler = createFlowsEditorClientTools(editor, { flowId: 'flow-1', branchId: 'base' });
        const results = await handler.execute(interruptOf([
            { name: 'local_command', arguments: {} },
            { name: 'flows_editor_focus_node', arguments: {} },
        ]), null, 'task-1');
        expect(results).toHaveLength(2);
        expect(results[0]!.outcome).toBe('error');
        expect(results[0]!.tool_call_id).toBe('tc-0');
        expect(results[1]!.outcome).toBe('error');
        expect(String(results[1]!.output)).toContain('node_id');
    });
});
