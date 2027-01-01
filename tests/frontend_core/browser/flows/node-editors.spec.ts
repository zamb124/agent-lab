import { reviewChanges } from '@platform/lib/components/platform-draft-review.js';
import { createIconEffect } from '@platform/lib/events/effects/icon.effect.js';
import { executeServerCommand, setViewport } from '@web/test-runner-commands';
import '../../../../apps/flows/ui/components/agent-skills/flows-agent-skill-editor.js';
import '@platform/lib/components/platform-modal-stack.js';
import '../../../../apps/flows/ui/modals/flows-embedded-tool-config-modal.js';
import { nodeConfigToToolRef } from '../../../../apps/flows/ui/_helpers/flows-tool-ref.js';
import { mapAgentSkillItem } from '../../../../apps/flows/ui/_helpers/agent-skill-map.js';
import { isPlainRecord } from '@platform/lib/events/payload.js';
/**
 * Smoke-набор для всех 9 node-editors (llm/code/channel/hitl/external_api/
 * mcp/flow/remote_flow/base) + базовых полей идентификации (rename/delete).
 *
 * Цель: проверить рендер top-level полей `NodeConfig` и эмит правильных
 * патчей по верному backend-контракту.
 */

import { getBlankCodeNodeConfig } from '../../../../apps/flows/ui/_helpers/code-node-defaults.js';
import { fixture, fixtureSync, fixtureCleanup, html, expect, elementUpdated, waitUntil, oneEvent } from '../helpers/render.js';
import { expectToolbarGeometry } from '../helpers/control-geometry.js';
import { resetPlatformState, bootstrapTestBus, bootstrapLocalizedTestBus } from '../helpers/reset.js';
import { installFetchMock, mockApiFetch } from '../helpers/fake-fetch.js';
import { registerFactory, collectFactories, getPlatformBus, CoreEvents } from '@platform/lib/events/index.js';
import { platformWs, WsTransportError } from '@platform/lib/events/effects/ws.effect.js';
import flowsRu from '../../../../core/i18n/translations/ru/flows.json' with { type: 'json' };
import flowsEn from '../../../../core/i18n/translations/en/flows.json' with { type: 'json' };

import { editorResource } from '../../../../apps/flows/ui/events/resources/editor.resource.js';
import { resourcesBundleResource } from '../../../../apps/flows/ui/events/resources/resources-bundle.resource.js';
import { platformFileCreateOp } from '@platform/lib/events/factories/platform-file-create.js';
import '../../../../apps/flows/ui/components/evaluation/flows-evaluation-case-editor.js';
import {
    evaluationRubricCreateOp, evaluationRubricsListOp, evaluationRubricVersionsListOp,
} from '../../../../apps/flows/ui/events/resources/evaluation.resource.js';
import { flowUpdateOp, flowValidateOp, flowsResource } from '../../../../apps/flows/ui/events/resources/flows.resource.js';
import { modelsListOp } from '../../../../apps/flows/ui/events/resources/models.resource.js';
import { providersListOp } from '../../../../apps/flows/ui/events/resources/providers.resource.js';
import {
    codeAllowanceOp, codeDebugOp, codeLspSessionOp, codeDocumentationOp, codeTemplatesOp,
    codeEditorStateOp, codeSourceOp, codeFlowFunctionsOp,
    codeParseSignatureOp, codeAnalyzeOp, codeValidateOp, codeExecuteOp,
} from '../../../../apps/flows/ui/events/resources/code.resource.js';
import { mcpServersResource, mcpServerSyncOp, mcpServerTestOp } from '../../../../apps/flows/ui/events/resources/mcp.resource.js';
import { promptRenderOp } from '../../../../apps/flows/ui/events/resources/prompts.resource.js';
import { secretsVariablesResource } from '@platform/lib/events/resources/secrets-variables.resource.js';
import { toolsResource } from '../../../../apps/flows/ui/events/resources/tools.resource.js';
import {
    agentSkillsResource,
} from '../../../../apps/flows/ui/events/resources/agent-skills.resource.js';
import { llmContextResolveParentOp } from '@platform/lib/events/resources/flows-llm-context.resource.js';
import { exceptionAbsorbAllowNamesOp, executionLimitsOp } from '../../../../apps/flows/ui/events/resources/metadata.resource.js';
import { workQueuesResource } from '@platform/lib/events/resources/work-queues.resource.js';
import {
    datasourcesResource,
    datasourceTestOp,
    datasourceIntrospectOp,
    datasourceQueryOp,
    datasourceExecuteOp,
} from '../../../../apps/flows/ui/events/resources/datasources.resource.js';

import '../../../../apps/flows/ui/components/nodes/flows-base-node-editor.js';
import '../../../../apps/flows/ui/components/nodes/flows-llm-node-editor.js';
import '../../../../apps/flows/ui/components/nodes/flows-code-node-editor.js';
import '../../../../apps/flows/ui/components/nodes/flows-map-node-editor.js';
import '../../../../apps/flows/ui/components/nodes/flows-channel-node-editor.js';
import '../../../../apps/flows/ui/components/nodes/flows-hitl-node-editor.js';
import '../../../../apps/flows/ui/components/nodes/flows-datasource-node-editor.js';
import '../../../../apps/flows/ui/components/nodes/flows-external-api-editor.js';
import '../../../../apps/flows/ui/components/nodes/flows-mcp-node-editor.js';
import '../../../../apps/flows/ui/components/nodes/flows-flow-node-editor.js';
import '../../../../apps/flows/ui/components/nodes/flows-remote-flow-editor.js';
import { ensureTokensLoaded, q, qs, qsa, shadow, type TestEl } from '../helpers/dom.js';

const FACTORIES = [
    editorResource,
    resourcesBundleResource,
    platformFileCreateOp,
    flowUpdateOp, flowValidateOp, flowsResource,
    evaluationRubricCreateOp, evaluationRubricsListOp, evaluationRubricVersionsListOp,
    modelsListOp,
    providersListOp,
    codeAllowanceOp, codeDebugOp, codeLspSessionOp, codeDocumentationOp, codeTemplatesOp, codeEditorStateOp,
    codeSourceOp, codeFlowFunctionsOp, codeParseSignatureOp,
    codeAnalyzeOp, codeValidateOp, codeExecuteOp,
    mcpServersResource, mcpServerSyncOp, mcpServerTestOp,
    promptRenderOp,
    secretsVariablesResource,
    toolsResource,
    agentSkillsResource,
    llmContextResolveParentOp,
    exceptionAbsorbAllowNamesOp,
    executionLimitsOp,
    workQueuesResource,
    datasourcesResource,
    datasourceTestOp,
    datasourceIntrospectOp,
    datasourceQueryOp,
    datasourceExecuteOp,
];

function bootstrap(lsp = false) {
    for (const f of FACTORIES) registerFactory(f);
    const collected = collectFactories(FACTORIES);
    const effects = collected.effects.filter((effect) => (
        (effect as unknown as { __factoryName?: string }).__factoryName === 'flows/code_analyze'
        || (lsp && (effect as unknown as { __factoryName?: string }).__factoryName === 'flows/code_lsp_session')
        || (effect as unknown as { __factoryName?: string }).__factoryName === 'flows/code_validate'
        || (effect as unknown as { __factoryName?: string }).__factoryName === 'flows/code_editor_state'
        || (effect as unknown as { __factoryName?: string }).__factoryName === 'worktracker/work_queues'
        || (effect as unknown as { __factoryName?: string }).__factoryName === 'flows/datasources'
        || (effect as unknown as { __factoryName?: string }).__factoryName === 'flows/datasource_test'
        || (effect as unknown as { __factoryName?: string }).__factoryName === 'flows/datasource_introspect'
    ));
    const bus = bootstrapTestBus({ slices: collected.slices, effects: [...effects, createIconEffect()] });
    const locale = bus.getState().i18n.locale;
    const previous = bus.getState().i18n.translations[locale] || {};
    bus.dispatch(
        CoreEvents.I18N_LOCALE_LOADED,
        { locale, bundle: { ...previous, flows: flowsEn } },
        { source: 'system' },
    );
    return bus;
}

function segmentedSegments(control: Element | undefined) {
    if (!control) throw new Error('Expected segmented control');
    return [...qsa(shadow(control), '.segment')];
}

function settingsSegmentedControl(baseEditor: Element, selector = 'platform-segmented-control') {
    return settingsQuery(baseEditor, selector);
}

function settingsQuery(baseEditor: Element, selector: string) {
    const settingsSlot = qs(shadow(baseEditor), 'slot[name="settings"]');
    const assigned = settingsSlot.assignedElements({ flatten: true });
    for (const root of assigned) {
        if (root.matches && root.matches(selector)) {
            return root;
        }
        const nested = root.querySelector ? q(root!, selector) : null;
        if (nested) {
            return nested;
        }
    }
    return null;
}

function codeEditorToolbarControls(workbench: Element) {
    const codeEditor = qs(shadow(workbench), 'flows-code-editor');
    return codeEditor ? [...qsa(codeEditor!, 'platform-segmented-control')] : [];
}

function clickPlatformButton(buttonEl: Element | undefined) {
    if (!buttonEl) throw new Error('Expected platform button');
    const inner = qs(shadow(buttonEl), 'button');
    if (inner === null) {
        throw new Error('platform-button inner button required');
    }
    inner.click();
}

describe('node editors — top-level NodeConfig contract', () => {
    let fetchMock: ReturnType<typeof installFetchMock>;
    let originalWsRequest: typeof platformWs.request;
    const wsCalls: Parameters<typeof platformWs.request>[0][] = [];
    const datasourceListPage = {
        items: [
            {
                datasource_id: 'ds_orders',
                connector_id: 'postgres',
                name: 'Orders',
                host: 'localhost',
                port: 5432,
                database_name: 'orders',
                username: 'app',
                ssl_mode: 'disable',
                allowed_operations: ['select'],
                statement_timeout_ms: 15000,
                max_rows: 1000,
            },
        ],
        total: 1,
        limit: 200,
        offset: 0,
    };
    const datasourceWs: { testError: string | null;[key: string]: unknown } = {
        testResult: {
            ok: true,
            latency_ms: 12,
            server_version: 'PostgreSQL 16',
        },
        testError: null,
        introspectResult: {
            tables: [
                {
                    table_name: 'public.items',
                    columns: [
                        { name: 'id', data_type: 'integer' },
                        { name: 'name', data_type: 'text' },
                    ],
                },
            ],
        },
        createResult: {
            datasource_id: 'ds_created',
            connector_id: 'postgres',
            name: 'Warehouse',
            host: 'db.example',
            port: 5432,
            database_name: 'orders',
            username: 'app',
            ssl_mode: 'disable',
            allowed_operations: ['select'],
            statement_timeout_ms: 15000,
            max_rows: 1000,
        },
        updateResult: {
            datasource_id: 'ds_orders',
            connector_id: 'postgres',
            name: 'Orders',
            host: 'db.internal',
            port: 5432,
            database_name: 'orders',
            username: 'app',
            ssl_mode: 'disable',
            allowed_operations: ['select'],
            statement_timeout_ms: 20000,
            max_rows: 50,
        },
    };
    beforeEach(() => {
        resetPlatformState();
        bootstrap();
        fetchMock = installFetchMock();
        wsCalls.length = 0;
        datasourceWs.testError = null;
        originalWsRequest = platformWs.request;
        platformWs.request = async (opts) => {
            if (opts.type === 'flows/code/allowance_requested') {
                return { included_ms: 60000, remaining_ms: 45000, price_per_second: 1, renews_at: '2027-01-01T00:00:00Z' };
            }
            if (opts.type === 'flows/code/analyze_requested') {
                wsCalls.push(opts);
                const language = isPlainRecord(opts.payload) ? opts.payload.language : null;
                const entrypoints = language === 'typescript' ? ['run', 'helper'] : language === 'go' ? null : ['run'];
                return { language, entrypoints, contract: {} };
            }
            if (opts.type === 'flows/code/validate_requested') {
                wsCalls.push(opts);
                return { valid: true, warnings: [] };
            }
            if (opts.type === 'flows/code/editor_state_requested') {
                wsCalls.push(opts);
                return { variables: {} };
            }
            if (opts.type === 'flows/datasources/list_requested') {
                wsCalls.push(opts);
                return datasourceListPage;
            }
            if (opts.type === 'flows/datasources/test_requested') {
                wsCalls.push(opts);
                if (datasourceWs.testError !== null) {
                    throw new WsTransportError(datasourceWs.testError, 'ws_command_failed');
                }
                return datasourceWs.testResult;
            }
            if (opts.type === 'flows/datasources/introspect_requested') {
                wsCalls.push(opts);
                return datasourceWs.introspectResult;
            }
            if (opts.type === 'flows/datasources/create_requested') {
                wsCalls.push(opts);
                return datasourceWs.createResult;
            }
            if (opts.type === 'flows/datasources/update_requested') {
                wsCalls.push(opts);
                return datasourceWs.updateResult;
            }
            if (opts.type === 'flows/resources/list_requested') {
                wsCalls.push(opts);
                return { items: [], total: 0, limit: 200, offset: 0 };
            }
            if (opts.type === 'flows/agent_skills/list_requested') {
                wsCalls.push(opts);
                return { items: [], total: 0, limit: 200, offset: 0 };
            }
            if (opts.type === 'flows/resources/update_requested') {
                wsCalls.push(opts);
                return opts.payload;
            }
            if (opts.type === 'flows/registry/providers_list_requested') {
                wsCalls.push(opts);
                return { items: [{ value: 'openrouter', label: 'OpenRouter' }] };
            }
            if (opts.type === 'flows/registry/models_list_requested') {
                wsCalls.push(opts);
                return { items: ['test-model'] };
            }
            if (opts.type === 'flows/llm_context/resolve_parent_requested') {
                wsCalls.push(opts);
                return {
                    resolved: {
                        profile: 'standard',
                        mode: 'smart',
                        retrieval: { mode: 'hybrid' },
                        budget: 'medium',
                    },
                    profiles: ['standard'],
                    budgets: ['medium'],
                };
            }
            if (opts.type === 'secrets/variables/list_requested') {
                return { items: [], total: 0, limit: 200, offset: 0 };
            }
            if (opts.type === 'worktracker/work_queues/list_requested') {
                wsCalls.push(opts);
                return {
                    items: [
                        {
                            work_queue_id: 'wq_support',
                            work_queue_slug: 'support',
                            name: 'Support',
                            description: null,
                        },
                    ],
                    total: 1,
                    limit: 200,
                    offset: 0,
                };
            }
            return originalWsRequest.call(platformWs, opts);
        };
    });
    afterEach(() => {
        platformWs.request = originalWsRequest;
        fetchMock.uninstall();
        fixtureCleanup();
    });

    it('flows-llm-node-editor рендерит секции', async () => {
        const node = { node_id: 'a', node_type: 'llm_node', name: 'A', prompt: 'hi', tools: [] };
        const el = await fixture<TestEl>(html`
            <flows-llm-node-editor .nodeId=${'a'} .flowId=${'demo'} .branchId=${'base'}
                .nodeConfig=${node} .flowNodeType=${'llm_node'} .flowVariables=${{}} .graphNodes=${[]}>
            </flows-llm-node-editor>
        `);
        await elementUpdated(el);
        const base = qs(shadow(el), 'flows-base-node-editor');
        expect(base).to.not.be.null;
        const blocks = qsa(base!, 'section.block');
        expect(blocks.length).to.be.greaterThanOrEqual(6);
        expect(qs(base!, 'platform-llm-context-editor')).to.not.be.null;
        const detailsLeftover = qsa(base!, 'details');
        expect(detailsLeftover.length).to.equal(0);
    });

    it('сохраняет право выбора на шаге, не меняя общий ресурс и специализированные шаги', async () => {
        const llm = { llm_resource_key: 'shared', temperature: 0.4 };
        const node = { node_id: 'a', node_type: 'llm_node', name: 'A', prompt: 'hi', llm };
        const el = await fixture<TestEl>(html`
            <flows-llm-node-editor node-id="a" flow-id="demo" branch-id="base"
                .nodeConfig=${node} .flowNodeType=${'llm_node'} .flowVariables=${{}} .graphNodes=${[]}>
            </flows-llm-node-editor>`);
        const toggle = () => qsa(shadow(el), 'platform-field').find(
            field => field.label === el.t('llm_node_editor.allow_model_selection'),
        );
        await elementUpdated(el);
        const field = toggle();
        if (!field) throw new Error('Missing chat model permission');
        expect(field.value).to.equal(false);
        const changed = oneEvent(el, 'change');
        field.dispatchEvent(new CustomEvent('change', { detail: { value: true } }));
        expect((await changed).detail.patch.llm).to.deep.equal({ ...llm, allow_model_selection: true });
        const fixed = { provider: 'openai', model: 'gpt-4o' };
        const shared = { resource_type: 'llm', config: fixed };
        for (const config of [
            { llm: { ...fixed, allow_model_selection: true } },
            { llm, resources: { shared } },
            { llm: { llm_resource_key: 'shared', provider: 'openai', model: 'other' }, resources: { shared } },
            { llm: { temperature: 0.4 }, resources: { shared } },
        ]) {
            el.nodeConfig = { ...node, ...config };
            await elementUpdated(el);
            expect(toggle()).to.equal(undefined);
            const hint = qs(shadow(el), '.block-hint[role="status"]').textContent;
            expect(hint).to.contain(el.t('llm_node_editor.model_fixed'));
            expect(hint).to.contain('openai · ' + ('model' in config.llm && config.llm.model === 'other' ? 'other' : 'gpt-4o'));
        }
        el.nodeConfig = { ...node, llm: { llm_resource_key: 'shared', model: 'other' }, resources: { shared } };
        await elementUpdated(el);
        expect(toggle()).to.equal(undefined);
        const incomplete = qs(shadow(el), '.block-hint[role="status"]').textContent;
        expect(incomplete).to.contain(el.t('llm_node_editor.model_incomplete'));
        expect(incomplete).not.to.contain('openai · other');
        el.nodeConfig = { ...node, llm: { provider: 'openai' } };
        await elementUpdated(el);
        expect(toggle()).to.equal(undefined);
        expect(qs(shadow(el), '.block-hint[role="status"]').textContent).to.contain(el.t('llm_node_editor.model_incomplete'));
        el.nodeConfig = { ...node, llm: { allow_model_selection: true } };
        await elementUpdated(el);
        expect(toggle()?.value).to.equal(true);
        el.nodeConfig = { ...node, llm_capability: 'llm_vision', llm: { ...llm, allow_model_selection: true } };
        await elementUpdated(el);
        expect(toggle()).to.equal(undefined);
    });

    it('flows-llm-node-editor structured_output скрывает react секцию', async () => {
        const node = { node_id: 'a', node_type: 'llm_node', name: 'A', structured_output: true };
        const el = await fixture<TestEl>(html`
            <flows-llm-node-editor .nodeId=${'a'} .flowId=${'demo'} .branchId=${'base'}
                .nodeConfig=${node} .flowNodeType=${'llm_node'} .flowVariables=${{}} .graphNodes=${[]}>
            </flows-llm-node-editor>
        `);
        await elementUpdated(el);
        const base = qs(shadow(el), 'flows-base-node-editor');
        const titles = Array.from(qsa(base!, 'section.block .block-title')).map((s) => s.textContent);
        expect(titles.length).to.be.lessThanOrEqual(7);
        expect(titles.some((title) => title.includes('section_react') || title.includes('ReAct'))).to.equal(false);
        expect(qs(base!, 'platform-llm-context-editor')).to.not.be.null;
    });

    it('flows-llm-node-editor structured_output скрывает Skills секцию', async () => {
        const node = {
            node_id: 'a',
            node_type: 'llm_node',
            name: 'A',
            structured_output: true,
            agent_skills: ['networkle'],
        };
        const el = await fixture<TestEl>(html`
            <flows-llm-node-editor .nodeId=${'a'} .flowId=${'demo'} .branchId=${'base'}
                .nodeConfig=${node} .flowNodeType=${'llm_node'} .flowVariables=${{}} .graphNodes=${[]}>
            </flows-llm-node-editor>
        `);
        await elementUpdated(el);
        const base = q(shadow(el), 'flows-base-node-editor');
        const titles = Array.from(qsa(base!, 'section.block .block-title')).map((s) => s.textContent);
        expect(titles.some((title) => title.includes('Skills') || title.includes('section_agent_skills'))).to.equal(false);
        expect(q(base!, '.chip')).to.be.null;
    });

    it('flows-base-node-editor очищает llm_context_resource_key при удалении context resource', async () => {
        const node = {
            node_id: 'a',
            node_type: 'llm_node',
            name: 'A',
            resources: { ctx: { resource_id: 'ctx' } },
            llm_context_resource_key: 'ctx',
        };
        const el = await fixture<TestEl>(html`
            <flows-llm-node-editor .nodeId=${'a'} .flowId=${'demo'} .branchId=${'base'}
                .nodeConfig=${node} .flowNodeType=${'llm_node'} .flowVariables=${{}} .graphNodes=${[]}>
            </flows-llm-node-editor>
        `);
        await elementUpdated(el);

        let last: { patch: Record<string, unknown> } | null = null;
        el.addEventListener('change', (e) => { last = (e as CustomEvent).detail; });
        const base = q(shadow(el), 'flows-base-node-editor');
        base!._onRemoveResource('ctx');

        expect(last!.patch.resources).to.deep.equal({});
        expect(last!.patch.llm_context_resource_key).to.equal(null);
    });

    it('opening a tool reference never rewrites the code node', async () => {
        const patches: unknown[] = [];
        const node = { node_id: 'a', node_type: 'code', tool_id: 'calculator', language: 'go' };
        const el = await fixture<TestEl>(html`
            <flows-code-node-editor .nodeId=${'a'} .flowId=${'demo'} .branchId=${'base'}
                .nodeConfig=${node} .flowNodeType=${'code'}
                @change=${(event: CustomEvent) => patches.push(event.detail)}>
            </flows-code-node-editor>
        `);
        await elementUpdated(el);
        expect(patches).to.deep.equal([]);
        expect(el.nodeConfig).to.equal(node);
        expect(el.nodeConfig).not.to.have.property('code');
    });

    it('flows-code-node-editor — вкладки Код / Схема', async () => {
        const node = { node_id: 'a', node_type: 'code', name: 'A', code: 'print(1)' };
        const el = await fixture<TestEl>(html`
            <flows-code-node-editor .nodeId=${'a'} .flowId=${'demo'} .branchId=${'base'}
                .nodeConfig=${node} .flowNodeType=${'code'}>
            </flows-code-node-editor>
        `);
        await elementUpdated(el);
        const workbench = qs(shadow(el), 'flows-code-workbench');
        expect(workbench).to.not.be.null;
        await elementUpdated(workbench);
        const [mainTabs] = codeEditorToolbarControls(workbench);
        expect(mainTabs).to.not.be.undefined;
        const tabs = segmentedSegments(mainTabs);
        expect(tabs.length).to.be.greaterThanOrEqual(2);
        tabs[1]!.click();
        await elementUpdated(workbench);
        await elementUpdated(el);
        const schemaEditor = qs(shadow(workbench), 'platform-schema-editor');
        expect(schemaEditor).to.not.be.null;
    });

    it('flows-code-node-editor — round-trip Код → Схема → Код сохраняет code', async () => {
        const node = { node_id: 'a', node_type: 'code', name: 'A', code: 'print(1)' };
        const el = await fixture<TestEl>(html`
            <flows-code-node-editor .nodeId=${'a'} .flowId=${'demo'} .branchId=${'base'}
                .nodeConfig=${node} .flowNodeType=${'code'}>
            </flows-code-node-editor>
        `);
        await elementUpdated(el);
        const workbench = qs(shadow(el), 'flows-code-workbench');
        await elementUpdated(workbench);

        const patches: { patch: Record<string, unknown> }[] = [];
        el.addEventListener('change', (e) => { patches.push((e as CustomEvent).detail); });

        const [mainTabs] = codeEditorToolbarControls(workbench);
        const tabs = segmentedSegments(mainTabs);
        tabs[1]!.click();
        await elementUpdated(workbench);
        await elementUpdated(el);

        tabs[0]!.click();
        await elementUpdated(workbench);
        await elementUpdated(el);

        const codePatches = patches
            .map((detail) => detail.patch)
            .filter((patch) => patch && typeof patch.code === 'string');
        for (const patch of codePatches) {
            expect(patch.code).to.not.equal('secondary');
        }

        const pyEditor = qs(shadow(workbench), 'flows-code-editor[language="python"]');
        expect(pyEditor).to.not.be.null;
        await elementUpdated(pyEditor);
        expect((pyEditor as TestEl).value).to.equal('print(1)');
    });

    it('сохраняет независимые имена функций и исходники входа и проверки', async () => {
        const input = { type: 'inline_code', language: 'python', entrypoint: 'ask', source: '\ndef ask(): return "hello"\n' };
        const check = { type: 'code', language: 'javascript', entrypoint: 'grade', source: 'function grade() { return true; }\n' };
        await ensureTokensLoaded();
        const testCase = { case_id: 'functions', turns: [{ input, checks: [check] }] };
        const el = await fixture<TestEl>(html`
            <flows-evaluation-case-editor .suite=${{ suite_id: "example" }} .testCase=${testCase}></flows-evaluation-case-editor>
        `);
        await elementUpdated(el);
        const group = qs(shadow(el), '.turn-scroll').parentElement!;
        expectToolbarGeometry([
            qs(shadow(qs(group, 'platform-segmented-control')), '.root'),
            ...[...group.querySelectorAll('platform-button')].map(btn => qs(shadow(btn), 'button')),
        ]);
        const turn = el._activeTurn();
        expect(el._buildInput(turn)).to.deep.equal(input);
        expect(el._buildCheck(turn)).to.deep.equal(check);
    });

    function expectToolbarBounds(header: HTMLElement, expand: HTMLElement) {
        const row = header.getBoundingClientRect();
        const button = expand.getBoundingClientRect();
        const offset = parseFloat(getComputedStyle(qs(shadow(expand), 'button'), '::before').insetInlineEnd);
        expect(button.right - offset).to.be.closeTo(row.right, 5);
        expect(row.height).to.equal(innerWidth <= 767 ? 49 : button.height + 9);
        expect(header.scrollWidth).to.equal(header.clientWidth);
    }

    it('keeps one toolbar and a fixed fullscreen control across editing, debugging and overflow', async function () {
        this.timeout(15000);
        await ensureTokensLoaded();
        fetchMock.uninstall();
        const previous = { width: window.innerWidth, height: window.innerHeight };
        const workbench = await fixture<TestEl>(html`
            <flows-code-workbench .scopeKey=${'node'} code="def run(): pass" entrypoint="run"></flows-code-workbench>
        `);
        const root = shadow(workbench);
        const editor = qs(root, 'flows-code-editor');
        const bar = qs(shadow(editor), '.editor-header');
        const expand = qs(bar, '.editor-header-trailing');
        const field = qs(root, '.entrypoint');
        const picker = qs(root, '.language-picker');
        const frame = async () => {
            await new Promise(requestAnimationFrame);
            await new Promise(requestAnimationFrame);
        };
        try {
            await document.fonts.ready;
            await waitUntil(() => q(shadow(qs(picker, 'platform-icon[colored]')), 'svg'), 'language icon');
            for (const width of [1440, 874, 705, 390, 320]) {
                await setViewport({width, height: 660});
                await frame();
                await waitUntil(() => Boolean(q(root, '.toolbar-more')) === (width < 874), 'toolbar layout');
                await elementUpdated(workbench);
                const before = expand.getBoundingClientRect();
                const row = bar.getBoundingClientRect();
                const source = qs(shadow(editor), '#cm-wrap');
                expect(source.getBoundingClientRect().top).to.be.closeTo(row.bottom, 1);
                expectToolbarBounds(bar, expand);
                expect(qsa(root, '.verify-code')).to.have.length(1);
                const start = qs(bar, '[data-debug="start"]');
                const controls = [picker, field, start, expand];
                if (width <= 767) {
                    const shell = qs(shadow(field), 'platform-field-shell');
                    const buttons = [picker, qs(root, '.toolbar-more'), start, expand];
                    const surfaces = [qs(shadow(shell), 'fieldset'), ...buttons.map(btn => qs(shadow(btn), 'button'))];
                    if (width === 705) surfaces.push(qs(root, '.toolbar-start-wrap > .price-action'));
                    for (const control of surfaces) {
                        const bounds = control.getBoundingClientRect();
                        expect(bounds.height, width + ' ' + control.localName).to.equal(36);
                        expect(bounds.top, 'toolbar alignment').to.be.closeTo(before.top, 0.5);
                    }
                    const icon = qs(shadow(start), 'platform-icon');
                    expect(icon.getBoundingClientRect().width).to.equal(16);
                    const x = before.left + before.width / 2;
                    for (const y of [before.top - 5, before.bottom + 5]) {
                        expect(shadow(expand).elementFromPoint(x, y), 'fullscreen hit area').to.equal(qs(shadow(expand), 'button'));
                    }
                }
                if (width >= 874) {
                    const tabs = qs(root, 'platform-segmented-control');
                    const group = qs(shadow(tabs), '[part=group]');
                    const shell = qs(shadow(field), 'platform-field-shell');
                    const surfaces = [group, qs(shadow(shell), 'fieldset'), qs(root, '.price-action'), picker];
                    const heights = surfaces.map(control => control.getBoundingClientRect().height);
                    expect(new Set(heights).size, width + ' ' + heights).to.equal(1);
                    const radii = surfaces.map(control => getComputedStyle(control).borderTopLeftRadius);
                    expect(new Set(radii).size, radii.join(',')).to.equal(1);
                    expect(parseFloat(radii[0] ?? '')).to.be.at.least(tabs.clientHeight / 2);
                } else {
                    const more = qs(root, '.toolbar-more');
                    more.click();
                    await frame();
                    const actions = qs(root, '.toolbar-options');
                    expect(actions.getBoundingClientRect().width).to.be.greaterThan(0);
                    expect(actions.getBoundingClientRect().right).to.be.at.most(width);
                    for (const item of ['.examples-button', '.verify-code', 'platform-segmented-control']) {
                        expect(qs(root, item).getBoundingClientRect().width).to.be.greaterThan(0);
                    }
                    more.click();
                    await frame();
                    await waitUntil(() => actions.getBoundingClientRect().width === 0, 'overflow closed');
                }
                let right = row.left;
                for (const control of controls) {
                    const rect = control.getBoundingClientRect();
                    expect(rect.left, width + ' ' + control.className).to.be.at.least(right - 1);
                    expect(rect.width).to.be.at.least(36);
                    expect(rect.top + rect.height / 2).to.be.closeTo(before.top + before.height / 2, 1);
                    right = rect.right;
                }
                await executeServerCommand('review-screenshot', {
                    path: '/tmp/flows-edit-' + width + '.png', x: 8, y: Math.round(row.top), width: width - 16, height: 136,
                });
                editor._debugId = 'running';
                await elementUpdated(editor);
                await frame();
                expect(picker.getBoundingClientRect().width).to.equal(0);
                expect(qsa(bar, '[data-debug]')).to.have.length(5);
                expect(qs(bar, '.editor-header-trailing')).to.equal(expand);
                expect(expand.getBoundingClientRect().left).to.be.closeTo(before.left, 0.5);
                expect(expand.getBoundingClientRect().top).to.be.closeTo(before.top, 0.5);
                expect(bar.getBoundingClientRect().height).to.equal(row.height);
                editor._debugId = '';
                await elementUpdated(editor);
                await frame();
                expect(qs(root, '.entrypoint')).to.equal(field);
                expect(field.value).to.equal('run');
                expect(picker.getBoundingClientRect().width).to.be.greaterThan(0);
            }
        } finally {
            editor._debugId = '';
            await setViewport(previous);
        }
    });

    async function takeReviewScreenshot(editor: Element, name: string) {
        const box = editor.getBoundingClientRect();
        await executeServerCommand('review-screenshot', {
            path: `/tmp/lara-inline-${name}.png`, x: 0, y: Math.max(0, box.top - 8),
            width: window.innerWidth, height: box.height + 16,
        });
    }

    async function activateReviewButton(control: Element) {
        await executeServerCommand('activate-button', {
            name: control.getAttribute('aria-label'), touch: navigator.maxTouchPoints > 0,
        });
    }

    it('Lara показывает строки прямо в CodeMirror и не меняет код до решения, в том числе на узком экране', async function () {
        this.timeout(20_000);
        await ensureTokensLoaded();
        fetchMock.uninstall();
        await bootstrapLocalizedTestBus('flows', {
            factories: [codeAllowanceOp, codeLspSessionOp, codeDebugOp, codeValidateOp, codeAnalyzeOp, codeEditorStateOp],
        });
        const before = 'async def run(args, state):\n    result = await tools.call("docs_search", **args)\n    return {"result": result}';
        const after = 'async def run(args, state):\n    query = args["query"].strip()\n    result = await tools.call("docs_search", query=query)\n    return {"result": result}';
        const target = { code: before };
        const workbench = await fixture<TestEl>(html`
            <flows-code-workbench .scopeKey=${'node'} .reviewTarget=${target} .code=${before} entrypoint="run"></flows-code-workbench>
        `);
        const parent = shadow(workbench);
        const editor = qs(parent, 'flows-code-editor');
        editor.disableLsp = true;
        await waitUntil(() => !!q(shadow(editor), '.cm-content'), 'editor mounted');
        const changes = [{ label: 'Код', sourceCode: true, before, after }];
        const abort = new AbortController();
        const previous = { width: window.innerWidth, height: window.innerHeight };
        const originalBackground = document.documentElement.style.background;
        document.documentElement.style.background = 'var(--bg-primary)';
        const originalTheme = document.documentElement.dataset.theme;
        try {
            const decision = reviewChanges(target, changes, abort.signal);
            const review = qs(parent, 'platform-draft-review');
            await waitUntil(() => !!q(shadow(editor), '.cm-lara-addition'), 'added lines in CodeMirror');
            const removed = qs(shadow(editor), '.cm-lara-removed');
            const addition = qs(shadow(editor), '.cm-lara-addition');
            expect(removed.textContent).to.include('**args');
            expect(addition.textContent).to.include('query=query');
            expect(getComputedStyle(removed).backgroundColor).not.to.equal(getComputedStyle(addition).backgroundColor);
            expect(editor.value).to.equal(before);
            expect(editor._editorView.state.doc.toString()).to.equal(before);
            expect(q(document, 'platform-confirm-modal[open]')).to.equal(null);
            const apply = qs(shadow(review), '[data-action="apply"]');
            const reject = qs(shadow(review), '[data-action="reject"]');
            expect(review.assignedSlot?.parentElement?.classList.contains('editor-header')).to.equal(true);
            expect(q(shadow(editor), 'slot[name="toolbar-start"]')).to.equal(null);
            for (const [width, theme] of [[840,'dark'], [840,'light'], [390,'dark'], [390,'light']] as const) {
                document.documentElement.dataset.theme = theme;
                await setViewport({width, height: 610});
                await elementUpdated(review);
                await new Promise(resolve => requestAnimationFrame(resolve));
                for (const control of [apply, reject]) {
                    const box = control.getBoundingClientRect();
                    expect(box.width).to.be.greaterThan(29);
                    expect(box.left).to.be.at.least(0);
                    expect(box.right).to.be.at.most(width + 1);
                    expect(box.bottom).to.be.at.most(610);
                }
                expect(reject.getBoundingClientRect().right).to.be.at.most(apply.getBoundingClientRect().left);
                await takeReviewScreenshot(editor, `${width}-${theme}`);
            }
            await activateReviewButton(reject);
            expect(await decision).to.equal('rejected');
            await waitUntil(() => !q(shadow(editor), '.cm-lara-addition'));
            expect(editor._editorView.state.doc.toString()).to.equal(before);
            expect(q(shadow(editor), 'slot[name="toolbar-start"]')).not.to.equal(null);
        } finally {
            document.documentElement.style.background = originalBackground;
            if (originalTheme) document.documentElement.dataset.theme = originalTheme;
            else delete document.documentElement.dataset.theme;
            abort.abort();
            await setViewport(previous);
        }
    });

    it('Lara приводит к первой правке и листает удалённые друг от друга фрагменты, хидер всегда доступен', async function () {
        this.timeout(20_000);
        await ensureTokensLoaded();
        fetchMock.uninstall();
        await bootstrapLocalizedTestBus('flows', {
            factories: [codeAllowanceOp, codeLspSessionOp, codeDebugOp, codeValidateOp, codeAnalyzeOp, codeEditorStateOp],
        });
        const lines = Array.from({length: 240}, (_, i) => `    value_${i} = ${i}`);
        const before = lines.join('\n');
        lines[80] = '    value_80 = sanitize(query)';
        lines.splice(185, 1);
        lines.push('    return result');
        const target = {code: before};
        const workbench = await fixture<TestEl>(html`
            <flows-code-workbench .scopeKey=${'node'} .reviewTarget=${target} .code=${before} entrypoint="run"></flows-code-workbench>
        `);
        const parent = shadow(workbench);
        const editor = qs(parent, 'flows-code-editor');
        editor.disableLsp = true;
        const root = shadow(editor);
        const abort = new AbortController();
        const previous = {width: window.innerWidth, height: window.innerHeight};
        const originalTheme = document.documentElement.dataset.theme;
        const originalBackground = document.documentElement.style.background;
        document.documentElement.style.background = 'var(--bg-primary)';
        document.documentElement.dataset.theme = 'dark';
        try {
            await setViewport({width: 840, height: 610});
            await waitUntil(() => !!q(root, '.cm-content'), 'editor mounted');
            const pending = reviewChanges(target, [{label:'Код', sourceCode:true, before, after:lines.join('\n')}], abort.signal);
            const review = qs(parent, 'platform-draft-review');
            const actions = shadow(review);
            const visible = (text: string) => {
                const scroller = qs(root, '.cm-scroller').getBoundingClientRect();
                return Array.from(root.querySelectorAll('.cm-lara-removed, .cm-lara-addition')).some(element => {
                    const rect = element.getBoundingClientRect();
                    return element.textContent?.includes(text) && rect.top >= scroller.top - 1 && rect.bottom <= scroller.bottom + 1;
                });
            };
            await waitUntil(() => visible('sanitize'), 'first change on screen');
            expect(qs(actions, '.navigation').textContent).to.include('1 / 3');
            await takeReviewScreenshot(editor, 'multi');
            await activateReviewButton(qs(actions, '[data-action="next"]'));
            await waitUntil(() => visible('value_185'), 'deletion on screen');
            expect(qs(actions, '.navigation').textContent).to.include('2 / 3');
            await setViewport({width: 390, height: 610});
            await activateReviewButton(qs(actions, '[data-action="next"]'));
            await waitUntil(() => visible('return result'), 'last insertion on screen');
            expect(qs(actions, '.navigation').textContent).to.include('3 / 3');
            expect(qs(actions, '[data-action="apply"]').getBoundingClientRect().right).to.be.at.most(390);
            expect(review.getBoundingClientRect().top).to.be.at.least(0);
            await takeReviewScreenshot(editor, 'multi-small');
            await activateReviewButton(qs(actions, '[data-action="next"]'));
            await waitUntil(() => visible('sanitize'), 'next wraps to first');
            await activateReviewButton(qs(actions, '[data-action="previous"]'));
            await waitUntil(() => visible('return result'), 'previous wraps to last');
            await activateReviewButton(qs(actions, '[data-action="apply"]'));
            expect(await pending).to.equal('accepted');
            await waitUntil(() => !!q(root, 'slot[name="toolbar-start"]'), 'normal editor toolbar restored');
            expect(q(root, '.cm-lara-removed, .cm-lara-addition')).to.equal(null);
            const insertion = before.split('\n');
            insertion.splice(42, 0, ...Array.from({ length: 65 }, (_, i) => `    added_${i} = ${i}`));
            const tall = reviewChanges(target, [{label:'Код', sourceCode:true, before, after:insertion.join('\n')}], abort.signal);
            await waitUntil(() => {
                const addition = q(root, '.cm-lara-addition');
                if (!addition) return false;
                const scroller = qs(root, '.cm-scroller').getBoundingClientRect();
                const top = addition.getBoundingClientRect().top;
                return top >= scroller.top && top < scroller.bottom - 30;
            }, 'first lines of a tall insertion in view');
            abort.abort();
            expect(await tall).to.equal('cancelled');
            await waitUntil(() => !!q(root, 'slot[name="toolbar-start"]'), 'toolbar restored after cancellation');
        } finally {
            abort.abort();
            document.documentElement.style.background = originalBackground;
            if (originalTheme) document.documentElement.dataset.theme = originalTheme;
            else delete document.documentElement.dataset.theme;
            await setViewport(previous);
        }
    });

    it('keeps long function names and Russian actions on one line including fullscreen', async () => {
        await ensureTokensLoaded();
        fetchMock.uninstall();
        await bootstrapLocalizedTestBus('flows', {
            factories: [codeAllowanceOp, codeLspSessionOp, codeDebugOp, codeValidateOp, codeAnalyzeOp, codeEditorStateOp],
        });
        const previous = { width: window.innerWidth, height: window.innerHeight };
        const code = [
            'async def run(args, state):',
            '    variables = dict(state.variables)',
            '    per_query_limit = int(variables.get("per_query_limit") or 6)',
            '    max_leads = int(variables.get("max_leads") or 25)',
            '    return max_leads',
        ].join('\n');
        const workbench = await fixture<TestEl>(html`
            <flows-code-workbench .scopeKey=${'node'} .code=${code} entrypoint="run"></flows-code-workbench>
        `);
        const root = shadow(workbench);
        const editor = qs(root, 'flows-code-editor');
        editor.disableLsp = true;
        const header = qs(shadow(editor), '.editor-header');
        const expand = qs(header, '.editor-header-trailing');
        const picker = qs(root, '.language-picker');
        const field = qs(root, '.entrypoint');
        try {
            await document.fonts.ready;
            await waitUntil(() => q(shadow(qs(picker, 'platform-icon[colored]')), 'svg'), 'language icon');
            for (const width of [1110, 860, 710, 390, 320]) {
                await setViewport({width, height: 640});
                const more = () => q(root, '.toolbar-more');
                await waitUntil(() => Boolean(more()) === (width < 860)
                    && Boolean(q(root, '.toolbar-start-wrap > .price-action')) === (width >= 710), 'toolbar layout');
                await new Promise(requestAnimationFrame);
                const row = header.getBoundingClientRect();
                expectToolbarBounds(header, expand);
                expect(field.getBoundingClientRect().width, `entrypoint at ${width}px`).to.be.at.least(80);
                if (width === 1110) {
                    expect(qs(root, '.verify-code').textContent).to.contain('Проверить код');
                    await executeServerCommand('review-screenshot', {
                        path: '/tmp/flows-edit-ru.png', x: 8, y: Math.round(row.top), width: 1094, height: 161,
                    });
                    workbench.entrypoint = 'select_matching_leads_with_the_longest_name_in_the_entire_workspace';
                    await elementUpdated(workbench);
                }
                if (width === 320) {
                    const trigger = qs(shadow(qs(root, '.toolbar-more')), 'button');
                    expect(trigger.getAttribute('aria-haspopup')).to.equal('dialog');
                    trigger.click();
                    const options = qs(root, '.toolbar-options');
                    await waitUntil(() => trigger.getAttribute('aria-expanded') === 'true');
                    await new Promise(requestAnimationFrame);
                    expect(options.getBoundingClientRect().left).to.be.at.least(0);
                    expect(options.getBoundingClientRect().right).to.be.at.most(width);
                    const check = qs(options, '.verify-code');
                    expect(check.textContent).to.contain('Проверить код');
                    await executeServerCommand('review-screenshot', {
                        path: '/tmp/flows-edit-more.png', x: 8, y: Math.round(row.top), width: 304, height: 290,
                    });
                    trigger.click();
                    await waitUntil(() => trigger.getAttribute('aria-expanded') === 'false');
                    expand.click();
                    await waitUntil(() => editor.matches(':popover-open'), 'fullscreen');
                    expect(header.scrollWidth).to.equal(header.clientWidth);
                    expect(qs(root, '.entrypoint').value).to.equal(workbench.entrypoint);
                    expand.click();
                    await waitUntil(() => !editor.matches(':popover-open'), 'fullscreen closed');
                }
            }
        } finally {
            await setViewport(previous);
        }
    });

    it('выбор функции — поиск в исходнике без запуска и запросов на каждую букву', async () => {
        const code = 'export const run = () => 1; function helper() {}';
        const workbench = await fixture<TestEl>(html`
            <flows-code-workbench language="typescript" .code=${code} entrypoint="run"></flows-code-workbench>
        `);
        const field = qs(shadow(workbench), 'platform-field.entrypoint');
        const picker = qs(shadow(field), 'platform-field-enum');
        const input = qs<HTMLInputElement>(shadow(picker), 'input[role=combobox]');
        const requests = () => wsCalls.filter(call => call.type === 'flows/code/analyze_requested');
        expect(input.value).to.equal('run');
        expect(requests()).to.have.length(0);
        qs(field, '[slot=prefix]').click();
        await waitUntil(() => !!q(shadow(picker), '[data-enum-value="helper"]'), 'functions loaded');
        expect(requests()[0]?.payload).to.deep.equal({ language: 'typescript', code });
        expect(q(shadow(picker), '[data-enum-value=""]')).to.equal(null);
        expect(qs(shadow(picker), 'platform-popover').anchor).to.equal(field);
        input.value = 'hel';
        input.dispatchEvent(new InputEvent('input', { bubbles: true }));
        await elementUpdated(picker);
        const changed = oneEvent(workbench, 'code-workbench-change');
        input.dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter', bubbles: true }));
        expect((await changed).detail).to.deep.equal({ type: 'entrypoint', value: 'helper' });
        workbench.entrypoint = 'helper';
        await elementUpdated(workbench);
        input.click();
        await elementUpdated(picker);
        expect(requests()).to.have.length(1);
        expect(wsCalls.some(call => call.type === 'flows/code/validate_requested')).to.equal(false);
    });

    it('выбор функции — новый исходник, ручное имя в черновике и сброс в авто', async () => {
        const workbench = await fixture<TestEl>(html`
            <flows-code-workbench language="python" code="def run(): pass" entrypoint="run"></flows-code-workbench>
        `);
        const field = qs(shadow(workbench), 'platform-field.entrypoint');
        const picker = qs(shadow(field), 'platform-field-enum');
        const input = qs<HTMLInputElement>(shadow(picker), 'input[role=combobox]');
        input.click();
        await waitUntil(() => !!q(shadow(picker), '[data-enum-value="run"]'), 'single function');
        const reset = oneEvent(workbench, 'code-workbench-change');
        qs(shadow(picker), '[data-enum-value=""]').click();
        expect((await reset).detail).to.deep.equal({ type: 'entrypoint', value: null });
        await elementUpdated(picker);
        expect(input.getAttribute('aria-expanded'), 'выбор по клику закрывает список функций').to.equal('false');
        workbench.language = 'go';
        workbench.entrypoint = '';
        workbench.code = 'package main\nfunc Start(';
        await elementUpdated(workbench);
        input.click();
        input.value = 'Start';
        input.dispatchEvent(new InputEvent('input', { bubbles: true }));
        await waitUntil(() => !!q(shadow(picker), '[data-enum-value="Start"]'), 'manual entry');
        expect(q(shadow(picker), '[data-enum-value="run"]')).to.equal(null);
        const changed = oneEvent(workbench, 'code-workbench-change');
        qs(shadow(picker), '[data-enum-value="Start"]').click();
        expect((await changed).detail).to.deep.equal({ type: 'entrypoint', value: 'Start' });
        expect(wsCalls.filter(call => call.type === 'flows/code/analyze_requested').map(call => call.payload))
            .to.deep.equal([{ language: 'python', code: 'def run(): pass' }, { language: 'go', code: workbench.code }]);
    });

    it('flows-code-node-editor — имя функции одинаково при проверке и сохранении', async () => {
        const node = { code: 'def helper(): pass\ndef answer(): pass', entrypoint: 'answer' };
        const el = await fixture<TestEl>(html`
            <flows-code-node-editor .nodeId=${'a'} .flowId=${'demo'} .branchId=${'base'}
                .nodeConfig=${node}></flows-code-node-editor>
        `);
        const workbench = qs(shadow(el), 'flows-code-workbench') as TestEl;
        await elementUpdated(workbench);
        const field = qs(shadow(workbench), 'platform-field.entrypoint');
        expect(workbench._validationPayload().entrypoint).to.equal('answer');
        for (const value of [' helper ', '']) {
            const changed = oneEvent(el, 'change');
            field.dispatchEvent(new CustomEvent('change', { detail: { value }, bubbles: true, composed: true }));
            const { detail } = await changed;
            expect(detail.patch).to.deep.equal({ entrypoint: value.trim() || null });
            el.nodeConfig = { ...node, ...detail.patch };
            await elementUpdated(el);
            await elementUpdated(workbench);
            expect(workbench._validationPayload().entrypoint).to.equal(detail.patch.entrypoint);
        }
    });

    it('flows-code-node-editor — переключение языка кода эмитит language patch', async () => {
        const node = { node_id: 'a', node_type: 'code', name: 'A', code: '' };
        const el = await fixture<TestEl>(html`
            <flows-code-node-editor .nodeId=${'a'} .flowId=${'demo'} .branchId=${'base'}
                .nodeConfig=${node} .flowNodeType=${'code'}>
            </flows-code-node-editor>
        `);
        await elementUpdated(el);
        const workbench = qs(shadow(el), 'flows-code-workbench');
        await elementUpdated(workbench);
        const picker = qs(shadow(workbench), '.language-picker');
        expect(qs(picker, 'platform-icon[colored]').getAttribute('name')).to.equal('python');
        const trigger = qs(shadow(picker), 'button');
        expect(trigger.getAttribute('aria-haspopup')).to.equal('menu');
        trigger.click();
        const menu = qs(shadow(workbench), 'platform-menu');
        await waitUntil(() => menu.getBoundingClientRect().width > 0, 'language list');
        expect(trigger.getAttribute('aria-expanded')).to.equal('true');
        const buttons = qsa(shadow(menu), '[role="menuitemradio"]');
        expect(buttons.length).to.equal(5);
        expect(qs(shadow(menu), '[aria-checked=true]').textContent?.trim()).to.equal('Python');
        const tsButton = qs(shadow(menu), '[data-menu-item="typescript"]');
        expect(qs(tsButton, 'platform-icon[colored]').getAttribute('name')).to.equal('typescript');
        const csharp = qs(shadow(menu), '[data-menu-item="csharp"]');
        expect(qs(csharp, 'platform-icon[colored]').getAttribute('aria-hidden')).to.equal('true');
        setTimeout(() => tsButton.click());
        const changeEv = await oneEvent(el, 'change');
        await waitUntil(() => trigger.getAttribute('aria-expanded') === 'false', 'language picker closed');
        expect(changeEv.detail.patch).to.have.property('language', 'typescript');
        expect(changeEv.detail.patch.code).to.include('async function run');
        expect(changeEv.detail.patch).to.have.property('tool_id', null);
    });

    it('flows-map-node-editor — execution policy fields emit canonical patches', async () => {
        const node = {
            node_id: 'a',
            node_type: 'map',
            name: 'A',
            code: 'async def run(args, state):\n    return args["item"]\n',
            max_concurrency: 4,
            failure_policy: 'fail_fast',
            side_effect_policy: 'non_idempotent',
        };
        const el = await fixture<TestEl>(html`
            <flows-map-node-editor .nodeId=${'a'} .flowId=${'demo'} .branchId=${'base'}
                .nodeConfig=${node} .flowNodeType=${'map'}>
            </flows-map-node-editor>
        `);
        await elementUpdated(el);
        const fields = qsa(shadow(el), 'platform-field');
        expect(fields.length).to.equal(3);
        expect((fields[0] as TestEl).value).to.equal(4);
        expect((fields[1] as TestEl).value).to.equal('fail_fast');
        expect((fields[2] as TestEl).value).to.equal('non_idempotent');
        const child = q(shadow(el), 'flows-code-node-editor');
        expect(child).to.not.be.null;
        expect((child as TestEl).flowNodeType).to.equal('map');

        const patches: unknown[] = [];
        el.addEventListener('change', (event) => { patches.push((event as CustomEvent).detail.patch); });
        fields[0]!.dispatchEvent(new CustomEvent('change', {
            detail: { value: 6 }, bubbles: true, composed: true,
        }));
        fields[1]!.dispatchEvent(new CustomEvent('change', {
            detail: { value: 'collect_errors' }, bubbles: true, composed: true,
        }));
        fields[2]!.dispatchEvent(new CustomEvent('change', {
            detail: { value: 'pure' }, bubbles: true, composed: true,
        }));
        await elementUpdated(el);
        expect(patches).to.deep.equal([
            { max_concurrency: 6 },
            { failure_policy: 'collect_errors' },
            { side_effect_policy: 'pure' },
        ]);

        fields[0]!.dispatchEvent(new CustomEvent('change', {
            detail: { value: 0 }, bubbles: true, composed: true,
        }));
        await elementUpdated(el);
        expect(patches.length).to.equal(3);
        expect((el as TestEl)._maxConcurrencyError).to.include('1');
    });

    it('flows-map-node-editor — новый процессор получает пример Map, открытие не переписывает черновик', async () => {
        const node = { node_id: 'a', node_type: 'map', name: 'A', ...getBlankCodeNodeConfig('python', 'map') };
        const el = fixtureSync<TestEl>(html`
            <flows-map-node-editor .nodeId=${'a'} .flowId=${'demo'} .branchId=${'base'}
                .nodeConfig=${node} .flowNodeType=${'map'}>
            </flows-map-node-editor>
        `);
        let changes = 0;
        el.addEventListener('change', () => { changes++; });
        await elementUpdated(el);
        const workbench = el.shadowRoot?.querySelector('flows-code-node-editor')?.shadowRoot?.querySelector('flows-code-workbench');
        if (!(workbench instanceof HTMLElement) || !('code' in workbench)) throw new Error('Map workbench required');
        expect(workbench.code).to.include('args["item"]');
        expect(workbench.code).to.include('args["index"]');
        expect(workbench.code).to.not.include('http.get');
        el.nodeConfig = { ...node, code: '' };
        await elementUpdated(el);
        await waitUntil(() => workbench.code === '');
        expect(changes).to.equal(0);
    });

    it('flows-llm-node-editor — локальная программа и схема сразу попадают в черновик', async () => {
        const node = { node_id: 'a', node_type: 'llm_node', name: 'A', prompt: 'hi', tools: [] };
        const el = await fixture<TestEl>(html`
            <flows-llm-node-editor .nodeId=${'a'} .flowId=${'demo'} .branchId=${'base'}
                .nodeConfig=${node} .flowNodeType=${'llm_node'} .flowVariables=${{}} .graphNodes=${[]}>
            </flows-llm-node-editor>
        `);
        await elementUpdated(el);
        let last: { patch: Record<string, unknown> } | null = null;
        el.addEventListener('change', (e) => { last = (e as CustomEvent).detail; });
        el.openModal = (kind: string, props: Record<string, unknown>) => {
            expect(kind).to.equal('flows.tool_picker');
            if (typeof props.onPick !== 'function') throw new Error('Picker callback required');
            props.onPick({
                kind: 'tool',
                tool_id: 'ts_tool',
                item: {
                    tool_id: 'ts_tool',
                    language: 'typescript',
                    code: 'async function run(args, state) { return {}; }',
                    parameters_schema: { type: 'object', properties: {} },
                },
            });
        };

        el._onPickTool();

        const source = {
            tool_id: 'ts_tool', language: 'typescript', code: 'async function run(args, state) { return {}; }',
            parameters_schema: { type: 'object', properties: {} },
        };
        expect(last!.patch.tools).to.deep.equal([source]);
        el.nodeConfig = { ...node, tools: [{ ...source, tool_id: 'ts.tool' }] };
        await elementUpdated(el);
        el._onPickTool();
        expect(last!.patch.tools).to.deep.equal([{ ...source, tool_id: 'ts.tool' }, { ...source, tool_id: 'ts_tool_2' }]);
    });

    it('flows-llm-node-editor — flow из picker сохраняется как полный typed reference', async () => {
        const node = { node_id: 'a', node_type: 'llm_node', name: 'A', prompt: 'hi', tools: [] };
        const el = await fixture<TestEl>(html`
            <flows-llm-node-editor .nodeId=${'a'} .flowId=${'demo'} .branchId=${'base'}
                .nodeConfig=${node} .flowNodeType=${'llm_node'} .flowVariables=${{}} .graphNodes=${[]}>
            </flows-llm-node-editor>
        `);
        await elementUpdated(el);
        let last: { patch: Record<string, unknown> } | null = null;
        el.addEventListener('change', (e) => { last = (e as CustomEvent).detail; });
        el.openModal = (kind: string, props: Record<string, unknown>) => {
            expect(kind).to.equal('flows.tool_picker');
            if (typeof props.onPick !== 'function') throw new Error('Picker callback required');
            props.onPick({
                kind: 'flow',
                tool_id: 'fitness_coach',
                item: {
                    tool_id: 'fitness_coach',
                    title: 'Фитнес-тренер',
                    description: 'Строит план тренировок',
                    parameters_schema: {
                        type: 'object',
                        properties: { request: { type: 'string' } },
                        required: ['request'],
                        additionalProperties: false,
                    },
                },
            });
        };

        el._onPickTool();

        expect(last!.patch).to.not.have.property('call_type');
        expect(last!.patch.tools).to.deep.equal([{
            tool_id: 'fitness_coach',
            node_type: 'flow',
            flow_id: 'fitness_coach',
            branch_id: 'default',
            call_type: 'call',
            name: 'Фитнес-тренер',
            description: 'Строит план тренировок',
            parameters_schema: {
                type: 'object',
                properties: { request: { type: 'string' } },
                required: ['request'],
                additionalProperties: false,
            },
        }]);
    });

    it('tool errors are configured on the chosen binding, independent of node errors', async () => {
        await ensureTokensLoaded();
        const flow = { tool_id: 'workflow', node_type: 'flow', flow_id: 'workflow', call_type: 'handoff',
            name: 'Research assistant', exception_as_response: false };
        const tools = [flow, { tool_id: 'read_file', language: 'python' }];
        const node = { node_id: 'a', node_type: 'llm_node', prompt: 'hi', tools };
        const el = await fixture<TestEl>(html`
            <flows-llm-node-editor nodeId="a" .flowId=${'demo'} .branchId=${'base'} .nodeConfig=${node}
                .flowNodeType=${'llm_node'} .flowVariables=${{}} .graphNodes=${[]}></flows-llm-node-editor>
        `);
        const base = qs(shadow(el), 'flows-base-node-editor');
        const list = qs(base, 'flows-tool-list');
        const root = shadow(list);
        qs(root, '.gear').click();
        await elementUpdated(list);
        const toggle = qs(root, 'platform-switch');
        expect(toggle.checked).to.equal(true);
        const change = oneEvent(el, 'change');
        qs(shadow(toggle), 'button').click();
        const patch = (await change).detail.patch;
        expect(patch).to.deep.equal({ tools: [{ ...flow, tool_exception_as_response: false }, tools[1]] });
        el.nodeConfig = { ...node, ...patch };
        await elementUpdated(el);
        await elementUpdated(list);
        expect(qs(root, 'platform-switch').checked).to.equal(false);
        expect(qs(root, '.status').hasAttribute('data-strict')).to.equal(true);
        qsa(root, '.gear')[1]!.click();
        await elementUpdated(list);
        expect(qsa(root, 'platform-switch')).to.have.lengthOf(1);
        expect(qs(root, 'platform-switch').checked).to.equal(true);
        const remove = oneEvent(el, 'change');
        qsa(root, '.remove')[1]!.click();
        expect((await remove).detail.patch.tools).to.deep.equal([patch.tools[0]]);
        const fields = qsa(base, '.react-composite-row platform-field');
        expect(fields).to.have.lengthOf(2);
        const [left, right] = fields.map(field => field.getBoundingClientRect());
        expect(Math.abs(left!.bottom - right!.bottom)).to.be.lessThan(1);
    });

    it('opens the actual ask_user source and saves only the edited copy', async () => {
        await ensureTokensLoaded();
        const original = {
            tool_id: 'ask_user', language: 'python', entrypoint: 'run',
            code: 'async def run(args, state):\n    return await tools.call("ask_user", **args)\n',
            parameters_schema: { type: 'object', properties: { question: { type: 'string' } } },
        };
        const stack = await fixture<TestEl>(html`<platform-modal-stack></platform-modal-stack>`);
        const host = { node_id: 'main', node_type: 'llm_node', prompt: 'Hi', tools: [original] };
        const llm = await fixture<TestEl>(html`<flows-llm-node-editor .nodeId=${'main'} .flowId=${'demo'}
            .branchId=${'base'} .nodeConfig=${host} .flowNodeType=${'llm_node'} .flowVariables=${{}} .graphNodes=${[]}>
        </flows-llm-node-editor>`);
        llm._editor.updateBranchData({ data: {
            nodes: { main: host, ask_user: { node_type: 'code', code: 'different' } }, edges: [], entry: 'main',
        } });
        await elementUpdated(llm);
        const list = qs(shadow(llm), 'flows-tool-list');
        qs(shadow(list), '.edit').click();
        await elementUpdated(stack);
        await waitUntil(() => !!document.querySelector('flows-embedded-tool-config-modal'));
        const modal = qs(document, 'flows-embedded-tool-config-modal');
        await waitUntil(() => !!shadow(modal).querySelector('flows-code-node-editor'));
        const editor = qs(shadow(modal), 'flows-code-node-editor');
        const ide = qs(shadow(editor), 'flows-code-workbench');
        expect(ide.code).to.equal(original.code);
        expect(ide.variant).to.equal('tool');
        const base = qs(shadow(editor), 'flows-base-node-editor');
        expect(shadow(base).querySelector('.exception-response-head')).to.equal(null);
        expect(shadow(base).querySelectorAll('.section:first-child > .field')).to.have.length(4);
        expect(ide.parametersSchema).to.deep.equal(original.parameters_schema);
        const changed = 'async def run(args, state):\n    return args["question"]\n';
        ide.dispatchEvent(new CustomEvent('code-workbench-change', { detail: { type: 'code', value: changed } }));
        await elementUpdated(modal);
        modal._saveToolRef();
        expect(original.code).to.include('tools.call');
        const nodes = llm._editor.state.branchData.nodes;
        expect(nodes.main.tools).to.have.length(1);
        expect(nodes.main.tools[0]).to.deep.include({ ...original, code: changed });
        expect(nodes.ask_user.code).to.equal('different');
    });

    it('edits a nested program in the IDE and commits only through its parent', async () => {
        await ensureTokensLoaded();
        const schema = { type: 'object', properties: {} };
        const child = {
            tool_id: 'worker', language: 'python', parameters_schema: schema,
            code: 'async def run(args, state):\n    return 17\n',
        };
        const original = {
            tool_id: 'parent', language: 'python', parameters_schema: schema, tools: [child],
            code: 'async def run(args, state):\n    return await tools.worker()\n',
        };
        const stack = await fixture<TestEl>(html`<platform-modal-stack></platform-modal-stack>`);
        const host = { node_id: 'main', node_type: 'llm_node', prompt: 'Hi', tools: [original] };
        const llm = await fixture<TestEl>(html`<flows-llm-node-editor .nodeId=${'main'} .flowId=${'demo'}
            .branchId=${'base'} .nodeConfig=${host} .flowNodeType=${'llm_node'} .flowVariables=${{}} .graphNodes=${[]}>
        </flows-llm-node-editor>`);
        llm._editor.updateBranchData({ data: { nodes: { main: host }, edges: [], entry: 'main' } });
        await elementUpdated(llm);
        qs(shadow(qs(shadow(llm), 'flows-tool-list')), '.edit').click();
        await elementUpdated(stack);
        const selector = 'flows-embedded-tool-config-modal';
        await waitUntil(() => !!document.querySelector(selector));
        const parent = qs(document, selector);
        await waitUntil(() => !!shadow(parent).querySelector('flows-code-node-editor'));
        const editor = qs(shadow(parent), 'flows-code-node-editor');
        qs(shadow(editor), '.program-tools').open = true;
        const list = qs(shadow(editor), '.program-tools flows-tool-list');
        qs(shadow(list), '.edit').click();
        await waitUntil(() => document.querySelectorAll(selector).length === 2);
        const inner = qsa(document, selector).find(row => row !== parent)!;
        await waitUntil(() => !!shadow(inner).querySelector('flows-code-node-editor'));
        const ide = qs(shadow(qs(shadow(inner), 'flows-code-node-editor')), 'flows-code-workbench');
        expect(ide.code).to.equal(child.code);
        const changed = child.code.replace('17', '19');
        ide.dispatchEvent(new CustomEvent('code-workbench-change', { detail: { type: 'code', value: changed } }));
        await elementUpdated(inner);
        inner._saveToolRef();
        await elementUpdated(parent);
        expect(llm._editor.state.branchData.nodes.main.tools[0]).to.deep.equal(original);
        parent._saveToolRef();
        const saved = llm._editor.state.branchData.nodes.main.tools[0];
        expect(saved.code).to.equal(original.code);
        expect(saved.tools[0]).to.deep.include({ ...child, code: changed });
        expect(child.code).to.include('17');
    });

    it('creates a program in the shared IDE at 320px and keeps the editor stable on LSP denial', async function () {
        this.timeout(15000);
        const initial = { width: window.innerWidth, height: window.innerHeight };
        await ensureTokensLoaded();
        fetchMock.uninstall();
        resetPlatformState();
        bootstrap(true);
        const restoreApi = mockApiFetch(async () => new Response(null, { status: 403 }));
        const notices: unknown[] = [];
        const unsubscribe = getPlatformBus().subscribeType(CoreEvents.UI_TOAST_SHOW, event => notices.push(event.payload));
        try {
            await setViewport({width: 320, height: 600});
            const stack = await fixture<TestEl>(html`<platform-modal-stack></platform-modal-stack>`);
            const host = { node_id: 'main', node_type: 'llm_node', prompt: 'Hi', tools: [] };
            const llm = await fixture<TestEl>(html`<flows-llm-node-editor .nodeId=${'main'} .flowId=${'demo'}
                .branchId=${'base'} .nodeConfig=${host} .flowNodeType=${'llm_node'} .flowVariables=${{}} .graphNodes=${[]}>
            </flows-llm-node-editor>`);
            llm._editor.updateBranchData({ data: { nodes: { main: host }, edges: [], entry: 'main' } });
            await elementUpdated(llm);
            qs(shadow(qs(shadow(llm), 'flows-tool-list')), '.new-tool').click();
            await elementUpdated(stack);
            await waitUntil(() => !!document.querySelector('flows-embedded-tool-config-modal'));
            const dialog = qs(document, 'flows-embedded-tool-config-modal');
            await waitUntil(() => !!shadow(dialog).querySelector('flows-code-node-editor'));
            const owner = qs(shadow(dialog), 'flows-code-node-editor');
            const workbench = qs(shadow(owner), 'flows-code-workbench');
            await elementUpdated(workbench);
            const root = shadow(workbench);
            const editor = qs(root, 'flows-code-editor');
            const header = qs(shadow(editor), '.editor-header');
            const picker = qs(root, '.language-picker');
            const trigger = qs(shadow(picker), 'button');
            trigger.click();
            const menu = qs(root, 'platform-menu');
            await waitUntil(() => menu.getBoundingClientRect().width > 0, 'language list');
            const buttons = qsa(shadow(menu), '[role="menuitemradio"]');
            expect(buttons).to.have.length(5);
            let changes = 0;
            workbench.addEventListener('code-workbench-change', () => { changes += 1; });
            qs(shadow(menu), '[data-menu-item="csharp"]').click();
            await waitUntil(() => workbench.language === 'csharp');
            await elementUpdated(editor);
            expect(changes).to.equal(1);
            const source = editor.value;
            expect(source).to.contain('run(');
            const expand = qs(shadow(qs(shadow(editor), '.editor-header-trailing')), 'button');
            await waitUntil(() => !!shadow(editor).querySelector('[data-lsp-reconnect]'), 'reconnect action');
            expect(notices.filter(n => n && typeof n === 'object' && 'i18n_key' in n && n.i18n_key === 'flows:code_editor.lsp_access')).to.have.length(1);
            expect(editor._lspRestartTimer).to.equal(0);
            expect(header.scrollWidth).to.equal(header.clientWidth);
            expect(qs(shadow(editor), '.cm-editor').getBoundingClientRect().top)
                .to.be.closeTo(header.getBoundingClientRect().bottom, 1);
            const target = expand.getBoundingClientRect();
            expect(target.height).to.equal(36);
            const expandHost = qs(shadow(editor), '.editor-header-trailing');
            expandHost.scrollIntoView({block: 'center'});
            const bounds = expand.getBoundingClientRect();
            for (const y of [bounds.top - 5, bounds.bottom + 5]) {
                expect(shadow(expandHost).elementFromPoint(bounds.left + bounds.width / 2, y)).to.equal(expand);
            }
            expand.click();
            await elementUpdated(editor);
            expect(editor.matches(':popover-open')).to.equal(true);
            expect(editor.getBoundingClientRect().height).to.equal(window.innerHeight);
            document.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true }));
            await elementUpdated(editor);
            expect(editor.matches(':popover-open')).to.equal(false);
            expect(dialog.open).to.equal(true);
            expect(editor.value).to.equal(source);
            expect(expand.getBoundingClientRect().top).to.be.closeTo(bounds.y, 0.5);
            const base = qs(shadow(owner), 'flows-base-node-editor');
            const id = qs(shadow(base), '.section platform-field');
            id.dispatchEvent(new CustomEvent('change', { detail: {value: 'my_tool'} }));
            await elementUpdated(dialog);
            expect(host.tools).to.have.length(0);
            dialog._saveToolRef();
            const tools = llm._editor.state.branchData.nodes.main.tools;
            expect(tools).to.have.length(1);
            expect(tools[0]).to.deep.include({tool_id: 'my_tool', code: source, language: 'csharp',
                parameters_schema: {type: 'object', properties: {}}});
        } finally {
            unsubscribe();
            restoreApi();
            await setViewport(initial);
        }
    });

    it('skill editor retains tool policy when reopening and editing another property', async () => {
        await ensureTokensLoaded();
        const skill = mapAgentSkillItem({
            agent_skill_id: 'reader', name: 'Reader', description: 'Read files', body_markdown: 'Read.',
            tool_refs: [{ tool_id: 'read_file', description: 'Read file', tool_exception_as_response: false,
                code: 'def run(args, state): return args', parameters_schema: { type: 'object', properties: {} } },
                { tool_id: 'ask_user', description: 'Ask a question' }],
            references: [], assets: [], depends_on: [],
        });
        const el = await fixture<TestEl>(html`<flows-agent-skill-editor .skill=${skill}></flows-agent-skill-editor>`);
        await elementUpdated(el);
        const list = qs(shadow(el), 'flows-tool-list');
        const root = shadow(list);
        qs(root, '.gear').click();
        await elementUpdated(list);
        const toggle = qs(root, 'platform-switch');
        expect(toggle.checked).to.equal(false);
        qs(shadow(toggle), 'button').click();
        await elementUpdated(el);
        expect(el._dirty).to.equal(true);
        expect(el._draft.tool_refs[0].tool_exception_as_response).to.equal(true);
        expect(skill.tool_refs[0]!.tool_exception_as_response).to.equal(false);
        expect(el._draft.tool_refs[1]).not.to.have.property('tool_exception_as_response');
        el.openModal = (kind: string, opts: TestEl) => {
            expect(kind).to.equal('flows.embedded_tool_config');
            opts.onSave(nodeConfigToToolRef({ ...opts.toolRef, node_id: 'read_file', node_type: 'code', description: 'Edited' }, opts.toolRef));
        };
        qs(root, '.edit').click();
        await elementUpdated(el);
        el._skills.update = async (id: string, body: Record<string, unknown>) => ({ agent_skill_id: id, ...body });
        el._skills.load = async () => {};
        const saved = oneEvent(el, 'skills-saved');
        await el._save();
        const item = (await saved).detail.item;
        expect(el._dirty).to.equal(false);
        expect(item.tool_refs[0]).to.include({ tool_exception_as_response: true, description: 'Edited' });
        el.skill = item;
        await elementUpdated(el);
        expect(qs(root, 'platform-switch').checked).to.equal(true);
        qs(root, '.remove').click();
        await elementUpdated(el);
        expect(el._draft.tool_refs).to.have.lengthOf(1);
        expect(el._draft.tool_refs[0].tool_id).to.equal('ask_user');
    });

    for (const width of [360, 960]) {
        it(`tool list keeps actions visible at ${width}px`, async () => {
            await ensureTokensLoaded();
            fetchMock.uninstall();
            const previous = { width: window.innerWidth, height: window.innerHeight };
            const bus = getPlatformBus();
            await setViewport({ width, height: 1280 });
            const { translations } = bus.getState().i18n;
            bus.dispatch(CoreEvents.I18N_LOCALE_LOADED,
                { locale: 'ru', bundle: { ...translations.ru, flows: flowsRu } }, { source: 'system' });
            bus.dispatch(CoreEvents.I18N_LOCALE_CHANGED, { locale: 'ru', default_namespace: 'flows' });
            const theme = document.documentElement.dataset.theme;
            const background = document.documentElement.style.background;
            document.documentElement.style.background = 'var(--bg-primary)';
            document.documentElement.dataset.theme = width === 360 ? 'light' : 'dark';
            try {
                const tools = [
                    { tool_id: 'read_file', name: 'Прочитать файл', language: 'python' },
                    { tool_id: 'mcp:workspace:search', name: 'Поиск по базе знаний', tool_exception_as_response: false },
                    { tool_id: 'team_research_assistant_with_a_long_name', node_type: 'flow', call_type: 'handoff' },
                ];
                const node = { node_id: 'a', node_type: 'llm_node', name: 'Lara', prompt: 'hi', tools };
                const editor = await fixture<TestEl>(html`
                    <flows-llm-node-editor .nodeId=${'a'} .flowId=${'demo'} .branchId=${'base'} .nodeConfig=${node}
                        .flowNodeType=${'llm_node'} .flowVariables=${{}} .graphNodes=${[]}
                        .focusMode=${true} .focusSection=${'skills_tools'}></flows-llm-node-editor>
                `);
                const base = qs(shadow(editor), 'flows-base-node-editor');
                const list = qs(base, 'flows-tool-list');
                const root = shadow(list);
                qs(root, '.gear').click();
                await elementUpdated(list);
                await document.fonts.ready;
                await waitUntil(() => qsa(root, 'platform-icon').every(icon => q(shadow(icon), 'svg') !== null));
                expect(list.scrollWidth).to.be.at.most(list.clientWidth + 1);
                expect(qs(root, 'platform-switch').label).to.equal(flowsRu.tool_list.exception_as_response);
                const [mode, count] = qsa(base, '.react-composite-row platform-field')
                    .map(field => field.getBoundingClientRect());
                if (width > 500) {
                    expect(Math.abs(mode!.bottom - count!.bottom)).to.be.lessThan(1);
                    expect(Math.abs(mode!.top - count!.top)).to.be.lessThan(1);
                } else {
                    expect(count!.top).to.be.greaterThan(mode!.bottom);
                    expect(count!.right).to.be.at.most(width);
                }
                const actionHeight = qs(shadow(qs(root, '.gear')), 'button').offsetHeight;
                for (const action of qsa(root, '.gear, .remove, .mode')) {
                    const button = qs(shadow(action), 'button');
                    expect(button.offsetHeight).to.equal(actionHeight);
                    expect(getComputedStyle(button).borderRadius).to.equal('9999px');
                    const bounds = button.getBoundingClientRect();
                    expect(bounds.width).to.be.at.least(30);
                    expect(bounds.right).to.be.at.most(width);
                }
                await executeServerCommand('review-screenshot', {
                    path: `artifacts/review/tool-list-${width}.png`, x: 0, y: 0, width,
                    height: Math.ceil(list.getBoundingClientRect().bottom + 78),
                });
            } finally {
                document.documentElement.style.background = background;
                if (theme === undefined) delete document.documentElement.dataset.theme;
                else document.documentElement.dataset.theme = theme;
                await setViewport(previous);
            }
        });
    }

    it('flows-llm-node-editor — Call/Handoff меняется только у выбранного flow', async () => {
        await ensureTokensLoaded();
        const flowTool = {
            tool_id: 'fitness_coach',
            node_type: 'flow',
            flow_id: 'fitness_coach',
            branch_id: 'default',
            call_type: 'call',
            name: 'Фитнес-тренер',
            description: '',
            parameters_schema: { type: 'object', properties: {}, required: [] },
        };
        const codeTool = { tool_id: 'calculator' };
        const node = {
            node_id: 'a',
            node_type: 'llm_node',
            name: 'A',
            prompt: 'hi',
            tools: [flowTool, codeTool],
        };
        const el = await fixture<TestEl>(html`
            <flows-llm-node-editor .nodeId=${'a'} .flowId=${'demo'} .branchId=${'base'}
                .nodeConfig=${node} .flowNodeType=${'llm_node'} .flowVariables=${{}} .graphNodes=${[]}>
            </flows-llm-node-editor>
        `);
        await elementUpdated(el);
        const base = qs(shadow(el), 'flows-base-node-editor');
        const list = qs(base, 'flows-tool-list');
        const modeButton = qs(shadow(list), '.mode');
        expect(modeButton).to.not.be.null;
        expect((modeButton as TestEl).dataset.callType).to.equal('call');
        await modeButton.updateComplete;
        const rows = qsa(shadow(list), '.tool');
        expect(rows.length).to.equal(2);
        const flowRowHeight = rows[0]!.getBoundingClientRect().height;
        const codeRowHeight = rows[1]!.getBoundingClientRect().height;
        const innerModeButton = qs(shadow(modeButton), 'button');
        expect(Math.abs(flowRowHeight - codeRowHeight)).to.be.at.most(2);
        const bounds = innerModeButton.getBoundingClientRect();
        const row = rows[0]!.getBoundingClientRect();
        expect(bounds.height).to.equal(matchMedia('(pointer: coarse), (hover: none)').matches ? 48 : 32);
        expect(bounds.top).to.be.at.least(row.top);
        expect(bounds.bottom).to.be.at.most(row.bottom);
        expect(bounds.right).to.be.at.most(row.right);

        setTimeout(() => (modeButton as TestEl).click());
        const changeEv = await oneEvent(el, 'change');

        expect(changeEv.detail.patch).to.not.have.property('call_type');
        expect(changeEv.detail.patch.tools[0]).to.deep.equal({ ...flowTool, call_type: 'handoff' });
        expect(changeEv.detail.patch.tools[1]).to.equal(codeTool);
    });

    it('flows-llm-node-editor — клик по skill chip открывает flows.agent_skill_edit', async () => {
        const node = {
            node_id: 'a',
            node_type: 'llm_node',
            name: 'A',
            prompt: 'hi',
            tools: [],
            agent_skills: ['networkle'],
        };
        const el = await fixture<TestEl>(html`
            <flows-llm-node-editor .nodeId=${'a'} .flowId=${'demo'} .branchId=${'base'}
                .nodeConfig=${node} .flowNodeType=${'llm_node'} .flowVariables=${{}} .graphNodes=${[]}>
            </flows-llm-node-editor>
        `);
        await elementUpdated(el);
        let opened = null;
        el.openModal = (kind: string, props: Record<string, unknown>) => {
            opened = { kind, props };
        };
        const base = qs(shadow(el), 'flows-base-node-editor');
        const skillChip = [...qsa(base!, '.chip')].find((chip) =>
            chip.textContent.includes('networkle'),
        );
        expect(skillChip).to.not.be.undefined;
        (skillChip as TestEl).click();
        expect(opened).to.not.be.null;
        expect(opened!.kind).to.equal('flows.agent_skill_edit');
        expect(opened!.props.agentSkillId).to.equal('networkle');
        expect(typeof opened!.props.onDuplicated).to.equal('function');

        let last: { patch: Record<string, unknown> } | null = null;
        el.addEventListener('change', (e) => { last = (e as CustomEvent).detail; });
        opened!.props.onDuplicated({ fromId: 'networkle', toId: 'networkle-copy' });
        expect(last!.patch.agent_skills).to.deep.equal(['networkle-copy']);
    });

    it('flows-llm-node-editor — выбранный MCP tool сохраняет server/tool metadata', async () => {
        const node = { node_id: 'a', node_type: 'llm_node', name: 'A', prompt: 'hi', tools: [] };
        const el = await fixture<TestEl>(html`
            <flows-llm-node-editor .nodeId=${'a'} .flowId=${'demo'} .branchId=${'base'}
                .nodeConfig=${node} .flowNodeType=${'llm_node'} .flowVariables=${{}} .graphNodes=${[]}>
            </flows-llm-node-editor>
        `);
        await elementUpdated(el);
        let last: { patch: Record<string, unknown> } | null = null;
        el.addEventListener('change', (e) => { last = (e as CustomEvent).detail; });
        el.openModal = (kind: string, props: Record<string, unknown>) => {
            expect(kind).to.equal('flows.tool_picker');
            if (typeof props.onPick !== 'function') throw new Error('Picker callback required');
            props.onPick({
                kind: 'tool',
                tool_id: 'mcp:browser:browser_create_session',
                item: {
                    tool_id: 'mcp:browser:browser_create_session',
                    item_type: 'tool',
                    code_mode: 'mcp_tool',
                    mcp_server_id: 'browser',
                    mcp_tool_name: 'browser_create_session',
                },
            });
        };

        el._onPickTool();

        expect(last!.patch.tools).to.deep.equal([{
            tool_id: 'mcp:browser:browser_create_session',
            node_type: 'mcp',
            code_mode: 'mcp_tool',
            mcp_server_id: 'browser',
            mcp_tool_name: 'browser_create_session',
        }]);
    });

    it('flows-code-workbench — открывает справку выбранного языка в ноде и ресурсе', async () => {
        for (const variant of ['node', 'resource']) {
            const workbench = await fixture<TestEl>(html`
                <flows-code-workbench .variant=${variant} .language=${'go'}></flows-code-workbench>
            `);
            const calls: unknown[] = [];
            workbench.openModal = (kind: string, props: Record<string, unknown>) => {
                calls.push({ kind, props });
            };
            workbench._openDocs();
            expect(calls).to.deep.equal([{ kind: 'flows.code_docs', props: { language: 'go' } }]);
        }
    });

    it('flows-code-workbench — прокидывает выбранный язык в completionContext', async () => {
        const workbench = await fixture<TestEl>(html`
            <flows-code-workbench
                .variant=${'node'}
                .language=${'go'}
                .code=${''}
            ></flows-code-workbench>
        `);
        await elementUpdated(workbench);
        let editor = qs(shadow(workbench), 'flows-code-editor');
        expect(editor).to.not.be.null;
        expect(editor.completionContext).to.deep.include({
            language: 'go',
        });
        expect(editor.completionContext.parameters_schema).to.be.an('object');

        workbench.language = 'csharp';
        await elementUpdated(workbench);
        editor = qs(shadow(workbench), 'flows-code-editor');
        expect(editor.completionContext).to.deep.include({
            language: 'csharp',
        });
    });

    it('flows-code-workbench — completionContext стабилен при смене code', async () => {
        const workbench = await fixture<TestEl>(html`
            <flows-code-workbench
                .variant=${'node'}
                .language=${'python'}
                .code=${'async def run(args, state):\n    return state'}
            ></flows-code-workbench>
        `);
        await elementUpdated(workbench);
        const editor = qs(shadow(workbench), 'flows-code-editor');
        expect(editor).to.not.be.null;
        const firstCtx = editor.completionContext;
        const firstKeys = editor.completionVariableKeys;
        workbench.code = 'async def run(args, state):\n    state["result"] = 1\n    return state';
        await elementUpdated(workbench);
        expect(editor.completionContext).to.equal(firstCtx);
        expect(editor.completionVariableKeys).to.equal(firstKeys);
    });

    it('flows-code-workbench — явная проверка отправляет language и kind', async () => {
        const workbench = await fixture<TestEl>(html`
            <flows-code-workbench
                .variant=${'resource'}
                .language=${'typescript'}
                .code=${'async function run(args, state) { return {}; }'}
                .completionFlowId=${'flow-a'}
                .completionBranchId=${'draft'}
            ></flows-code-workbench>
        `);
        await elementUpdated(workbench);
        expect(wsCalls.some(call => call.type === 'flows/code/validate_requested')).to.equal(false);
        qs(shadow(workbench), '.verify-code').click();
        await waitUntil(
            () => wsCalls.some((call) => call.type === 'flows/code/validate_requested'),
            'code validation request',
        );
        const call = wsCalls.find((item) => item.type === 'flows/code/validate_requested');
        const body = call?.payload;
        if (!isPlainRecord(body)) throw new Error('Request body missing');
        expect(body).to.deep.include({
            language: 'typescript',
            kind: 'tool',
            node_type: 'tool',
            flow_id: 'flow-a',
            branch_id: 'draft',
        });
        await waitUntil(() => !!shadow(workbench).querySelector('.code-validation-status[data-state="valid"]'));
        workbench.code = 'async function run() { return 1; }';
        await elementUpdated(workbench);
        expect(shadow(workbench).querySelector('.code-validation-status')).to.equal(null);
    });

    it('flows-channel-node-editor — поля channel/action', async () => {
        const node = { node_id: 'a', node_type: 'channel', name: 'A', channel: 'telegram', action: 'send_message', channel_config: {} };
        const el = await fixture<TestEl>(html`
            <flows-channel-node-editor .nodeId=${'a'} .flowId=${'demo'} .branchId=${'base'}
                .nodeConfig=${node} .flowNodeType=${'channel'}>
            </flows-channel-node-editor>
        `);
        await elementUpdated(el);
        let last: { patch: Record<string, unknown> } | null = null;
        el.addEventListener('change', (e) => {
            if ((e as CustomEvent).detail && Object.prototype.hasOwnProperty.call((e as CustomEvent).detail, 'patch')) {
                last = (e as CustomEvent).detail;
            }
        });
        const base = qs(shadow(el), 'flows-base-node-editor');
        const channelPf = qs(base!, '.grid platform-field[data-field="channel"]');
        expect(channelPf, 'channel enum field').to.not.be.null;
        const pfEnum = qs(shadow(channelPf), 'platform-field-enum');
        expect(pfEnum, 'channel platform-field-enum').to.not.be.null;
        const inp = qs(shadow(pfEnum), 'input.field-pill-enum-input');
        inp.focus();
        await elementUpdated(pfEnum);
        const webhookRow = qs(shadow(pfEnum), '[data-enum-value="webhook"]');
        expect(webhookRow, 'webhook enum row').to.not.be.null;
        (webhookRow as TestEl).click();
        expect(last, 'editor change event').to.exist;
        expect(last!.patch).to.have.property('channel', 'webhook');
        expect(last!.patch).to.have.property('channel_config').that.deep.equals({});

        const actionPf = qs(base!, '.grid platform-field[data-field="action"]');
        expect(actionPf, 'action enum field').to.not.be.null;
        expect(actionPf.getAttribute('type')).to.equal('enum');
        const actionEnum = qs(shadow(actionPf), 'platform-field-enum');
        expect(actionEnum, 'action platform-field-enum').to.not.be.null;
    });

    it('flows-channel-node-editor — email facade пишет input_mapping.recipient', async () => {
        const node = {
            node_id: 'a',
            node_type: 'channel',
            name: 'A',
            channel: 'email',
            action: 'send_message',
            channel_config: { delivery: 'mailbox', mailbox_binding_id: 'mailbind_1' },
            input_mapping: { recipient: '', subject: '', text: '' },
        };
        const el = await fixture<TestEl>(html`
            <flows-channel-node-editor .nodeId=${'a'} .flowId=${'demo'} .branchId=${'base'}
                .nodeConfig=${node} .flowNodeType=${'channel'}>
            </flows-channel-node-editor>
        `);
        await elementUpdated(el);
        el._mailSelect = {
            value: {
                connection: { company_id: 'c1' },
                bindings: [
                    {
                        mailbox_binding_id: 'mailbind_1',
                        email_address: 'me@example.com',
                        is_default: true,
                    },
                ],
            },
        };
        el.requestUpdate();
        await elementUpdated(el);

        let last: { patch: Record<string, unknown> } | null = null;
        el.addEventListener('change', (e) => {
            if ((e as CustomEvent).detail && Object.prototype.hasOwnProperty.call((e as CustomEvent).detail, 'patch')) {
                last = (e as CustomEvent).detail;
            }
        });

        const base = qs(shadow(el), 'flows-base-node-editor');
        const actionPf = qs(base!, '.grid platform-field[data-field="action"]');
        expect(actionPf, 'action enum').to.not.be.null;
        const actionEnum = qs(shadow(actionPf), 'platform-field-enum');
        const actionOpts = [...qsa(shadow(actionEnum), '[data-enum-value]')].map(
            (n) => n.getAttribute('data-enum-value'),
        );
        const actionInp = qs(shadow(actionEnum), 'input.field-pill-enum-input');
        actionInp.focus();
        await elementUpdated(actionEnum);
        const openedOpts = [...qsa(shadow(actionEnum), '[data-enum-value]')].map(
            (n) => n.getAttribute('data-enum-value'),
        );
        const realActions = (openedOpts.length ? openedOpts : actionOpts).filter((v) => v !== '');
        expect(realActions).to.deep.equal(['send_message']);

        const deliveryPf = qs(base!, 'platform-field[data-field="delivery"]');
        expect(deliveryPf, 'delivery enum').to.not.be.null;

        const toInput = qs(base!, 'platform-variable-input[data-field="recipient"]');
        expect(toInput, 'to variable input').to.not.be.null;
        (toInput as TestEl).value = 'user@example.com';
        toInput.dispatchEvent(new CustomEvent('change', {
            detail: { value: 'user@example.com' },
            bubbles: true,
            composed: true,
        }));
        expect(last, 'mapping patch').to.exist;
        expect(last!.patch.input_mapping).to.have.property('recipient', 'user@example.com');

        last = null;
        const bodyEditor = qs(base!, 'platform-markdown-editor[data-field="text"]');
        expect(bodyEditor, 'message body markdown editor').to.not.be.null;
        bodyEditor.dispatchEvent(new CustomEvent('change', {
            detail: { value: 'Hello @state:response' },
            bubbles: true,
            composed: true,
        }));
        expect(last, 'body patch').to.exist;
        expect(last!.patch.input_mapping).to.have.property('text', 'Hello @state:response');
    });

    it('flows-channel-node-editor — telegram message body через markdown-editor', async () => {
        const node = {
            node_id: 'a',
            node_type: 'channel',
            name: 'A',
            channel: 'telegram',
            action: 'send_message',
            channel_config: { bot_token: '@var:tg_token' },
            input_mapping: { recipient: '', text: '' },
        };
        const el = await fixture<TestEl>(html`
            <flows-channel-node-editor .nodeId=${'a'} .flowId=${'demo'} .branchId=${'base'}
                .nodeConfig=${node} .flowNodeType=${'channel'}
                .flowVariables=${{ chat_id: { value: '1', type: 'string' } }}>
            </flows-channel-node-editor>
        `);
        await elementUpdated(el);

        let last: { patch: Record<string, unknown> } | null = null;
        el.addEventListener('change', (e) => {
            if ((e as CustomEvent).detail && Object.prototype.hasOwnProperty.call((e as CustomEvent).detail, 'patch')) {
                last = (e as CustomEvent).detail;
            }
        });

        const base = qs(shadow(el), 'flows-base-node-editor');
        const toInput = qs(base!, 'platform-variable-input[data-field="recipient"]');
        expect(toInput, 'telegram recipient').to.not.be.null;
        toInput.dispatchEvent(new CustomEvent('change', {
            detail: { value: '@state:variables.chat_id' },
            bubbles: true,
            composed: true,
        }));
        expect(last!.patch.input_mapping).to.have.property('recipient', '@state:variables.chat_id');

        last = null;
        const bodyEditor = qs(base!, 'platform-markdown-editor[data-field="text"]');
        expect(bodyEditor, 'telegram body editor').to.not.be.null;
        expect(bodyEditor.enableVariables).to.equal(true);
        bodyEditor.dispatchEvent(new CustomEvent('change', {
            detail: { value: 'Привет {user_name}' },
            bubbles: true,
            composed: true,
        }));
        expect(last, 'telegram body patch').to.exist;
        expect(last!.patch.input_mapping).to.have.property('text', 'Привет {user_name}');
    });

    it('flows-channel-node-editor — email delivery smtp пишет channel_config', async () => {
        const node = {
            node_id: 'a',
            node_type: 'channel',
            name: 'A',
            channel: 'email',
            action: 'send_message',
            channel_config: { delivery: 'mailbox', mailbox_binding_id: 'mailbind_1' },
            input_mapping: { recipient: '', subject: '', text: '' },
        };
        const el = await fixture<TestEl>(html`
            <flows-channel-node-editor .nodeId=${'a'} .flowId=${'demo'} .branchId=${'base'}
                .nodeConfig=${node} .flowNodeType=${'channel'}>
            </flows-channel-node-editor>
        `);
        await elementUpdated(el);
        el._mailSelect = {
            value: {
                connection: { company_id: 'c1' },
                bindings: [
                    {
                        mailbox_binding_id: 'mailbind_1',
                        email_address: 'me@example.com',
                        is_default: true,
                    },
                ],
            },
        };
        el.requestUpdate();
        await elementUpdated(el);

        let last: { patch: Record<string, unknown> } | null = null;
        el.addEventListener('change', (e) => {
            if ((e as CustomEvent).detail && Object.prototype.hasOwnProperty.call((e as CustomEvent).detail, 'patch')) {
                last = (e as CustomEvent).detail;
            }
        });

        const base = qs(shadow(el), 'flows-base-node-editor');
        const deliveryPf = qs(base!, 'platform-field[data-field="delivery"]');
        expect(deliveryPf, 'delivery enum').to.not.be.null;
        deliveryPf.dispatchEvent(new CustomEvent('change', {
            detail: { value: 'smtp' },
            bubbles: true,
            composed: true,
        }));
        expect(last, 'delivery patch').to.exist;
        expect(last!.patch.channel_config).to.include({
            delivery: 'smtp',
            smtp_port: 587,
            smtp_use_tls: true,
        });
        expect(last!.patch.channel_config).to.not.have.property('mailbox_binding_id');

        el.nodeConfig = {
            ...node,
            channel_config: last!.patch.channel_config,
        };
        el.requestUpdate();
        await elementUpdated(el);

        last = null;
        const passwordInput = qs(base!, 'platform-variable-input[data-field="password"]');
        expect(passwordInput, 'smtp password input').to.not.be.null;
        passwordInput.dispatchEvent(new CustomEvent('change', {
            detail: { value: '@var:smtp_password' },
            bubbles: true,
            composed: true,
        }));
        expect(last, 'password patch').to.exist;
        expect(last!.patch.channel_config).to.include({
            delivery: 'smtp',
            password: '@var:smtp_password',
        });
    });

    it('flows-hitl-node-editor — work_queue_slug устанавливается', async () => {
        const node = { node_id: 'a', node_type: 'hitl_node', name: 'A' };
        const el = await fixture<TestEl>(html`
            <flows-hitl-node-editor .nodeId=${'a'} .flowId=${'demo'} .branchId=${'base'}
                .nodeConfig=${node} .flowNodeType=${'hitl_node'} .flowVariables=${{}}>
            </flows-hitl-node-editor>
        `);
        await elementUpdated(el);
        await waitUntil(() => Array.isArray(el._queues.items) && el._queues.items.length > 0);
        let last: { patch: Record<string, unknown> } | null = null;
        el.addEventListener('change', (e) => {
            if ((e as CustomEvent).detail && Object.prototype.hasOwnProperty.call((e as CustomEvent).detail, 'patch')) {
                last = (e as CustomEvent).detail;
            }
        });
        const base = qs(shadow(el), 'flows-base-node-editor');
        const combobox = qs(base!, 'platform-searchable-combobox');
        expect(combobox, 'queue combobox').to.exist;
        expect(combobox.createLabel, 'createLabel for on-the-fly create').to.be.a('string').and.not.empty;
        combobox.dispatchEvent(new CustomEvent('change', {
            detail: { value: 'support' },
            bubbles: true,
            composed: true,
        }));
        expect(last, 'editor change event').to.exist;
        expect(last!.patch).to.deep.equal({ work_queue_slug: 'support' });

        const titleInput = qs(base!, 'platform-variable-input[data-field="handoff_task_title"]');
        expect(titleInput, 'task title variable input').to.exist;
        const md = qs(base!, 'platform-markdown-editor');
        expect(md, 'user message markdown').to.exist;
        expect(md.enableVariables, 'enableVariables').to.equal(true);
        expect(md.variableSyntax, 'variableSyntax at-ref').to.equal('at-ref');
        expect(md.hint, 'user message hint').to.be.a('string').and.not.empty;
    });

    it('flows-hitl-node-editor — create из combobox открывает форму при пустом query', async () => {
        const node = { node_id: 'a', node_type: 'hitl_node', name: 'A' };
        const el = await fixture<TestEl>(html`
            <flows-hitl-node-editor .nodeId=${'a'} .flowId=${'demo'} .branchId=${'base'}
                .nodeConfig=${node} .flowNodeType=${'hitl_node'} .flowVariables=${{}}>
            </flows-hitl-node-editor>
        `);
        await elementUpdated(el);
        expect(el._showCreate).to.equal(false);
        el._onQueueCreate({ detail: { query: '' } });
        expect(el._showCreate).to.equal(true);
    });

    it('flows-datasource-node-editor — datasource_id и createLabel', async () => {
        const node = {
            node_id: 'a',
            node_type: 'datasource',
            name: 'Orders',
            connector_id: 'postgres',
            datasource_operation: 'query',
        };
        const el = await fixture<TestEl>(html`
            <flows-datasource-node-editor .nodeId=${'a'} .flowId=${'demo'} .branchId=${'base'}
                .nodeConfig=${node} .flowNodeType=${'datasource'} .flowVariables=${{}}>
            </flows-datasource-node-editor>
        `);
        await elementUpdated(el);
        await waitUntil(() => Array.isArray(el._datasources.items) && el._datasources.items.length > 0);
        let last: { patch: Record<string, unknown> } | null = null;
        el.addEventListener('change', (e) => {
            if ((e as CustomEvent).detail && Object.prototype.hasOwnProperty.call((e as CustomEvent).detail, 'patch')) {
                last = (e as CustomEvent).detail;
            }
        });
        const base = qs(shadow(el), 'flows-base-node-editor');
        const combobox = qs(base!, 'platform-searchable-combobox');
        expect(combobox, 'datasource combobox').to.exist;
        expect(combobox.createLabel, 'createLabel for connection create').to.be.a('string').and.not.empty;
        combobox.dispatchEvent(new CustomEvent('change', {
            detail: { value: 'ds_orders' },
            bubbles: true,
            composed: true,
        }));
        expect(last, 'editor change event').to.exist;
        expect(last!.patch).to.deep.equal({ datasource_id: 'ds_orders' });
        const options = el._connectionOptions();
        expect(options[0].label).to.equal('Orders · localhost:5432');
        const actionButtons = [...qsa(base!, '.connection-actions platform-button')];
        expect(actionButtons.length, 'test and schema buttons').to.equal(2);
    });

    it('flows-datasource-node-editor — create из combobox открывает форму', async () => {
        const node = {
            node_id: 'a',
            node_type: 'datasource',
            name: 'Orders',
            connector_id: 'postgres',
            datasource_operation: 'query',
        };
        const el = await fixture<TestEl>(html`
            <flows-datasource-node-editor .nodeId=${'a'} .flowId=${'demo'} .branchId=${'base'}
                .nodeConfig=${node} .flowNodeType=${'datasource'} .flowVariables=${{}}>
            </flows-datasource-node-editor>
        `);
        await elementUpdated(el);
        expect(el._showCreate).to.equal(false);
        el._onConnectionCreate({ detail: { query: '' } });
        expect(el._showCreate).to.equal(true);
        expect(el._createPort).to.equal(5432);
        expect(el._createSslMode).to.equal('require');
    });

    it('flows-datasource-node-editor — Test и Schema заполняют панель', async () => {
        const node = {
            node_id: 'a',
            node_type: 'datasource',
            name: 'Orders',
            connector_id: 'postgres',
            datasource_id: 'ds_orders',
            datasource_operation: 'query',
        };
        const el = await fixture<TestEl>(html`
            <flows-datasource-node-editor .nodeId=${'a'} .flowId=${'demo'} .branchId=${'base'}
                .nodeConfig=${node} .flowNodeType=${'datasource'} .flowVariables=${{}}>
            </flows-datasource-node-editor>
        `);
        await elementUpdated(el);
        await waitUntil(() => Array.isArray(el._datasources.items) && el._datasources.items.length > 0);
        const base = q(shadow(el), 'flows-base-node-editor');
        const actionButtons = [...qsa(base!, '.connection-actions platform-button')];
        expect(actionButtons.length, 'test and schema buttons').to.equal(2);
        clickPlatformButton(actionButtons[0]);
        await waitUntil(() => el._testSummary !== null, 'test summary');
        expect(el._testSummary).to.deep.equal({
            ok: true,
            latencyMs: 12,
            serverVersion: 'PostgreSQL 16',
        });
        await elementUpdated(el);
        expect(qs(base!, '.test-line'), 'test summary line').to.exist;
        clickPlatformButton(actionButtons[1]);
        await waitUntil(() => Array.isArray(el._schemaTables) && el._schemaTables.length === 1, 'schema tables');
        expect(el._schemaTables).to.deep.equal([
            {
                tableName: 'public.items',
                columns: [
                    { name: 'id', dataType: 'integer' },
                    { name: 'name', dataType: 'text' },
                ],
            },
        ]);
        await elementUpdated(el);
        const schemaHeading = [...qsa(base!, '.test-line')].at(-1);
        expect(schemaHeading, 'schema tables heading').to.exist;
        expect(schemaHeading!.textContent.trim()).to.equal('Tables: 1');
        const schemaItem = qs(base!, '.schema-list li');
        expect(schemaItem, 'schema table row').to.exist;
        expect(schemaItem.textContent).to.include('public.items');
        expect(schemaItem.textContent).to.include('id:integer');
        expect(schemaItem.textContent).to.include('name:text');
        const testCall = wsCalls.find((call) => call.type === 'flows/datasources/test_requested');
        const schemaCall = wsCalls.find((call) => call.type === 'flows/datasources/introspect_requested');
        expect(testCall, 'WS test').to.exist;
        expect(schemaCall, 'WS introspect').to.exist;
        expect(testCall).to.have.nested.property('payload.datasource_id', 'ds_orders');
        expect(schemaCall).to.have.nested.property('payload.datasource_id', 'ds_orders');
    });

    it('flows-datasource-node-editor — submit create патчит datasource_id', async () => {
        const node = {
            node_id: 'a',
            node_type: 'datasource',
            name: 'Orders',
            connector_id: 'postgres',
            datasource_operation: 'query',
        };
        const el = await fixture<TestEl>(html`
            <flows-datasource-node-editor .nodeId=${'a'} .flowId=${'demo'} .branchId=${'base'}
                .nodeConfig=${node} .flowNodeType=${'datasource'} .flowVariables=${{}}>
            </flows-datasource-node-editor>
        `);
        await elementUpdated(el);
        el._onConnectionCreate({ detail: { query: 'Warehouse' } });
        await elementUpdated(el);
        expect(el._showCreate).to.equal(true);
        expect(el._createName).to.equal('Warehouse');
        el._createHost = 'db.example';
        el._createDatabaseName = 'orders';
        el._createUsername = 'app';
        el._createPassword = 'secret';
        el._createSslMode = 'disable';
        await elementUpdated(el);
        let last: { patch: Record<string, unknown> } | null = null;
        el.addEventListener('change', (e) => {
            if ((e as CustomEvent).detail && Object.prototype.hasOwnProperty.call((e as CustomEvent).detail, 'patch')) {
                last = (e as CustomEvent).detail;
            }
        });
        const base = qs(shadow(el), 'flows-base-node-editor');
        const createButtons = [...qsa(base!, '.create-actions platform-button')];
        expect(createButtons.length, 'cancel and submit').to.equal(2);
        clickPlatformButton(createButtons[1]);
        await waitUntil(() => last !== null && last.patch && last.patch.datasource_id === 'ds_created', 'create patch');
        expect(last!.patch).to.deep.equal({ datasource_id: 'ds_created' });
        expect(el._showCreate).to.equal(false);
        const createCall = wsCalls.find((call) => call.type === 'flows/datasources/create_requested');
        expect(createCall, 'WS create').to.exist;
        const body = createCall?.payload;
        if (!isPlainRecord(body)) throw new Error('Request body missing');
        expect(body.connector_id).to.equal('postgres');
        expect(body.name).to.equal('Warehouse');
        expect(body.host).to.equal('db.example');
        expect(body.port).to.equal(5432);
        expect(body.database_name).to.equal('orders');
        expect(body.username).to.equal('app');
        expect(body.password).to.equal('secret');
        expect(body.ssl_mode).to.equal('disable');
        expect(body.allowed_operations).to.deep.equal(['select']);
    });

    it('flows-datasource-node-editor — empty datasource_id показывает warning', async () => {
        const node = {
            node_id: 'a',
            node_type: 'datasource',
            name: 'Orders',
            connector_id: 'postgres',
            datasource_operation: 'query',
        };
        const el = await fixture<TestEl>(html`
            <flows-datasource-node-editor .nodeId=${'a'} .flowId=${'demo'} .branchId=${'base'}
                .nodeConfig=${node} .flowNodeType=${'datasource'} .flowVariables=${{}}>
            </flows-datasource-node-editor>
        `);
        await elementUpdated(el);
        const base = qs(shadow(el), 'flows-base-node-editor');
        const warning = qs(base!, '.empty-warning');
        expect(warning, 'empty connection warning').to.exist;
        expect(warning.textContent.trim().length).to.be.greaterThan(0);
    });

    it('flows-datasource-node-editor — edit PATCH полей', async () => {
        const node = {
            node_id: 'a',
            node_type: 'datasource',
            name: 'Orders',
            connector_id: 'postgres',
            datasource_id: 'ds_orders',
            datasource_operation: 'query',
        };
        const el = await fixture<TestEl>(html`
            <flows-datasource-node-editor .nodeId=${'a'} .flowId=${'demo'} .branchId=${'base'}
                .nodeConfig=${node} .flowNodeType=${'datasource'} .flowVariables=${{}}>
            </flows-datasource-node-editor>
        `);
        await elementUpdated(el);
        await waitUntil(() => Array.isArray(el._datasources.items) && el._datasources.items.length > 0);
        await waitUntil(() => el._editHydrated === true, 'edit hydrated');
        const base = q(shadow(el), 'flows-base-node-editor');
        const sslHint = qs(base!, '.ssl-hint');
        expect(sslHint, 'ssl localhost hint on edit').to.exist;
        el._editHost = 'db.internal';
        el._editStatementTimeoutMs = 20000;
        el._editMaxRows = 50;
        await elementUpdated(el);
        const editButtons = [...qsa(base!, '[data-connection-edit] .create-actions platform-button')];
        expect(editButtons.length, 'delete and save').to.equal(2);
        clickPlatformButton(editButtons[1]);
        await waitUntil(() => wsCalls.some((call) => call.type === 'flows/datasources/update_requested'), 'WS update');
        const patchCall = wsCalls.find((call) => call.type === 'flows/datasources/update_requested');
        expect(patchCall, 'WS update').to.exist;
        const body = patchCall?.payload;
        if (!isPlainRecord(body)) throw new Error('Request body missing');
        expect(body.datasource_id).to.equal('ds_orders');
        expect(body.host).to.equal('db.internal');
        expect(body.statement_timeout_ms).to.equal(20000);
        expect(body.max_rows).to.equal(50);
        expect(body.password).to.equal(undefined);
    });

    it('flows-datasource-node-editor — Test fail рисует error line', async () => {
        datasourceWs.testError = 'connection refused';
        const node = {
            node_id: 'a',
            node_type: 'datasource',
            name: 'Orders',
            connector_id: 'postgres',
            datasource_id: 'ds_orders',
            datasource_operation: 'query',
        };
        const el = await fixture<TestEl>(html`
            <flows-datasource-node-editor .nodeId=${'a'} .flowId=${'demo'} .branchId=${'base'}
                .nodeConfig=${node} .flowNodeType=${'datasource'} .flowVariables=${{}}>
            </flows-datasource-node-editor>
        `);
        await elementUpdated(el);
        await waitUntil(() => Array.isArray(el._datasources.items) && el._datasources.items.length > 0);
        const base = q(shadow(el), 'flows-base-node-editor');
        const actionButtons = [...qsa(base!, '.connection-actions platform-button')];
        clickPlatformButton(actionButtons[0]);
        await waitUntil(() => el._testError !== null, 'test error');
        await elementUpdated(el);
        const errorLine = qs(base!, '.test-line.test-error');
        expect(errorLine, 'test error line').to.exist;
        expect(errorLine.textContent).to.include('connection refused');
    });

    it('flows-datasource-node-editor — клик таблицы подставляет sql', async () => {
        const node = {
            node_id: 'a',
            node_type: 'datasource',
            name: 'Orders',
            connector_id: 'postgres',
            datasource_id: 'ds_orders',
            datasource_operation: 'query',
            sql: '',
        };
        const el = await fixture<TestEl>(html`
            <flows-datasource-node-editor .nodeId=${'a'} .flowId=${'demo'} .branchId=${'base'}
                .nodeConfig=${node} .flowNodeType=${'datasource'} .flowVariables=${{}}>
            </flows-datasource-node-editor>
        `);
        await elementUpdated(el);
        await waitUntil(() => Array.isArray(el._datasources.items) && el._datasources.items.length > 0);
        let last: { patch: Record<string, unknown> } | null = null;
        el.addEventListener('change', (e) => {
            if ((e as CustomEvent).detail && Object.prototype.hasOwnProperty.call((e as CustomEvent).detail, 'patch')) {
                last = (e as CustomEvent).detail;
            }
        });
        const base = qs(shadow(el), 'flows-base-node-editor');
        const actionButtons = [...qsa(base!, '.connection-actions platform-button')];
        clickPlatformButton(actionButtons[1]);
        await waitUntil(() => Array.isArray(el._schemaTables) && el._schemaTables.length === 1, 'schema tables');
        await elementUpdated(el);
        const tableBtn = qs(base!, '.schema-list > li > platform-button');
        expect(tableBtn, 'schema table button').to.exist;
        clickPlatformButton(tableBtn);
        expect(last, 'sql patch from table').to.exist;
        expect(last!.patch).to.deep.equal({ sql: 'SELECT * FROM public.items LIMIT 50' });
    });

    it('flows-datasource-node-editor — execute спрашивает confirm', async () => {
        const node = {
            node_id: 'a',
            node_type: 'datasource',
            name: 'Orders',
            connector_id: 'postgres',
            datasource_id: 'ds_orders',
            datasource_operation: 'query',
        };
        const el = await fixture<TestEl>(html`
            <flows-datasource-node-editor .nodeId=${'a'} .flowId=${'demo'} .branchId=${'base'}
                .nodeConfig=${node} .flowNodeType=${'datasource'} .flowVariables=${{}}>
            </flows-datasource-node-editor>
        `);
        await elementUpdated(el);
        let last: { patch: Record<string, unknown> } | null = null;
        el.addEventListener('change', (e) => {
            if ((e as CustomEvent).detail && Object.prototype.hasOwnProperty.call((e as CustomEvent).detail, 'patch')) {
                last = (e as CustomEvent).detail;
            }
        });
        const pending = el._onOperation({ detail: { value: 'execute' } });
        await waitUntil(() => {
            const modal = q(document!, 'platform-confirm-modal');
            return modal !== null && modal.open === true
                && q(shadow(modal), '.btn-secondary') !== null;
        }, 'confirm modal');
        const modal = qs(document!, 'platform-confirm-modal');
        const cancel = qs(shadow(modal), '.btn-secondary');
        expect(cancel, 'confirm cancel').to.exist;
        (cancel as TestEl).click();
        await pending;
        await waitUntil(() => {
            const closed = q(document!, 'platform-confirm-modal');
            return closed === null || closed.open !== true;
        }, 'confirm closed');
        expect(last).to.equal(null);
        const confirmPending = el._onOperation({ detail: { value: 'execute' } });
        await waitUntil(() => {
            const open = q(document!, 'platform-confirm-modal');
            return open !== null && open.open === true
                && q(shadow(open), '.confirm-actions .btn:last-child') !== null;
        }, 'confirm modal again');
        const confirmModal = qs(document!, 'platform-confirm-modal');
        const confirmBtn = qs(shadow(confirmModal), '.confirm-actions .btn:last-child');
        expect(confirmBtn, 'confirm button').to.exist;
        (confirmBtn as TestEl).click();
        await confirmPending;
        expect(last).to.exist;
        expect(last!.patch).to.deep.equal({ datasource_operation: 'execute' });
    });

    it('flows-external-api-editor — смена HTTP-метода эмитит patch', async () => {
        const node = { node_id: 'a', node_type: 'external_api', name: 'API', url: 'https://x', method: 'POST' };
        const el = await fixture<TestEl>(html`
            <flows-external-api-editor .nodeId=${'a'} .flowId=${'demo'} .branchId=${'base'}
                .nodeConfig=${node} .flowNodeType=${'external_api'}>
            </flows-external-api-editor>
        `);
        await elementUpdated(el);
        let last: { patch: Record<string, unknown> } | null = null;
        el.addEventListener('change', (e) => {
            if ((e as CustomEvent).detail && Object.prototype.hasOwnProperty.call((e as CustomEvent).detail, 'patch')) {
                last = (e as CustomEvent).detail;
            }
        });
        const base = qs(shadow(el), 'flows-base-node-editor');
        const methodToggle = qs(base!, 'platform-segmented-control');
        expect(methodToggle, 'method segmented control').to.not.be.null;
        expect(
            qsa(base!, '.settings-wrap details').length,
            'POST shows body + headers',
        ).to.equal(2);
        const getBtn = qs(shadow(methodToggle), 'button.segment[aria-label="GET"]');
        expect(getBtn, 'GET method segment').to.not.be.null;
        (getBtn as TestEl).click();
        expect(last, 'editor change event').to.exist;
        expect(last!.patch).to.deep.equal({ method: 'GET' });
    });

    it('flows-external-api-editor — GET скрывает секцию тела запроса', async () => {
        const node = {
            node_id: 'a',
            node_type: 'external_api',
            name: 'API',
            url: 'https://x',
            method: 'GET',
            body_template: '{"keep":true}',
        };
        const el = await fixture<TestEl>(html`
            <flows-external-api-editor .nodeId=${'a'} .flowId=${'demo'} .branchId=${'base'}
                .nodeConfig=${node} .flowNodeType=${'external_api'}>
            </flows-external-api-editor>
        `);
        await elementUpdated(el);
        const base = qs(shadow(el), 'flows-base-node-editor');
        expect(
            qsa(base!, '.settings-wrap details').length,
            'GET shows only headers',
        ).to.equal(1);
        expect(
            qs(base!, '.settings-wrap flows-http-headers-editor'),
            'headers editor',
        ).to.not.be.null;
        expect(
            q(base!, '.settings-wrap platform-json-editor'),
            'no body json editor on GET',
        ).to.be.null;
    });

    it('flows-external-api-editor — headers editor эмитит patch', async () => {
        const node = {
            node_id: 'a',
            node_type: 'external_api',
            name: 'API',
            url: 'https://x',
            method: 'GET',
            headers: {},
        };
        const el = await fixture<TestEl>(html`
            <flows-external-api-editor .nodeId=${'a'} .flowId=${'demo'} .branchId=${'base'}
                .nodeConfig=${node} .flowNodeType=${'external_api'}>
            </flows-external-api-editor>
        `);
        await elementUpdated(el);
        let last: { patch: Record<string, unknown> } | null = null;
        el.addEventListener('change', (e) => {
            if ((e as CustomEvent).detail && Object.prototype.hasOwnProperty.call((e as CustomEvent).detail, 'patch')) {
                last = (e as CustomEvent).detail;
            }
        });
        const base = qs(shadow(el), 'flows-base-node-editor');
        const headersEditor = qs(base!, 'flows-http-headers-editor');
        expect(headersEditor, 'headers editor').to.not.be.null;
        const addBtn = qs(shadow(headersEditor), 'platform-button.header-pairs-add');
        expect(addBtn, 'add header button').to.not.be.null;
        (addBtn as TestEl).click();
        await elementUpdated(headersEditor);
        const nameInputs = qsa(shadow(headersEditor), 'platform-variable-input');
        expect(nameInputs.length, 'header name+value inputs').to.equal(2);
        const nameField = nameInputs[0];
        const valueInput = nameInputs[1];
        nameField!.dispatchEvent(new CustomEvent('change', {
            detail: { value: 'Authorization' },
            bubbles: true,
            composed: true,
        }));
        await elementUpdated(headersEditor);
        valueInput!.dispatchEvent(new CustomEvent('change', {
            detail: { value: 'Bearer @var:token' },
            bubbles: true,
            composed: true,
        }));
        expect(last, 'editor change event').to.exist;
        expect(last!.patch).to.deep.equal({
            headers: { Authorization: 'Bearer @var:token' },
        });
    });

    it('flows-mcp-node-editor — pick tool button opens tool_picker', async () => {
        const node = { node_id: 'a', node_type: 'mcp', name: 'M' };
        const el = await fixture<TestEl>(html`
            <flows-mcp-node-editor .nodeId=${'a'} .flowId=${'demo'} .branchId=${'base'}
                .nodeConfig=${node} .flowNodeType=${'mcp'}>
            </flows-mcp-node-editor>
        `);
        await elementUpdated(el);
        const base = qs(shadow(el), 'flows-base-node-editor');
        const pickBtn = qs(base!, '.mcp-actions platform-button');
        expect(pickBtn, 'pick tool button').to.exist;
        let opened = null;
        el.openModal = (kind: string, props: Record<string, unknown>) => {
            opened = { kind, props };
        };
        (pickBtn as TestEl).click();
        expect(opened).to.exist;
        expect(opened!.kind).to.equal('flows.tool_picker');
        expect(opened!.props.pickMode).to.equal('mcp_only');
        expect(opened!.props.onPick).to.be.a('function');
    });

    it('flows-mcp-node-editor — читает mcp_server_id/mcp_tool_name из ToolReference', async () => {
        const node = {
            node_id: 'mcp:browser:browser_create_session',
            node_type: 'mcp',
            name: 'MCP tool',
            mcp_server_id: 'browser',
            mcp_tool_name: 'browser_create_session',
        };
        const el = await fixture<TestEl>(html`
            <flows-mcp-node-editor .nodeId=${'mcp:browser:browser_create_session'} .flowId=${'demo'} .branchId=${'base'}
                .nodeConfig=${node} .flowNodeType=${'mcp'}>
            </flows-mcp-node-editor>
        `);
        await elementUpdated(el);
        const selection = qs(shadow(el), 'flows-base-node-editor')
            .querySelector('.mcp-selection-meta');
        expect(selection).to.exist;
        expect(selection!.textContent.trim()).to.equal('mcp:browser:browser_create_session');
    });

    it('flows-flow-node-editor — toggle ручного ID', async () => {
        const node = { node_id: 'a', node_type: 'flow', name: 'F', flow_id: 'subflow_x', branch_id: 'default' };
        const el = await fixture<TestEl>(html`
            <flows-flow-node-editor .nodeId=${'a'} .flowId=${'demo'} .branchId=${'base'}
                .nodeConfig=${node} .flowNodeType=${'flow'}>
            </flows-flow-node-editor>
        `);
        await elementUpdated(el);
        const root = qs(shadow(el), 'flows-base-node-editor');
        const modeControl = settingsSegmentedControl(root, 'platform-segmented-control.source-mode');
        expect(modeControl).to.not.be.null;
        expect(segmentedSegments(modeControl).length).to.equal(2);
    });

    it('flows-flow-node-editor — режим Call/Handoff расположен рядом с веткой и эмитит enum', async () => {
        const node = {
            node_id: 'a',
            node_type: 'flow',
            name: 'F',
            flow_id: 'subflow_x',
            branch_id: 'default',
            call_type: 'call',
        };
        const el = await fixture<TestEl>(html`
            <flows-flow-node-editor .nodeId=${'a'} .flowId=${'demo'} .branchId=${'base'}
                .nodeConfig=${node} .flowNodeType=${'flow'}>
            </flows-flow-node-editor>
        `);
        await elementUpdated(el);
        const root = qs(shadow(el), 'flows-base-node-editor');
        const row = qs(root!, '.branch-mode-row');
        const modeField = qs(row!, '.call-type-field platform-segmented-control');
        expect(modeField).to.not.be.null;
        expect((modeField as TestEl).value).to.equal('call');
        expect(modeField.items.map((item: { value: string }) => item.value)).to.deep.equal(['call', 'handoff']);
        expect(segmentedSegments(modeField).length).to.equal(2);

        setTimeout(() => modeField.dispatchEvent(new CustomEvent('change', {
            detail: { value: 'handoff' },
            bubbles: true,
            composed: true,
        })));
        const changeEv = await oneEvent(el, 'change');
        expect(changeEv.detail.patch).to.deep.equal({ call_type: 'handoff' });
    });

    it('flows-remote-flow-editor — protocol panel + url clears flow_id', async () => {
        const node = { node_id: 'a', node_type: 'remote_flow', name: 'R', url: 'https://api/x' };
        const el = await fixture<TestEl>(html`
            <flows-remote-flow-editor .nodeId=${'a'} .flowId=${'demo'} .branchId=${'base'}
                .nodeConfig=${node} .flowNodeType=${'remote_flow'}>
            </flows-remote-flow-editor>
        `);
        await elementUpdated(el);
        const base = qs(shadow(el), 'flows-base-node-editor');
        await elementUpdated(base);

        const protocolPanel = settingsQuery(base, '[data-testid="remote-flow-protocol-panel"]');
        expect(protocolPanel).to.not.be.null;
        expect(settingsQuery(base, 'platform-segmented-control.endpoint-mode')).to.be.null;

        const urlField = settingsQuery(base, '.remote-flow-endpoint-stack platform-field');
        expect(urlField).to.not.be.null;
        setTimeout(() => urlField.dispatchEvent(new CustomEvent('change', {
            detail: { value: 'https://partner.example/a2a' },
            bubbles: true,
            composed: true,
        })));
        const changeEv = await oneEvent(el, 'change');
        expect(changeEv.detail.patch).to.deep.equal({
            url: 'https://partner.example/a2a',
            flow_id: null,
        });
    });

    it('flows-remote-flow-editor — metadata_template json editor', async () => {
        const node = { node_id: 'a', node_type: 'remote_flow', name: 'R', url: 'https://api/x' };
        const el = await fixture<TestEl>(html`
            <flows-remote-flow-editor .nodeId=${'a'} .flowId=${'demo'} .branchId=${'base'}
                .nodeConfig=${node} .flowNodeType=${'remote_flow'}>
            </flows-remote-flow-editor>
        `);
        await elementUpdated(el);
        const base = qs(shadow(el), 'flows-base-node-editor');
        await elementUpdated(base);

        const metaBlock = settingsQuery(base, '[data-testid="remote-flow-metadata"]');
        expect(metaBlock).to.not.be.null;
        const jsonEditor = settingsQuery(base, '[data-testid="remote-flow-metadata"] platform-json-editor');
        expect(jsonEditor).to.not.be.null;
        setTimeout(() => jsonEditor.dispatchEvent(new CustomEvent('change', {
            detail: { parsed: { variables: { order_id: '@state:order.id' } } },
            bubbles: true,
            composed: true,
        })));
        const changeEv = await oneEvent(el, 'change');
        expect(changeEv.detail.patch).to.have.property('metadata_template');
        expect(JSON.parse(changeEv.detail.patch.metadata_template)).to.deep.equal({
            variables: { order_id: '@state:order.id' },
        });
    });

    it('flows-base-node-editor — id ноды только для чтения (rename отключён)', async () => {
        const node = { node_id: 'a', node_type: 'code', name: 'A' };
        const el = await fixture<TestEl>(html`
            <flows-base-node-editor .nodeId=${'a'} .flowId=${'demo'} .branchId=${'base'}
                .nodeConfig=${node} .flowNodeType=${'code'}>
            </flows-base-node-editor>
        `);
        await elementUpdated(el);
        expect(q(shadow(el), '.node-id-rename-input')).to.be.null;
        expect(q(shadow(el), '.icon-btn')).to.be.null;
    });

    it('flows-base-node-editor — master-detail layout', async () => {
        const node = { node_id: 'a', node_type: 'code', name: 'A' };
        const el = await fixture<TestEl>(html`
            <flows-base-node-editor .nodeId=${'a'} .flowId=${'demo'} .branchId=${'base'}
                .nodeConfig=${node} .flowNodeType=${'code'}>
            </flows-base-node-editor>
        `);
        await elementUpdated(el);
        expect(qs(shadow(el), '.panel-layout')).to.not.be.null;
        expect(qs(shadow(el), '.panel-sidebar')).to.not.be.null;
        expect(qs(shadow(el), '.panel-main')).to.not.be.null;
    });
});
