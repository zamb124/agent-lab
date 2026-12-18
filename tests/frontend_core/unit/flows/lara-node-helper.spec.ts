import { describe, expect, it } from 'vitest';
import {
    buildLaraFlowsContext,
    flattenLaraFlowsContext,
    laraNodeHelperBranchId,
} from '../../../../apps/flows/ui/_helpers/lara-node-helper.js';

describe('lara node helper context', () => {
    it('rejects unknown node types', () => {
        expect(() => laraNodeHelperBranchId('unknown')).toThrow();
    });

    it('builds ID-only context for selected code node without payloads', () => {
        const editorState = {
            flowId: 'demo_flow',
            currentBranchId: 'fast',
            selectedNodeId: 'calc',
            isDirty: true,
            flowConfig: { flow_id: 'demo_flow', name: 'Demo', nodes: { calc: { prompt: 'huge' } } },
            branchData: {
                entry: 'calc',
                variables: { api_key: 'secret', limit: 3 },
                edges: [{ from_node: 'calc', to_node: null }],
                nodes: {
                    calc: {
                        node_type: 'code',
                        name: 'Calc',
                        language: 'python',
                        code: 'async def run(args, state):\n    return {"ok": True}',
                    },
                    helper: {
                        node_type: 'code',
                        language: 'python',
                        code: 'def normalize(value):\n    return value',
                    },
                    talk: { node_type: 'llm_node', prompt: 'hi' },
                },
            },
        };

        const context = buildLaraFlowsContext(editorState, {}, {
            request_kind: 'node_ai_helper',
            selection_source: 'node_header_ai',
        });

        expect(context.flow_id).toBe('demo_flow');
        expect(context.node_id).toBe('calc');
        expect(context.node_type).toBe('code');
        expect(context.branch_node_count).toBe(3);
        expect(context.branch_edge_count).toBe(1);
        expect(context.editor_dirty).toBe(true);
        expect(context).not.toHaveProperty('node_payload');
        expect(context).not.toHaveProperty('flow_payload');
        expect(context).not.toHaveProperty('branch_node_payload');
        expect(context).not.toHaveProperty('branch_code_payload');

        const flat = flattenLaraFlowsContext(context);
        expect(flat.assistant_branch_id).toBe('code_helper');
        expect(flat.target_branch_id).toBe('fast');
        expect(flat.api_branch_id).toBe('fast');
        expect(flat.editor_dirty).toBe(true);
        expect(flat).not.toHaveProperty('lara_ui_context_json');
        expect(flat).not.toHaveProperty('node_payload_json');
        expect(flat).not.toHaveProperty('flow_payload_json');
        expect(flat).not.toHaveProperty('branch_node_payload_json');
        expect(flat).not.toHaveProperty('selected_code_node_code');
        expect(JSON.stringify(flat)).not.toContain('async def run');
        expect(JSON.stringify(flat)).not.toContain('secret');
    });

    it('sends the current interface selection instead of the last graph node', () => {
        const context = flattenLaraFlowsContext(buildLaraFlowsContext({
            flowId: 'demo_flow',
            currentBranchId: 'draft',
            selectedNodeId: 'calc',
            branchData: { nodes: { calc: { node_type: 'code' } } },
            flowConfig: { interface: { title: 'Private draft' } },
            isDirty: false,
        }, {}, {
            request_kind: 'chat',
            interfaceSelection: { pageId: 'main', blockId: 'email', dirty: true },
        }));
        expect(context).toMatchObject({
            screen: 'flow_editor_interface', assistant_branch_id: 'flows', target_branch_id: 'draft',
            node_id: '', node_type: '', interface_page_id: 'main', interface_block_id: 'email', editor_dirty: true,
        });
        expect(JSON.stringify(context)).not.toContain('Private draft');
    });

    it('uses default API branch for base and stable conversation key', () => {
        const editorState = {
            flowId: 'demo_flow',
            currentBranchId: 'base',
            selectedNodeId: 'talk',
            isDirty: false,
            branchData: {
                nodes: {
                    talk: { node_type: 'llm_node', prompt: 'hello' },
                },
            },
        };
        const context = buildLaraFlowsContext(editorState, {}, {
            request_kind: 'node_ai_helper',
        });
        const flat = flattenLaraFlowsContext(context);

        expect(flat.api_branch_id).toBe('default');
        expect(flat.editor_dirty).toBe(false);
        expect([flat.assistant_branch_id, flat.flow_id, flat.branch_id, flat.node_id]).toEqual(['node_helper', 'demo_flow', 'base', 'talk']);
    });
});
