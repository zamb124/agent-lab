import { describe, expect, it } from 'vitest';
import {
    nodeConfigToToolRef,
    toolEditorOptions,
    selectedToolBindings,
    toolBindingFromLibrary,
    toolRefToInitialNode,
} from '../../../../apps/flows/ui/_helpers/flows-tool-ref.js';

describe('flows tool ref helpers', () => {
    it('allocates local call names consistently for one selection and a batch', () => {
        const tool = { tool_id: 'ask_user', code: 'return 1', parameters_schema: { type: 'object', properties: {} } };
        const items = selectedToolBindings([{ tool_id: 'ask.user' }], [tool, tool]);
        expect(items.map(item => item.tool_id)).toEqual(['ask_user_2', 'ask_user_3']);
        expect(items[0]?.parameters_schema).not.toBe(items[1]?.parameters_schema);
        expect(tool.tool_id).toBe('ask_user');
    });

    it('detaches 500 copies including nested tools within the batch budget', () => {
        const template = {
            tool_id: 'repeated', code: 'async def run(args, state):\n    return await tools.worker()\n',
            parameters_schema: { type: 'object', properties: {} },
            tools: [{
                tool_id: 'worker', code: 'def run(args, state): return 42', params: { count: 1 },
                parameters_schema: { type: 'object', properties: {} },
            }],
        };
        const selection = Array.from({ length: 500 }, () => template);
        const start = performance.now();
        const copies = selectedToolBindings([], selection);
        const elapsed = performance.now() - start;
        expect(elapsed).toBeLessThan(250);
        expect(new Set(copies.map(copy => copy.tool_id)).size).toBe(500);
        expect(copies.at(-1)?.tool_id).toBe('repeated_500');
        template.tools[0]!.params.count = 2;
        for (const copy of copies) expect(copy.tools).toMatchObject([{ params: { count: 1 } }]);
    });

    it('owns code, schema, defaults and mappings before first open, even after catalog deletion', () => {
        const original = {
            code: 'async def run(args, state):\n    return await tools.call("ask_user", **args)\n',
            language: 'python', entrypoint: 'run', title: 'Ask', description: 'Ask a question',
            parameters_schema: { type: 'object', properties: { question: { type: 'string' } } },
            output_schema: { type: 'string' }, params: { prompt: 'first' }, permission: ['group'],
            input_mapping: { question: 'hello' }, tags: ['misc'], tool_exception_as_response: false,
        };
        const item = { ...structuredClone(original), tool_id: 'ask_user', program_id: 'other', sdk_operation: 'ask_user' };
        const a = toolBindingFromLibrary('ask_user', item);
        const b = toolBindingFromLibrary('ask_user', item);
        item.code = 'new template';
        item.parameters_schema.properties.question.type = 'number';
        item.params.prompt = 'changed';
        expect(a).toEqual({ tool_id: 'ask_user', ...original });
        const editor = toolRefToInitialNode(a, 'ask_user');
        expect(editor.node_type).toBe('code');
        expect(editor.parameters_schema).not.toBe(a.parameters_schema);
        const changed = nodeConfigToToolRef({ ...editor, code: 'new code', params: {} }, a);
        expect(changed).toMatchObject({ ...original, code: 'new code', params: {}, tool_id: 'ask_user' });
        expect(b).toEqual({ tool_id: 'ask_user', ...original });
        expect(a).toEqual(b);
    });

    it('rejects incomplete programs instead of saving a catalog pointer', () => {
        expect(() => toolBindingFromLibrary('read_file', { language: 'python' })).toThrow();
        expect(() => toolBindingFromLibrary('read_file', { code: 'x' })).toThrow();
        const partial = { code: 'x', parameters_schema: {}, tools: [{ tool_id: 'missing' }] };
        expect(() => toolBindingFromLibrary('parent', partial)).toThrow();
        expect(() => nodeConfigToToolRef({ node_type: 'code', node_id: 'parent', ...partial })).toThrow();
    });

    it('detaches dependencies and preserves user fields on selection, cancellation and save', () => {
        const schema = { type: 'object', properties: { company_id: { type: 'string' } } };
        const worker = {
            tool_id: 'worker', code: 'def run(args, state): return 42', parameters_schema: schema,
            params: { program_id: 'user data' },
        };
        const row = { ...worker, program_id: 'old', company_id: 'company', tool_row_id: 'row' };
        const parent = { ...worker, tool_id: 'parent', tools: [row] };
        const selected = toolBindingFromLibrary('parent', parent);
        const expected = { ...parent, tools: [worker] };
        expect(selected).toEqual(expected);
        const draft = toolEditorOptions(() => [selected], selected, () => { throw new Error('unexpected save'); });
        expect(draft.toolRef.tools).not.toBe(selected.tools);
        draft.toolRef.code = 'discarded';
        expect(selected).toEqual(expected);
        expect(nodeConfigToToolRef({ ...parent, node_id: 'parent', node_type: 'code' })).toEqual(expected);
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
        expect(nodeConfigToToolRef(node)).toMatchObject({
            title: 'ask_user', tags: ['misc'], params: {}, permission: [],
            code_mode: 'inline_code', react_role: 'standard',
        });
    });

    it('updates the correct index when a local program is renamed', () => {
        let tools: unknown[] = [{ tool_id: 'ask_user' }, { tool_id: 'x' }];
        const draft = toolEditorOptions(() => tools, tools[0], next => { tools = next; });
        const updated = { tool_id: 'ask_again', input_mapping: { question: 'ping' } };
        draft.onSave(updated);
        expect(tools).toEqual([updated, { tool_id: 'x' }]);
        expect(draft.reservedNames).toEqual(['x']);
    });

    it('allocates a local name without changing existing programs until save', () => {
        let tools: unknown[] = [{ tool_id: 'new_tool' }, { tool_id: 'new__tool_2' }];
        const draft = toolEditorOptions(() => tools, undefined, next => { tools = next; });
        expect(draft.toolRef.tool_id).toBe('new_tool_3');
        expect(draft.toolRef.code).toContain('def run(');
        expect(tools).toHaveLength(2);
        draft.onSave(draft.toolRef);
        expect(tools).toHaveLength(3);
    });
});
