import { fixture, fixtureCleanup, html, expect, aTimeout, waitUntil } from '../helpers/render.js';
import { resetPlatformState, bootstrapTestBus } from '../helpers/reset.js';
import { collectFactories, registerFactory } from '@platform/lib/events/index.js';
import { platformWs } from '@platform/lib/events/effects/ws.effect.js';
import { toolsAllOp, toolsResource } from '../../../../apps/flows/ui/events/resources/tools.resource.js';
import { toolTagGroupsOp } from '../../../../apps/flows/ui/events/resources/tool-tag-groups.resource.js';
import {
    codeDebugOp, codeLspSessionOp,
    codeTemplatesOp, codeToolSourceOp,
    codeParseSignatureOp,
    codeValidateOp,
} from '../../../../apps/flows/ui/events/resources/code.resource.js';
import { mcpServersResource, mcpServerSyncOp, mcpServerTestOp } from '../../../../apps/flows/ui/events/resources/mcp.resource.js';
import '../../../../apps/flows/ui/modals/flows-library-picker-modal.js';
import '../../../../apps/flows/ui/modals/flows-code-examples-modal.js';
import '../../../../apps/flows/ui/modals/flows-tool-create-modal.js';
import type { TestEl } from '../helpers/dom.js';

const FACTORIES = [
    toolsAllOp,
    toolsResource,
    toolTagGroupsOp,
    codeDebugOp, codeLspSessionOp,
    codeTemplatesOp, codeToolSourceOp,
    codeParseSignatureOp,
    codeValidateOp,
    mcpServersResource,
    mcpServerSyncOp,
    mcpServerTestOp,
];

function bootstrap() {
    for (const factory of FACTORIES) {
        registerFactory(factory);
    }
    const collected = collectFactories(FACTORIES);
    bootstrapTestBus({ slices: collected.slices, effects: collected.effects });
}

describe('flows library picker code templates', () => {
    let originalFetch: typeof window.fetch;
    let originalWsRequest: typeof platformWs.request;

    beforeEach(() => {
        originalFetch = window.fetch;
        originalWsRequest = platformWs.request;
        resetPlatformState();
        bootstrap();
    });

    afterEach(() => {
        window.fetch = originalFetch;
        platformWs.request = originalWsRequest;
        fixtureCleanup();
    });

    it('shows shared tags in a code example without duplicating the popularity badge', async () => {
        platformWs.request = async opts => opts.type === 'flows/code/templates_requested'
            ? { templates: [{
                id: 'example', name: 'Example', language: 'python', code: 'result = 1',
                category: 'math', tags: ['popular', 'Math', 'SQL'],
            }] }
            : originalWsRequest(opts);
        const modal = await fixture<TestEl>(html`<flows-code-examples-modal open></flows-code-examples-modal>`);
        const tags = () => modal.shadowRoot?.querySelector('.examples-detail platform-field[mode="view"][type="array"]')
            ?.shadowRoot?.querySelector('platform-field-array')?.shadowRoot;
        await waitUntil(() => tags()?.querySelectorAll('.tag-label').length === 2, 'code example tags');
        expect(Array.from(tags()!.querySelectorAll('.tag-label'), tag => tag.textContent?.trim())).to.deep.equal(['Math', 'SQL']);
        expect(tags()!.querySelector('button, input')).to.equal(null);
        const categories = modal.shadowRoot!.querySelectorAll<HTMLButtonElement>('.examples-categories button');
        expect(categories[0]!.getAttribute('aria-pressed')).to.equal('true');
        categories[1]!.click();
        await waitUntil(() => categories[1]!.getAttribute('aria-pressed') === 'true', 'category selected');
        expect(categories[0]!.getAttribute('aria-pressed')).to.equal('false');
    });

    it('commits catalog code template with inferred parameters_schema', async () => {
        window.fetch = async (url: RequestInfo | URL) => {
            throw new Error(`unexpected fetch: ${String(url)}`);
        };
        platformWs.request = async (opts) => {
            if (opts.type === 'flows/tools/list_all_requested' || opts.type === 'flows/tools/tag_groups_requested') {
                return { items: [], total: 0, offset: 0, limit: 20 };
            }
            if (opts.type === 'flows/code/parse_signature_requested') {
                expect((opts.payload as Record<string, unknown>).func_name).to.equal(undefined);
                expect((opts.payload as Record<string, unknown>).code).to.include('async def run');
                return {
                    success: true,
                    func_name: 'run',
                    parameters: {},
                    parameters_schema: {
                        type: 'object',
                        properties: {
                            url: {
                                type: 'string',
                                description: 'Параметр url',
                            },
                            data: {
                                type: 'object',
                                description: 'Параметр data',
                                default: null,
                            },
                        },
                        required: ['url'],
                    },
                };
            }
            throw new Error(`unexpected WS command ${opts.type}`);
        };

        const modal = await fixture<TestEl>(html`<flows-library-picker-modal></flows-library-picker-modal>`);
        modal._modalId = 'test_modal';
        let committed = null;
        modal.onCommit = (detail: unknown) => {
            committed = detail;
        };

        modal.open = true;
        await modal._commitTemplate(modal._normalizeCatalogTemplate({
            id: 'http_post',
            name: 'HTTP POST запрос',
            language: 'python',
            code: 'async def run(url: str, data: dict = None, state: dict = None):\n    return {}',
        }));
        await aTimeout(0);

        expect(committed!.config.parameters_schema.properties.url.type).to.equal('string');
        expect(committed!.config.parameters_schema.required).to.deep.equal(['url']);
        expect(committed!.config.parameters_schema.properties.data.type).to.equal('object');
        expect(committed!.config.parameters_schema.properties.data.default).to.equal(null);
    });

    it('commits non-python catalog template without python signature parsing', async () => {
        window.fetch = async (url: RequestInfo | URL) => {
            throw new Error(`unexpected fetch: ${String(url)}`);
        };

        const modal = await fixture<TestEl>(html`<flows-library-picker-modal></flows-library-picker-modal>`);
        modal._modalId = 'test_modal';
        let committed = null;
        modal.onCommit = (detail: unknown) => {
            committed = detail;
        };

        modal.open = true;
        await modal.updateComplete;
        modal._codeLanguage = 'typescript';
        await modal._commitTemplate(modal._normalizeCatalogTemplate({
            id: 'ts_transform',
            name: 'TS transform',
            language: 'typescript',
            code: 'async function run(args: Record<string, unknown>, state: Record<string, unknown>) {\n  return {};\n}',
        }));
        await aTimeout(0);

        expect(committed!.config.language).to.equal('typescript');
        expect(committed!.config.code).to.include('async function run');
        expect(committed!.config.parameters_schema).to.deep.equal({ type: 'object', properties: {}, required: [] });
    });

    it('keeps an explicit function when inserting a registered tool into a node', async () => {
        const modal = await fixture<TestEl>(html`<flows-library-picker-modal></flows-library-picker-modal>`);
        modal._modalId = 'test_modal';
        let committed = null;
        modal.onCommit = (detail: unknown) => { committed = detail; };
        modal.open = true;
        await modal.updateComplete;
        await modal._commitTemplate({
            _pickerSource: 'registry', tool_id: 'transform', language: 'python',
            code: 'def helper(): return 1\ndef transform(): return helper()', entrypoint: 'transform',
        });
        await aTimeout(0);
        expect(committed!.config.entrypoint).to.equal('transform');
    });

    it('creates inline tool with selected language and JSON Schema parameters', async () => {
        const modal = await fixture<TestEl>(html`<flows-tool-create-modal></flows-tool-create-modal>`);
        let created = null;
        modal._tools = {
            create: (payload: unknown) => {
                created = payload;
            },
        };
        modal.closeAfterSave = () => {};
        modal._entrypoint = 'run';
        modal._toolId = 'ts_tool';
        modal._name = 'TypeScript tool';
        modal._description = 'runs in node runner';
        modal._language = 'typescript';
        modal._code = 'async function run(args: Record<string, unknown>, state: Record<string, unknown>) {\n  return {};\n}';
        modal._schemaJson = JSON.stringify({ type: 'object', properties: {} });

        modal._save();

        expect(created!).not.to.have.property('name');
        expect(created!.entrypoint).to.equal('run');
        expect(modal._validationPayload().entrypoint).to.equal(created!.entrypoint);
        expect(created!.tool_id).to.equal('ts_tool');
        expect(created!.title).to.equal('TypeScript tool');
        expect(created!.language).to.equal('typescript');
        expect(created!.parameters_schema).to.deep.equal({ type: 'object', properties: {} });
    });

    it('creates generated code-node template from registry-only platform tool', async () => {
        const modal = await fixture<TestEl>(html`<flows-library-picker-modal></flows-library-picker-modal>`);
        modal._modalId = 'test_modal';
        let committed = null;
        modal.onCommit = (detail: unknown) => {
            committed = detail;
        };
        const platformTool = {
            tool_id: 'browser_page_markdown',
            title: 'browser_page_markdown',
            item_type: 'tool',
            code: null,
            language: 'python',
            parameters_schema: {
                type: 'object',
                properties: {
                    url: { type: 'string', description: 'Page URL' },
                },
                required: ['url'],
            },
            tags: ['browser'],
        };
        modal._toolsAll = {
            busy: false,
            lastResult: {
                items: [
                    platformTool,
                    {
                        tool_id: 'py_transform',
                        title: 'Python transform',
                        item_type: 'tool',
                        language: 'python',
                        code: 'async def run(args, state):\n    return {}',
                        tags: ['sandbox'],
                    },
                ],
            },
        };

        modal._modalKind = 'flows.tool_picker';
        expect(modal._pickModeRows().map((row: { tool_id: string }) => row.tool_id)).to.include('browser_page_markdown');

        modal.pickMode = 'code_node';
        modal._modalKind = 'flows.tool_picker';
        modal._codeLanguage = 'javascript';
        modal._pickerItemsByCategory = new Map([
            ['code', modal._toolsAll.lastResult.items],
        ]);
        expect(modal._codeNodePickRows().map((row: { tool_id: string }) => row.tool_id)).to.include('browser_page_markdown');

        const templates = modal._codeTemplates;
        modal._codeTemplates = { lastResult: { templates: [
            { ...platformTool, id: 'javascript-tool-browser_page_markdown', language: 'javascript', name: platformTool.title,
                code: 'async function run(args, state) { return await tools.call("browser_page_markdown", args); }' },
        ] } };
        const toolRows = modal._codeNodePickRows().filter((row: { tool_id: string }) => row.tool_id === platformTool.tool_id);
        expect(toolRows).to.have.length(1);
        expect(toolRows[0]._pickerSource).to.equal('catalog');
        modal._codeTemplates = templates;

        modal.open = true;
        await modal.updateComplete;
        modal._codeLanguage = 'javascript';
        platformWs.request = async (opts) => {
            expect(opts.type).to.equal('flows/code/tool_source_requested');
            expect(opts.payload).to.deep.equal({tool_path: platformTool.tool_id, language: 'javascript'});
            return {
                path: platformTool.tool_id,
                source: 'async function run(args, state) { return {result: await tools.call("browser_page_markdown", args)}; }',
            };
        };
        await modal._commitTemplate(platformTool);
        await aTimeout(0);

        expect(committed!.config.language).to.equal('javascript');
        expect(committed!.config).not.to.have.property('tool_id');
        expect(committed!.config.code).to.include('await tools.call("browser_page_markdown", args)');
        expect(committed!.config.parameters_schema.required).to.include('url');
    });
});
