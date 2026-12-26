/**
 * RAG resource-нода на канве: инспектор, документы, test-run, скрытые node.files.
 * Состояние — реальные фабрики и события шины. HTTP-effects не регистрируются:
 * list/search приходят как SUCCEEDED/push, как после живого RAG.
 */

import { fixture, fixtureCleanup, html, expect, elementUpdated, waitUntil } from '../helpers/render.js';
import { resetPlatformState, bootstrapTestBus } from '../helpers/reset.js';
import { collectFactories, getPlatformBus, CoreEvents } from '@platform/lib/events/index.js';
import { registerFactory } from '@platform/lib/events/factory-registry.js';
import { platformFileCreateOp } from '@platform/lib/events/factories/platform-file-create.js';
import { codeExecuteOp } from '../../../../apps/flows/ui/events/resources/code.resource.js';
import { editorResource } from '../../../../apps/flows/ui/events/resources/editor.resource.js';
import { resourcesBundleResource } from '../../../../apps/flows/ui/events/resources/resources-bundle.resource.js';
import {
    exceptionAbsorbAllowNamesOp,
    executionLimitsOp,
} from '../../../../apps/flows/ui/events/resources/metadata.resource.js';
import { namespacesResource } from '../../../../core/frontend/static/lib/events/resources/rag-namespaces.resource.js';
import {
    documentsResource,
    documentUploadOp,
    documentRemoveOp,
} from '../../../../core/frontend/static/lib/events/resources/rag-documents.resource.js';
import { documentStatusResource } from '../../../../core/frontend/static/lib/events/resources/rag-document-status.resource.js';
import type { PlatformElement } from '@platform/lib/platform-element/index.js';
import { renderRagSearchHit } from '@platform/lib/components/search-passage.js';
import { searchOp, searchDefaultsOp } from '../../../../core/frontend/static/lib/events/resources/rag-search.resource.js';
import { flowsRagNodeTestSlice } from '../../../../apps/flows/ui/events/resources/rag-node-test.resource.js';
import {
    clearNodeTestRunHandlersForTests,
    registerNodeTestRunHandler,
} from '../../../../apps/flows/ui/_helpers/node-test-run-registry.js';
import { codeExecuteTestRunHandler } from '../../../../apps/flows/ui/_helpers/node-test-run-code-execute.js';
import { ragSearchTestRunHandler } from '../../../../apps/flows/ui/_helpers/node-test-run-rag-search.js';
import flowsEn from '../../../../core/i18n/translations/en/flows.json' with { type: 'json' };
import platformEn from '../../../../core/i18n/translations/en/platform.json' with { type: 'json' };
import '../../../../apps/flows/ui/components/resources/flows-rag-resource-editor.js';
import '../../../../apps/flows/ui/components/nodes/flows-resource-node-editor.js';
import { setViewport } from '@web/test-runner-commands';
import { setTestRunRequestClientId } from '../../../../apps/flows/ui/_helpers/flows-test-run-gate.js';
import {ensureTokensLoaded, q, qs, qsa, shadow, type TestEl} from '../helpers/dom.js';
import { flowsEditorBus } from '../../helpers/flows-dataflow-fixtures.js';

const RAG_FACTORIES = [
    namespacesResource,
    searchDefaultsOp,
    documentsResource,
    documentUploadOp,
    documentStatusResource,
    documentRemoveOp,
    searchOp,
    flowsRagNodeTestSlice,
];

const NODE_FACTORIES = [
    ...RAG_FACTORIES,
    editorResource,
    resourcesBundleResource,
    platformFileCreateOp,
    codeExecuteOp,
    exceptionAbsorbAllowNamesOp,
    executionLimitsOp,
];

function bootstrapFactories(factories: Parameters<typeof collectFactories>[0]) {
    for (const factory of factories) {
        registerFactory(factory);
    }
    const collected = collectFactories(factories);
    bootstrapTestBus({ slices: collected.slices, effects: [] });
}

function seedTranslations() {
    const bus = flowsEditorBus();
    const previous = bus.getState().i18n.translations.en || {};
    bus.dispatch(
        CoreEvents.I18N_LOCALE_LOADED,
        {
            locale: 'en',
            bundle: {
                ...previous,
                ...platformEn,
                platform: platformEn,
                flows: flowsEn,
            },
        },
        { source: 'system' },
    );
    bus.dispatch(
        CoreEvents.I18N_LOCALE_CHANGED,
        { locale: 'en', default_namespace: 'flows' },
        { source: 'system' },
    );
}

function ragResource(config: Record<string, unknown>) {
    return {
        resource_id: 'r1',
        resource_type: 'rag',
        name: 'Knowledge',
        config,
    };
}

async function settleDocuments(el: TestEl, items: unknown[]) {
    const bus = flowsEditorBus();
    const request = documentsResource.selectors.slice(bus.getState()).lists[el.resource.config.namespace]?.requestId;
    if (!request) throw new Error('Expected a pending request for this namespace');
    bus.dispatch(documentsResource.events.SUCCEEDED, {
        result: { items, total: items.length, limit: 100, offset: 0 },
    }, { causation_id: request, source: 'ws' });
    await elementUpdated(el);
    await waitUntil(
        () => q(shadow(el), '.docs-list, .drop-zone, .hint'),
        'documents section settled',
    );
}

describe('flows-rag-resource-editor on canvas', () => {
    beforeEach(() => {
        resetPlatformState();
        clearNodeTestRunHandlersForTests();
        registerNodeTestRunHandler(codeExecuteTestRunHandler);
        registerNodeTestRunHandler(ragSearchTestRunHandler);
        bootstrapFactories(RAG_FACTORIES);
        seedTranslations();
    });

    afterEach(() => {
        clearNodeTestRunHandlersForTests();
        fixtureCleanup();
    });

    it('anchors the result to the requesting control and opens the full payload once', async () => {
        await ensureTokensLoaded();
        await setViewport({ width: 320, height: 480 });
        const el = await fixture<TestEl>(html`
            <flows-node-run-control style="position:fixed; right:6px; bottom:6px"></flows-node-run-control>
        `);
        const root = shadow(el);
        const payload = { count: 2 };
        const opened: unknown[] = [];
        el.addEventListener('open-full', event => {
            if (event instanceof CustomEvent) opened.push(event.detail.value);
        });
        el.requestClientId = 'current-test';
        for (const id of ['other-test', 'current-test']) {
            setTestRunRequestClientId(id);
            el.busy = true;
            await elementUpdated(el);
            el.viewModel = {
                kind: 'ok', lines: ['test'.repeat(80)], durationMs: 42, canOpenFull: true, fullPayload: payload,
            };
            el.busy = false;
            await elementUpdated(el);
            if (id === 'other-test') expect(root.querySelector('platform-popover')).to.equal(null);
        }
        await waitUntil(() => root.querySelector('platform-popover[data-placement="top"]'), 'flipped above trigger');
        const result = qs(root, '.flows-node-run-bubble');
        const rect = result.getBoundingClientRect();
        expect(rect.left).to.be.at.least(0);
        expect(rect.right).to.be.at.most(320);
        expect(result.scrollWidth).to.be.at.most(result.clientWidth + 1);
        qs(result, 'platform-button').click();
        await elementUpdated(el);
        expect(opened).to.deep.equal([payload]);
        expect(root.querySelector('platform-popover')).to.equal(null);
    });

    it('disables documents and hides test query without namespace or nodeId', async () => {
        const el = await fixture<TestEl>(html`
            <flows-rag-resource-editor
                .resourceId=${'r1'}
                .resource=${ragResource({})}
            ></flows-rag-resource-editor>
        `);
        await elementUpdated(el);

        const titles = [...qsa(shadow(el), '.section-title')].map((node) => node.textContent);
        expect(titles).to.include(flowsEn.rag_resource_editor.section_documents);
        expect(titles).to.not.include(flowsEn.rag_resource_editor.section_test);
        expect(shadow(el).textContent).to.include(flowsEn.rag_resource_editor.documents_disabled);
        const upload = [...qsa(shadow(el), 'platform-button')]
            .find((btn) => btn.getAttribute('aria-label') === flowsEn.rag_resource_editor.documents_upload);
        expect(upload).to.not.equal(undefined);
        expect(upload!.disabled).to.equal(true);
    });

    it('throws on upload when namespace is empty', async () => {
        const el = await fixture<TestEl>(html`
            <flows-rag-resource-editor
                .resourceId=${'r1'}
                .resource=${ragResource({})}
            ></flows-rag-resource-editor>
        `);
        await elementUpdated(el);
        expect(() => el.documents.upload(new File(['x'], 'note.txt', { type: 'text/plain' }))).to.throw(
            /namespace required for upload/,
        );
    });

    it('shares a list between editors without switching a neighbouring knowledge base', async function () {
        this.timeout(20_000);
        const bus = getPlatformBus();
        const reads: unknown[] = [];
        const off = bus.subscribeType(documentsResource.events.REQUESTED, event => reads.push(event.payload));
        try {
            const stage = await fixture<TestEl>(html`
                <div>
                    <flows-rag-resource-editor .resource=${ragResource({ namespace: 'sales' })}></flows-rag-resource-editor>
                    <flows-rag-resource-editor .resource=${ragResource({ namespace: 'support' })}></flows-rag-resource-editor>
                    <flows-rag-resource-editor .resource=${ragResource({ namespace: 'sales' })}></flows-rag-resource-editor>
                </div>
            `);
            const editors = qsa(stage, 'flows-rag-resource-editor');
            const sales = editors[0]!;
            const support = editors[1]!;
            const second = editors[2]!;
            await Promise.all([...editors].map(el => elementUpdated(el)));
            expect(reads).to.deep.equal([{ namespace_id: 'sales' }, { namespace_id: 'support' }]);
            await settleDocuments(support, [{ document_id: 'same', name: 'support.pdf', status: 'completed' }]);
            await settleDocuments(sales, [{ document_id: 'same', name: 'sales.pdf', status: 'processing' }]);
            expect(qs(shadow(sales), 'platform-file-card').fileName).to.equal('sales.pdf');
            expect(qs(shadow(second), 'platform-file-card').fileName).to.equal('sales.pdf');
            expect(qs(shadow(support), 'platform-file-card').fileName).to.equal('support.pdf');
            sales.remove();
            second.resource = ragResource({ namespace: 'support' });
            expect(await second.updateComplete, 'switch settles in one update').to.be.true;
            expect(qs(shadow(second), 'platform-file-card').fileName).to.equal('support.pdf');
            expect(documentsResource.selectors.slice(bus.getState()).lists.sales).to.equal(undefined);
            expect(reads).to.have.length(2);
        } finally {
            off();
        }
    });

    it('shows document status, chunks and error from the list slice', async () => {
        const el = await fixture<TestEl>(html`
            <flows-rag-resource-editor
                .resourceId=${'r1'}
                .nodeId=${'rag_node'}
                .resource=${ragResource({ namespace: 'kb-support', default_top_k: 5 })}
            ></flows-rag-resource-editor>
        `);
        await elementUpdated(el);
        await settleDocuments(el, [
            {
                document_id: 'doc_ok',
                name: 'policy.pdf',
                status: 'completed',
                chunks_count: 4,
                created_at: '2026-08-01T00:00:00Z',
                metadata: {},
            },
            {
                document_id: 'doc_fail',
                name: 'broken.pdf',
                status: 'failed',
                chunks_count: 0,
                created_at: '2026-08-02T00:00:00Z',
                metadata: { error_message: 'embed failed' },
            },
        ]);

        const rows = [...qsa(shadow(el), 'platform-file-card')];
        expect(rows).to.have.length(2);
        expect(qs(shadow(rows[0]!), '.title').textContent).to.equal('policy.pdf');
        expect(rows[0]!.textContent).to.include(platformEn.rag_documents.indexed);
        expect(rows[0]!.textContent).to.include('4');
        expect(rows[1]!.textContent).to.include(platformEn.rag_documents.failed);
        expect(rows[1]!.textContent).to.include('embed failed');
        expect(qs(rows[1]!, '[icon="trash"]').getAttribute('aria-label')).to.include('broken.pdf');

        const list = qs(shadow(el), '.docs-list');
        for (const width of [760, 320, 390]) {
            el.style.width = `${width}px`;
            await elementUpdated(el);
            expect(list.scrollWidth).to.be.at.most(list.clientWidth);
            const last = rows[1]!;
            const error = qs(last, '.doc-error').getBoundingClientRect();
            expect(error.bottom).to.be.at.most(last.getBoundingClientRect().bottom);
            if (width === 320) {
                const date = qs(last, 'time').getBoundingClientRect();
                expect(date.top).to.be.at.least(qs(last, '.doc-status').getBoundingClientRect().bottom);
                expect(error.top).to.be.at.least(date.bottom);
            }
        }
    });

    it('binds deletion to the confirmed file and knowledge base, including a switch while open', async function () {
        this.timeout(20_000);
        const el = await fixture<TestEl>(html`
            <flows-rag-resource-editor .resource=${ragResource({ namespace: 'sales' })}></flows-rag-resource-editor>
        `);
        const requests: unknown[] = [];
        const off = getPlatformBus().subscribeType(documentRemoveOp.events.REQUESTED, event => requests.push(event.payload));
        const open = async (name: string) => {
            await settleDocuments(el, [{ document_id: 'same', name, status: 'completed' }]);
            qs(shadow(qs(shadow(el), '[icon="trash"]')), 'button').click();
            await waitUntil(() => q(document, 'platform-confirm-modal')?.open);
            const dialog = qs(document, 'platform-confirm-modal');
            await elementUpdated(dialog);
            expect(dialog.message).to.equal(platformEn.rag_documents.confirm.replace('{name}', name));
            return dialog;
        };
        const confirm = async (dialog: TestEl) => {
            qs(shadow(dialog), '.confirm-actions .btn-danger').click();
            await waitUntil(() => !dialog.open);
            await elementUpdated(dialog);
        };
        try {
            const stale = await open('sales.pdf');
            el.resource = ragResource({ namespace: 'support' });
            await elementUpdated(el);
            await confirm(stale);
            expect(requests).to.deep.equal([]);
            await confirm(await open('support.pdf'));
            await waitUntil(() => requests.length > 0);
            expect(requests).to.deep.equal([{ namespace_id: 'support', document_id: 'same' }]);
        } finally {
            off();
            q(document, 'platform-confirm-modal')?.remove();
        }
    });

    it('patches a listed document from rag/document/status_updated', async () => {
        const el = await fixture<TestEl>(html`
            <flows-rag-resource-editor
                .resourceId=${'r1'}
                .nodeId=${'rag_node'}
                .resource=${ragResource({ namespace: 'kb-support', default_top_k: 5 })}
            ></flows-rag-resource-editor>
        `);
        await elementUpdated(el);
        await settleDocuments(el, [
            {
                document_id: 'doc_1',
                name: 'draft.pdf',
                status: 'processing',
                created_at: '2026-08-01T00:00:00Z',
                metadata: {},
            },
        ]);

        const first = qs(shadow(el), 'platform-file-card');
        const button = qs(shadow(qs(first, 'platform-button')), 'button');
        button.focus();
        getPlatformBus().dispatch('rag/document/status_updated', {
            document_id: 'doc_1',
            namespace_id: 'kb-support',
            status: 'completed',
            document_name: 'draft.pdf',
            chunks_count: 6,
        });
        await elementUpdated(el);

        const row = qs(shadow(el), 'platform-file-card');
        expect(row.textContent).to.include(platformEn.rag_documents.indexed);
        expect(row.textContent).to.include('6');
        const bus = getPlatformBus();
        bus.dispatch(documentsResource.events.REQUESTED, { namespace_id: 'kb-support' });
        await elementUpdated(el);
        expect(qs(shadow(el), '.docs-list').getAttribute('aria-busy')).to.equal('true');
        expect(qs(shadow(el), 'platform-file-card')).to.equal(first);
        await settleDocuments(el, [{ document_id: 'doc_1', name: 'draft.pdf', status: 'completed', chunks_count: 6 }]);
        expect(qs(shadow(el), 'platform-file-card')).to.equal(first);
        expect(button.matches(':focus')).to.be.true;
    });

    it('writes test query into the slice and renders search hits', async () => {
        const el = await fixture<TestEl>(html`
            <flows-rag-resource-editor
                .resourceId=${'r1'}
                .nodeId=${'rag_node'}
                .resource=${ragResource({ namespace: 'kb-support', default_top_k: 5 })}
            ></flows-rag-resource-editor>
        `);
        await elementUpdated(el);
        await settleDocuments(el, []);

        const queryField = [...qsa(shadow(el), 'platform-field')]
            .find((field) => field.label === flowsEn.rag_resource_editor.field_test_query);
        expect(queryField).to.not.equal(undefined);
        queryField!.dispatchEvent(new CustomEvent('change', {
            detail: { value: 'return window' },
            bubbles: true,
            composed: true,
        }));
        expect(getPlatformBus().getState()).to.have.nested.property('flowsRagNodeTest.queryByNodeId.rag_node', 'return window');

        const bus = flowsEditorBus();
        bus.dispatch('flows/rag_node_test/search_bind', { nodeId: 'rag_node' });
        bus.dispatch(searchOp.events.SUCCEEDED, {
            result: {
                results: [
                    {
                        document_name: 'policy.pdf',
                        content: 'Customers may return goods within 14 days.',
                        score: 0.875,
                        page_label: '2',
                    },
                ],
            },
        });
        await elementUpdated(el);

        const card = q(shadow(el), '.result-card');
        expect(card).to.not.equal(null);
        expect(card!.textContent).to.include('policy.pdf');
        expect(card!.textContent).to.include('Customers may return goods within 14 days.');
        expect(card!.textContent).to.include('Score 0.875');
        expect(card!.textContent).to.include('Page 2');
        expect(card!.querySelector('button')).to.equal(null);
    });

    it('shows empty hits copy when search returned no results', async () => {
        const el = await fixture<TestEl>(html`
            <flows-rag-resource-editor
                .resourceId=${'r1'}
                .nodeId=${'rag_node'}
                .resource=${ragResource({ namespace: 'kb-support', default_top_k: 5 })}
            ></flows-rag-resource-editor>
        `);
        await elementUpdated(el);
        const bus = flowsEditorBus();
        bus.dispatch('flows/rag_node_test/search_bind', { nodeId: 'rag_node' });
        bus.dispatch(searchOp.events.SUCCEEDED, { result: { results: [] } });
        await elementUpdated(el);
        expect(shadow(el).textContent).to.include(flowsEn.rag_resource_editor.test_results_empty);
    });

    it('throws when a search hit is missing document_name', async () => {
        const el = await fixture<PlatformElement>(html`
            <flows-rag-resource-editor
                .resourceId=${'r1'}
                .nodeId=${'rag_node'}
                .resource=${ragResource({ namespace: 'kb-support', default_top_k: 5 })}
            ></flows-rag-resource-editor>
        `);
        await elementUpdated(el);
        expect(() => renderRagSearchHit(el, { content: 'x', score: 0.1 })).to.throw(
            /hit.document_name required/,
        );
    });

    it('throws when a search hit is missing a finite score', async () => {
        const el = await fixture<PlatformElement>(html`
            <flows-rag-resource-editor
                .resourceId=${'r1'}
                .nodeId=${'rag_node'}
                .resource=${ragResource({ namespace: 'kb-support', default_top_k: 5 })}
            ></flows-rag-resource-editor>
        `);
        await elementUpdated(el);
        expect(() => renderRagSearchHit(el, {
            document_name: 'policy.pdf',
            content: 'x',
        })).to.throw(/hit.score number required/);
    });

    it('shows search and index bind fields and emits default_top_k', async () => {
        const el = await fixture<TestEl>(html`
            <flows-rag-resource-editor
                .resourceId=${'r1'}
                .nodeId=${'rag_node'}
                .resource=${ragResource({ namespace: 'kb-support', default_top_k: 5 })}
            ></flows-rag-resource-editor>
        `);
        await elementUpdated(el);
        const titles = [...qsa(shadow(el), '.section-title')].map((node) => node.textContent);
        expect(titles).to.include(flowsEn.rag_resource_editor.section_search);
        expect(titles).to.include(flowsEn.rag_resource_editor.section_index);
        const topK = [...qsa(shadow(el), 'platform-field')]
            .find((field) => field.label === flowsEn.rag_resource_editor.field_default_top_k);
        expect(topK).to.not.equal(undefined);
        expect((topK as TestEl).value).to.equal(5);
        const patches: unknown[] = [];
        el.addEventListener('change', (event) => {
            if ((event as CustomEvent).detail && (event as CustomEvent).detail.resourceId === 'r1') {
                patches.push((event as CustomEvent).detail);
            }
        });
        el._onTopK({ detail: { value: 8 } });
        expect(patches).to.deep.equal([{
            resourceId: 'r1',
            patch: { config: { namespace: 'kb-support', default_top_k: 8 } },
        }]);
        expect(() => el._onTopK({ detail: { value: 0 } })).to.throw(/default_top_k >= 1/);
    });
});

describe('flows-resource-node-editor RAG on canvas', () => {
    beforeEach(() => {
        resetPlatformState();
        clearNodeTestRunHandlersForTests();
        registerNodeTestRunHandler(codeExecuteTestRunHandler);
        registerNodeTestRunHandler(ragSearchTestRunHandler);
        bootstrapFactories(NODE_FACTORIES);
        seedTranslations();
        getPlatformBus().dispatch('flows/editor/flow_loaded', {
            branchId: 'base',
            flow: {
                flow_id: 'flow_rag',
                name: 'RAG canvas',
                entry: 'rag_node',
                nodes: {
                    rag_node: {
                        node_type: 'resource',
                        name: 'Knowledge',
                        resources: { r1: { resource_id: 'r1' } },
                    },
                },
                edges: [],
                resources: {
                    r1: {
                        resource_type: 'rag',
                        name: 'Knowledge',
                        config: { namespace: 'kb-support', default_top_k: 5 },
                    },
                },
            },
        });
    });

    afterEach(() => {
        clearNodeTestRunHandlersForTests();
        fixtureCleanup();
    });

    it('hides node.files and keeps the RAG test query on the resource node', async () => {
        const el = await fixture<TestEl>(html`
            <flows-resource-node-editor
                .nodeId=${'rag_node'}
                .flowId=${'flow_rag'}
                .branchId=${'base'}
                .flowNodeType=${'resource'}
                .nodeConfig=${{
                    node_type: 'resource',
                    name: 'Knowledge',
                    resources: { r1: { resource_id: 'r1' } },
                    files: [{ file_id: 'file_1', original_name: 'secret.txt' }],
                }}
                .flowVariables=${{}}
                .graphNodes=${[]}
            ></flows-resource-node-editor>
        `);
        await elementUpdated(el);

        const base = qs(shadow(el), 'flows-base-node-editor');
        expect(base).to.not.equal(null);
        expect(q(shadow(base)!, '.field-pill-file-picker')).to.equal(null);
        expect(shadow(base).textContent).to.not.include(flowsEn.base_node_editor.files_section)!;

        const rag = qs(shadow(el), 'flows-rag-resource-editor');
        expect(rag).to.not.equal(null);
        expect(rag!.nodeId).to.equal('rag_node');
        const titles = [...qsa(shadow(rag)!, '.section-title')].map((node) => node.textContent);
        expect(titles).to.include(flowsEn.rag_resource_editor.section_documents);
        expect(titles).to.include(flowsEn.rag_resource_editor.section_test);
    });

    it('Play with empty query toasts and does not start search', async () => {
        const el = await fixture<TestEl>(html`
            <flows-resource-node-editor
                .nodeId=${'rag_node'}
                .flowId=${'flow_rag'}
                .branchId=${'base'}
                .flowNodeType=${'resource'}
                .nodeConfig=${{
                    node_type: 'resource',
                    name: 'Knowledge',
                    resources: { r1: { resource_id: 'r1' } },
                }}
                .flowVariables=${{}}
                .graphNodes=${[]}
            ></flows-resource-node-editor>
        `);
        await elementUpdated(el);
        const base = qs(shadow(el), 'flows-base-node-editor');
        const toasts: unknown[] = [];
        const stop = getPlatformBus().subscribeType(CoreEvents.UI_TOAST_SHOW, (event) => {
            toasts.push(event.payload);
        });
        await base._runNodeTest();
        stop();
        expect(toasts).to.deep.equal([
            {
                type: 'error',
                i18n_key: 'flows:rag_resource_editor.test_query_required',
                i18n_vars: null,
                duration: null,
            },
        ]);
        expect(getPlatformBus().getState()).to.have.nested.property('flowsRagNodeTest.lastNodeId', null);
        expect(getPlatformBus().getState()).to.have.nested.property('ragSearch.busy', false);
    });
});
