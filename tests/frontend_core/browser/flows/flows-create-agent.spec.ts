import { fixture, fixtureCleanup, html, expect, waitUntil, elementUpdated } from '../helpers/render.js';
import { expectModalActions } from '../helpers/control-geometry.js';
import { resetPlatformState, bootstrapTestBus } from '../helpers/reset.js';
import '@platform/lib/components/platform-modal-stack.js';
import { CoreEvents, platformFileCreateOp, collectFactories, registerFactory, getPlatformBus } from '@platform/lib/events/index.js';
import { WsTransportError } from '@platform/lib/events/factories/_transport.js';
import { platformWs } from '@platform/lib/events/effects/ws.effect.js';
import { branchCreateOp, flowsResource, flowCreateAssistantOp, flowStoreBundlesOp, flowReloadFromBundleOp, flowUpdateOp } from '../../../../apps/flows/ui/events/resources/flows.resource.js';
import { editorResource } from '../../../../apps/flows/ui/events/resources/editor.resource.js';
import { saveEditorFlow } from '../../../../apps/flows/ui/_helpers/flow-editor-save.js';
import '../../../../apps/flows/ui/modals/flows-flow-create-modal.js';
import '../../../../apps/flows/ui/modals/flows-branch-create-modal.js';
import '../../../../apps/flows/ui/modals/flows-flow-edit-modal.js';
import '../../../../apps/flows/ui/modals/flows-trigger-editor-modal.js';
import {
    triggerCreateOp, triggerUpdateOp, triggersListOp, triggerReregisterOp, triggerVerifyOp,
    triggerTestOp, platformEventsCatalogOp,
} from '../../../../apps/flows/ui/events/resources/triggers.resource.js';
import { setViewport } from '@web/test-runner-commands';
import { ensureTokensLoaded, settleAnimations, q, qs, shadow, type TestEl } from '../helpers/dom.js';

const FACTORIES = [
    platformFileCreateOp, branchCreateOp, flowsResource, flowCreateAssistantOp, flowStoreBundlesOp, flowReloadFromBundleOp, editorResource, flowUpdateOp,
    triggerCreateOp, triggerUpdateOp, triggersListOp, triggerReregisterOp, triggerVerifyOp, triggerTestOp, platformEventsCatalogOp,
];

async function openCreationWizard() {
    const stack = await fixture<TestEl>(html`<platform-modal-stack></platform-modal-stack>`);
    getPlatformBus().dispatch(CoreEvents.UI_MODAL_OPEN, { kind: 'flows.flow_create', props: {} });
    await elementUpdated(stack);
    const modal = qs(document, 'flows-flow-create-modal');
    await elementUpdated(modal);
    return modal;
}

describe('Flows agent creation and publication', () => {
    let original: typeof platformWs.request;
    beforeEach(() => {
        resetPlatformState();
        for (const factory of FACTORIES) registerFactory(factory);
        const collected = collectFactories(FACTORIES);
        bootstrapTestBus({ slices: collected.slices, effects: collected.effects });
        original = platformWs.request;
        platformWs.request = async opts => {
            if (opts.type === 'flows/flows/store_bundles_requested') return [{ bundle_id: 'garden', name: 'Garden' }];
            if (opts.type === 'flows/flows/reload_from_bundle_requested') throw new WsTransportError('offline', 'unavailable');
            throw new Error(`unexpected WS request ${opts.type}`);
        };
    });

    it('создаёт помощника с ролью через штатную операцию и сохраняет ввод при ошибке', async () => {
        const modal = await openCreationWizard();
        const root = shadow(modal);
        qs(shadow(qs(root, 'platform-picker-card[value="assistant"]')), 'button.picker-card').click();
        await elementUpdated(modal);
        const form = qs(root, 'flow-ui-assistant-create');
        const editor = shadow(form);
        const button = qs(editor, '[data-action="create"]');
        for (const [field, value] of [['name', 'Research'], ['instructions', '  ']]) {
            qs(editor, '[data-field=' + field + ']').dispatchEvent(new CustomEvent('change', { detail: { value } }));
        }
        await elementUpdated(form);
        expect(button.disabled).to.equal(true);
        const role = qs(editor, '[data-field=instructions]');
        role.dispatchEvent(new CustomEvent('change', { detail: { value: 'Check weekly sales' } }));
        await elementUpdated(form);
        const requests: unknown[] = [];
        platformWs.request = async opts => {
            if (opts.type !== 'flows/flows/create_assistant_requested') throw new Error(opts.type);
            requests.push(opts.payload);
            if (requests.length === 1) throw new WsTransportError('offline', 'offline');
            return { flow_id: 'agent_sales', name: 'Research' };
        };
        button.click();
        await waitUntil(() => !!q(editor, '[role=alert]'), 'creation failure');
        expect(role.value).to.equal('Check weekly sales');
        button.click();
        await waitUntil(() => requests.length === 2, 'retry');
        expect(requests[1]).to.deep.equal({name: 'Research', instructions: 'Check weekly sales'});
    });

    afterEach(async () => {
        const modal = q(document, 'flows-flow-create-modal, flows-branch-create-modal, flows-flow-edit-modal, flows-trigger-editor-modal');
        if (modal) {
            getPlatformBus().dispatch(CoreEvents.UI_MODAL_CLOSE, { id: modal._modalId });
            await waitUntil(() => !modal.isConnected, 'wizard closed');
        }
        platformWs.request = original;
        fixtureCleanup();
    });

    it('keeps search below the heading without clipping the prompt at phone width', async () => {
        const { innerWidth: width, innerHeight: height } = window;
        await ensureTokensLoaded();
        try {
            await setViewport({ width: 390, height: 844 });
            const modal = await openCreationWizard();
            const root = shadow(modal);
            await settleAnimations(qs(root, '.modal'));
            const header = qs(root, '.modal-header');
            const search = qs(root, 'platform-modal-search-field');
            const prompt = qs(root, '.modal-subtitle');
            expect(search.getBoundingClientRect().top).to.be.at.least(prompt.getBoundingClientRect().bottom);
            expect(search.clientWidth).to.be.greaterThan(300);
            expect(prompt.scrollWidth).to.be.at.most(prompt.clientWidth);
            expect(header.scrollWidth).to.be.at.most(header.clientWidth);
        } finally {
            await setViewport({ width, height });
        }
    });

    it('suggests a valid ID, keeps technical fields closed and shows invalid input before submit', async () => {
        const modal = await openCreationWizard();
        const root = shadow(modal);
        expect(q(root, 'platform-icon[name="save"]')).to.equal(null);
        qs(shadow(qs(root, 'platform-picker-card[value="react"]')), 'button.picker-card').click();
        await elementUpdated(modal);
        expect(q(root, '[data-field="name"]')).to.exist;
        expect(q(root, '[data-field="description"]')).to.exist;
        expect(q(root, '[data-field="id"]')).to.equal(null);
        expect(modal._identity.id).to.match(/^[a-z][a-z0-9_]*$/);
        qs(shadow(qs(root, '[data-action="advanced"]')), 'button').click();
        await elementUpdated(modal);
        const id = qs(root, '[data-field="id"]');
        id.dispatchEvent(new CustomEvent('change', { detail: { value: 'Bad ID' } }));
        await elementUpdated(modal);
        expect(id.error).to.be.a('string').and.not.empty;
        expect(qs(root, 'platform-button[variant="primary"]').disabled).to.equal(true);
    });

    it('creates an agent without opening the ID field and opens only the confirmed editor', async () => {
        const modal = await openCreationWizard();
        const root = shadow(modal);
        qs(shadow(qs(root, 'platform-picker-card[value="react"]')), 'button.picker-card').click();
        await elementUpdated(modal);
        const field = qs(root, '[data-field="name"]');
        const input = qs(shadow(qs(shadow(field), 'platform-field-string')), 'input');
        input.value = 'Garden';
        input.dispatchEvent(new InputEvent('input', { bubbles: true }));
        const description = qs(root, '[data-field="description"]');
        const textarea = qs(shadow(qs(shadow(description), 'platform-field-text')), 'textarea');
        textarea.value = 'Plant advice';
        textarea.dispatchEvent(new InputEvent('input', { bubbles: true }));
        await elementUpdated(modal);
        const route: string[] = [];
        const id = modal._identity.id;
        modal.navigate = (key: string, params: { flowId: string }) => route.push(key, params.flowId);
        const sent: unknown[] = [];
        platformWs.request = async opts => {
            if (opts.type !== 'flows/flows/create_requested') throw new Error(`unexpected ${opts.type}`);
            sent.push(opts.payload);
            return { flow_id: id, name: 'Garden', branches: {} };
        };
        qs(shadow(qs(root, 'platform-button[variant="primary"]')), 'button').click();
        await waitUntil(() => route.length > 0, 'editor route');
        expect(route).to.deep.equal(['flow_editor', id]);
        expect(sent).to.have.length(1);
        expect(sent[0]).to.include({ name: 'Garden', description: 'Plant advice', flow_id: id });
        expect(sent[0]).to.have.nested.property('nodes.agent.prompt', 'You are a helpful AI agent.');
        expect(sent[0]).not.to.have.nested.property('nodes.agent.config');
        expect(modal._flows.byId[id].name).to.equal('Garden');
    });

    it('requires the A2A address and creates a remote node with that endpoint', async () => {
        const modal = await openCreationWizard();
        const root = shadow(modal);
        qs(shadow(qs(root, 'platform-picker-card[value="external"]')), 'button.picker-card').click();
        await elementUpdated(modal);
        const input = qs(shadow(qs(shadow(qs(root, '[data-field="endpoint"]')), 'platform-field-string')), 'input');
        const submit = qs(shadow(qs(root, 'platform-button[variant="primary"]')), 'button');
        expect(submit.disabled).to.equal(true);
        input.value = 'incomplete';
        input.dispatchEvent(new InputEvent('input', { bubbles: true }));
        await elementUpdated(modal);
        expect(submit.disabled).to.equal(true);
        const sent: unknown[] = [];
        platformWs.request = async opts => {
            if (opts.type !== 'flows/flows/create_requested') throw new Error(`unexpected ${opts.type}`);
            sent.push(opts.payload);
            return { flow_id: modal._identity.id, name: 'Remote', branches: {} };
        };
        modal.navigate = () => {};
        input.value = 'https://example.org/agent';
        input.dispatchEvent(new InputEvent('input', { bubbles: true }));
        await elementUpdated(modal);
        expect(submit.disabled).to.equal(false);
        submit.click();
        await waitUntil(() => sent.length === 1, 'remote agent submitted');
        expect(sent[0]).to.have.nested.property('nodes.remote.node_type', 'remote_flow');
        expect(sent[0]).to.have.nested.property('nodes.remote.url', 'https://example.org/agent');
    });

    it('keeps a failed installation open with the entered name and no navigation', async () => {
        const modal = await openCreationWizard();
        const root = shadow(modal);
        await waitUntil(() => q(root, 'platform-picker-card[value="garden"]') !== null, 'bundle loaded');
        qs(shadow(qs(root, 'platform-picker-card[value="garden"]')), 'button.picker-card').click();
        await elementUpdated(modal);
        let navigated = false;
        modal.navigate = () => { navigated = true; };
        await modal._onSubmit();
        await elementUpdated(modal);
        expect(q(root, '[role="alert"]')).to.exist;
        expect(qs(root, '[data-field="name"]').value).to.equal('Garden');
        expect(modal.loading).to.equal(false);
        expect(modal.open).to.equal(true);
        expect(navigated).to.equal(false);
    });

    it('keeps branch input after failure and closes only on a confirmed retry', async () => {
        const stack = await fixture<TestEl>(html`<platform-modal-stack></platform-modal-stack>`);
        getPlatformBus().dispatch(CoreEvents.UI_MODAL_OPEN, { kind: 'flows.branch_create', props: { flowId: 'garden' } });
        await elementUpdated(stack);
        const modal = qs(document, 'flows-branch-create-modal');
        await elementUpdated(modal);
        const root = shadow(modal);
        const submit = qs(root, 'platform-button[variant="primary"]');
        expect(submit.disabled).to.equal(true);
        const name = qs(root, '[data-field="name"]');
        const input = qs(shadow(qs(shadow(name), 'platform-field-string')), 'input');
        input.value = 'Experimental';
        input.dispatchEvent(new InputEvent('input', { bubbles: true }));
        await elementUpdated(modal);
        const requests: unknown[] = [];
        platformWs.request = async opts => {
            if (opts.type !== 'flows/flows/branch_create_requested') throw new Error(`unexpected ${opts.type}`);
            requests.push(opts.payload);
            if (requests.length === 1) throw new WsTransportError('offline', 'unavailable');
            return { status: 'success', branch_id: modal._identity.id };
        };
        qs(shadow(submit), 'button').click();
        await waitUntil(() => q(root, '[role="alert"]') !== null, 'branch error');
        expect(modal.open).to.equal(true);
        expect(input.value).to.equal('Experimental');
        qs(shadow(submit), 'button').click();
        await waitUntil(() => !modal.isConnected, 'branch created');
        expect(requests).to.have.length(2);
        expect(requests[0]).to.deep.equal(requests[1]);
        expect(requests[0]).to.include({ name: 'Experimental', flow_id: 'garden' });
    });

    it('keeps an edited name and its base version on retry and respects cancelled navigation', async () => {
        const stack = await fixture<TestEl>(html`<platform-modal-stack></platform-modal-stack>`);
        const bus = getPlatformBus();
        const flow = { flow_id: 'garden', version: 'v1', name: 'Garden', description: null, branches: {} };
        bus.dispatch('flows/flows/list_loaded', { items: [flow], total: 1 });
        bus.dispatch(CoreEvents.UI_MODAL_OPEN, { kind: 'flows.flow_edit', props: { flowId: 'garden' } });
        await elementUpdated(stack);
        const modal = qs(document, 'flows-flow-edit-modal');
        await elementUpdated(modal);
        const root = shadow(modal);
        const field = qs(root, '[data-field="name"]');
        field.dispatchEvent(new CustomEvent('change', { detail: { value: 'New name' } }));
        await elementUpdated(modal);
        expect(modal.isDirty).to.equal(true);
        let navigated = false;
        modal.navigate = () => { navigated = true; };
        modal.closeWithConfirmation = async () => false;
        await modal._openEvaluationLab();
        expect(navigated).to.equal(false);
        const requests: unknown[] = [];
        platformWs.request = async opts => {
            if (opts.type !== 'flows/flows/update_requested') throw new Error(`unexpected ${opts.type}`);
            requests.push(opts.payload);
            if (requests.length === 1) throw new WsTransportError('offline', 'unavailable');
            return { ...flow, version: 'v2', name: 'New name' };
        };
        await modal._onSubmit();
        await elementUpdated(modal);
        expect(q(root, '[role="alert"]')).to.exist;
        expect(field.value).to.equal('New name');
        expect(modal.open).to.equal(true);
        expect(qs(root, 'platform-button[variant="primary"]').disabled).to.equal(false);
        await modal._onSubmit();
        await waitUntil(() => !modal.isConnected, 'saved metadata');
        expect(requests).to.have.length(2);
        expect(requests[0]).to.include({ flow_id: 'garden', name: 'New name', base_version: 'v1' });
        expect(requests[1]).to.deep.equal(requests[0]);
    });

    it('retries the event catalog only on explicit request', async () => {
        const stack = await fixture<TestEl>(html`<platform-modal-stack></platform-modal-stack>`);
        const bus = getPlatformBus();
        bus.dispatch('flows/flows/list_loaded', { items: [{ flow_id: 'garden', branches: {} }], total: 1 });
        bus.dispatch(CoreEvents.UI_MODAL_OPEN, { kind: 'flows.trigger_editor', props: { flowId: 'garden', trigger: null } });
        await elementUpdated(stack);
        const modal = qs(document, 'flows-trigger-editor-modal');
        await elementUpdated(modal);
        const root = shadow(modal);
        expectModalActions(root, 2);
        const command = 'flows/platform_events/catalog_requested';
        const calls: string[] = [];
        platformWs.request = async opts => {
            calls.push(opts.type);
            if (opts.type !== command) throw new Error(`unexpected ${opts.type}`);
            if (calls.length === 1) throw new WsTransportError('offline', 'unavailable');
            return { items: [] };
        };
        qs(shadow(qs(root, '[value="platform_event"]')), 'button.picker-card').click();
        const retry = () => q(root, 'platform-empty-state[icon="alert-circle"] platform-button');
        await waitUntil(() => !!retry(), 'missing event catalog retry');
        await elementUpdated(modal);
        expect(calls).to.deep.equal([command]);
        qs(root, 'platform-empty-state platform-button').click();
        await waitUntil(() => calls.length === 2 && !retry(), 'event catalog did not recover');
        expect(calls).to.deep.equal([command, command]);
    });

    it('keeps trigger data and retries only the failed request', async () => {
        const stack = await fixture<TestEl>(html`<platform-modal-stack></platform-modal-stack>`);
        const bus = getPlatformBus();
        bus.dispatch('flows/flows/list_loaded', { items: [{ flow_id: 'garden', branches: {} }], total: 1 });
        bus.dispatch(CoreEvents.UI_MODAL_OPEN, { kind: 'flows.trigger_editor', props: { flowId: 'garden', trigger: null } });
        await elementUpdated(stack);
        const modal = qs(document, 'flows-trigger-editor-modal');
        await elementUpdated(modal);
        const root = shadow(modal);
        expect(q(root, 'platform-icon[name="save"]')).to.equal(null);
        expect(q(root, '.form-footer platform-button[variant="ghost"]')).to.exist;
        qs(root, '[data-field="id"]').dispatchEvent(new CustomEvent('change', { detail: { value: 'daily' } }));
        qs(root, '[data-field="name"]').dispatchEvent(new CustomEvent('change', { detail: { value: 'Morning' } }));
        qs(shadow(qs(root, '[value="cron"]')), 'button.picker-card').click();
        await elementUpdated(modal);
        const sent: string[] = [];
        platformWs.request = async opts => {
            sent.push(opts.type);
            if (opts.type === 'flows/triggers/list_requested') return { items: [], total: 0 };
            if (opts.type !== 'flows/triggers/create_requested') throw new Error(`unexpected ${opts.type}`);
            if (sent.length === 1) throw new WsTransportError('offline', 'unavailable');
            return { trigger_id: 'daily' };
        };
        await modal._performSave();
        await elementUpdated(modal);
        expect(q(root, '.form-footer [role="alert"]')).to.exist;
        expect(qs(root, '[data-field="name"]').value).to.equal('Morning');
        expect(modal.open).to.equal(true);
        expect(sent).to.deep.equal(['flows/triggers/create_requested']);
        await modal._performSave();
        await waitUntil(() => !modal.isConnected, 'trigger saved');
        expect(sent).to.deep.equal(['flows/triggers/create_requested', 'flows/triggers/create_requested', 'flows/triggers/list_requested']);
    });

    it('preserves unsaved edits on failure and during a pending publish, then confirms the next version', async () => {
        const host = await openCreationWizard();
        const editor = host.useOp('flows/editor');
        const update = host.useOp('flows/flow_update');
        const bus = getPlatformBus();
        bus.dispatch('flows/editor/flow_loaded', {
            flow: { flow_id: 'garden', version: 'v1', name: 'Garden', nodes: {}, edges: [], variables: {} },
            branchId: 'base',
        });
        editor.setDirty({ dirty: true });
        platformWs.request = async () => { throw new WsTransportError('offline', 'unavailable'); };
        expect(await saveEditorFlow(editor, update, 'garden')).to.equal(false);
        expect(editor.state.isSaving).to.equal(false);
        expect(editor.state.isDirty).to.equal(true);
        expect(editor.state.flowConfig.version).to.equal('v1');
        platformWs.request = async () => {
            editor.patchFlowConfig({ patch: { name: 'New name' } });
            return { flow_id: 'garden', version: 'v2' };
        };
        const pending = saveEditorFlow(editor, update, 'garden');
        expect(await saveEditorFlow(editor, update, 'garden')).to.equal(false);
        expect(await pending).to.equal(true);
        expect(editor.state.flowConfig.version).to.equal('v2');
        expect(editor.state.flowConfig.name).to.equal('New name');
        expect(editor.state.isDirty).to.equal(true);
        platformWs.request = async () => ({ flow_id: 'garden', version: 'v3' });
        expect(await saveEditorFlow(editor, update, 'garden')).to.equal(true);
        expect(editor.state.flowConfig.version).to.equal('v3');
        expect(host._flows.byId.garden.version).to.equal('v3');
        expect(editor.state.isDirty).to.equal(false);
        expect(editor.state.isSaving).to.equal(false);
    });
});
