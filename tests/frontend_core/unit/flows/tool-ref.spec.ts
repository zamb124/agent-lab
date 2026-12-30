import { describe, expect, it } from 'vitest';
import {
    nodeConfigToToolRef,
    replaceToolRefInToolsList,
    toolRefNeedsRegistryFetch,
    toolBindingFromLibrary,
    toolRefToInitialNode,
} from '../../../../apps/flows/ui/_helpers/flows-tool-ref.js';

describe('flows tool ref helpers', () => {
    it('stores only local overrides of a builtin and removes cleared settings', () => {
        const params = { vision_model: 'test:scan', summarization_prompt: 'Keep dates' };
        const node = { node_type: 'builtin', node_id: 'read_file', params, description: 'generated' };
        expect(nodeConfigToToolRef(node)).toEqual({ tool_id: 'read_file', params });
        expect(nodeConfigToToolRef({ ...node, params: {} })).toEqual({ tool_id: 'read_file' });
    });

    it('keeps strict tool errors local to the binding when clearing builtin parameters', () => {
        const binding = { tool_id: 'read_file', tool_exception_as_response: false, params: { page_size: 3 } };
        expect(nodeConfigToToolRef({ node_type: 'builtin', node_id: 'read_file', params: {} }, binding))
            .toEqual({ tool_id: 'read_file', tool_exception_as_response: false });
    });

    it('preserves the MCP schema contract on a tool binding through an edit', () => {
        const id = 'mcp:docs:search';
        const metadata = { mcp_schema_hash: 'a'.repeat(64), mcp_schema_version: '1',
            parameters_schema: { type: 'object', properties: {} }, mcp_output_schema: { type: 'object' } };
        const binding = { ...toolBindingFromLibrary(id, metadata), tool_exception_as_response: false };
        expect(binding).toMatchObject({ ...metadata, mcp_server_id: 'docs', mcp_tool_name: 'search' });
        expect(nodeConfigToToolRef(toolRefToInitialNode(binding, id), binding))
            .toMatchObject({ ...metadata, tool_exception_as_response: false });
    });

    it('maps MCP ToolReference fields to MCP node editor fields', () => {
        const node = toolRefToInitialNode(
            {
                tool_id: 'mcp:browser:browser_create_session',
                node_type: 'mcp',
                code_mode: 'mcp_tool',
                mcp_server_id: 'browser',
                mcp_tool_name: 'browser_create_session',
            },
            'mcp:browser:browser_create_session',
        );

        expect(node.server_id).toBe('browser');
        expect(node.tool_name).toBe('browser_create_session');
    });

    it('infers MCP node fields from mcp-prefixed tool_id', () => {
        const node = toolRefToInitialNode(
            { tool_id: 'mcp:browser:browser_create_session' },
            'mcp:browser:browser_create_session',
        );

        expect(node.node_type).toBe('mcp');
        expect(node.server_id).toBe('browser');
        expect(node.tool_name).toBe('browser_create_session');
    });

    it('saves MCP node editor fields back as ToolReference MCP fields', () => {
        const ref = nodeConfigToToolRef({
            node_id: 'mcp:browser:browser_create_session',
            node_type: 'mcp',
            server_id: 'browser',
            tool_name: 'browser_create_session',
            headers: {},
            input_mapping: { query: 'hello' },
            state_mapping: { result: 'out' },
        });

        expect(ref).toMatchObject({
            tool_id: 'mcp:browser:browser_create_session',
            code_mode: 'mcp_tool',
            mcp_server_id: 'browser',
            mcp_tool_name: 'browser_create_session',
            input_mapping: { query: 'hello' },
            state_mapping: { result: 'out' },
        });
        expect(ref.node_type).toBeUndefined();
        expect(ref.server_id).toBeUndefined();
        expect(ref.tool_name).toBeUndefined();
        expect(ref.headers).toBeUndefined();
    });

    it('round-trips code tool input_mapping through nodeConfigToToolRef without type', () => {
        const node = {
            node_id: 'ask_user',
            node_type: 'code',
            name: 'ask_user',
            code: 'async def ask_user(args, state):\n    return args\n',
            language: 'python',
            parameters_schema: {
                type: 'object',
                properties: { question: { type: 'string' } },
                required: ['question'],
            },
            input_mapping: { question: 'как дела?' },
        };
        const ref = nodeConfigToToolRef(node);
        expect(ref.tool_id).toBe('ask_user');
        expect(ref.input_mapping).toEqual({ question: 'как дела?' });
        expect(ref.code).toContain('ask_user');
        expect(ref.node_type).toBeUndefined();
    });

    it('round-trips flow call_type without moving it to the parent LLM node', () => {
        const raw = {
            tool_id: 'coach',
            node_type: 'flow',
            flow_id: 'coach',
            branch_id: 'vip',
            call_type: 'handoff',
            name: 'Coach',
            description: 'Delegated specialist',
            parameters_schema: {
                type: 'object',
                properties: { request: { type: 'string' } },
                required: ['request'],
                additionalProperties: false,
            },
        };

        const node = toolRefToInitialNode(raw, 'coach');
        const ref = nodeConfigToToolRef(node);

        expect(node.call_type).toBe('handoff');
        expect(ref).toEqual(raw);
    });

    it('keeps a published project and its invocation settings when editing an embedded tool', () => {
        const tool = {
            tool_id: 'report',
            node_type: 'code_agent',
            language: 'generic',
            invoke_kind: 'cli',
            invoke_argv: ['./bin/report'],
            program_id: 'a'.repeat(64),
            parameters_schema: { type: 'object', properties: { content: { type: 'string' } } },
        };
        expect(toolRefNeedsRegistryFetch(tool)).toBe(false);
        const node = toolRefToInitialNode(tool, tool.tool_id);
        expect(node.node_type).toBe('code_agent');
        expect(nodeConfigToToolRef(node)).toEqual(tool);
    });

    it('maps code ToolReference to GraphNodeConfig-shaped editor node', () => {
        const node = toolRefToInitialNode(
            {
                tool_id: 'ask_user',
                title: 'ask_user',
                description: 'Asks the user a question',
                code: 'async def ask_user(args, state):\n    return await tools.call("ask_user", **dict(args))\n',
                language: 'python',
                tags: ['misc'],
                params: {},
                code_mode: 'inline_code',
                permission: [],
                react_role: 'standard',
                parameters_schema: {
                    type: 'object',
                    properties: { question: { type: 'string' } },
                    required: ['question'],
                },
                input_mapping: { question: 'hello' },
            },
            'ask_user',
        );

        expect(node).toMatchObject({
            node_id: 'ask_user',
            node_type: 'code',
            name: 'ask_user',
            description: 'Asks the user a question',
            language: 'python',
            input_mapping: { question: 'hello' },
        });
        expect(typeof node.code).toBe('string');
        expect(String(node.code).length).toBeGreaterThan(0);
        expect(node.tags).toBeUndefined();
        expect(node.title).toBeUndefined();
        expect(node.params).toBeUndefined();
        expect(node.code_mode).toBeUndefined();
        expect(node.permission).toBeUndefined();
        expect(node.react_role).toBeUndefined();
    });

    it('replaceToolRefInToolsList replaces string tool id with full ref', () => {
        const updated = {
            tool_id: 'ask_user',
            code: 'async def ask_user(args, state):\n    return args\n',
            input_mapping: { question: 'как дела?' },
        };
        const next = replaceToolRefInToolsList(['ask_user', 'other'], updated);
        expect(next).toEqual([updated, 'other']);
    });

    it('replaceToolRefInToolsList replaces object tool ref and keeps mapping', () => {
        const updated = {
            tool_id: 'ask_user',
            input_mapping: { question: 'ping' },
        };
        const next = replaceToolRefInToolsList(
            [{ tool_id: 'ask_user', code: 'x = 1' }, { tool_id: 'x' }],
            updated,
        );
        expect(next[0]).toEqual(updated);
        expect(next[1]).toEqual({ tool_id: 'x' });
    });
});
