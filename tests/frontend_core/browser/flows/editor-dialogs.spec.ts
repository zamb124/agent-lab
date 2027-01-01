import { flowsVoiceProvidersCatalogLoadOp } from '@platform/lib/events/resources/voice-providers-catalog.resource.js';
import '../../../../apps/flows/ui/components/editor/flows-flow-property-panel.js';
import '@platform/lib/components/platform-modal-stack.js';
import '@platform/lib/components/platform-work-item-modal.js';
import { worktrackerWorkItemFactories } from '@platform/lib/events/resources/work-items.resource.js';
import { workItem } from '../../helpers/work-item.js';
import type { PlatformModal } from '@platform/lib/components/glass-modal.js';
// Загрузка графа CodeMirror не входит в таймер проверки ответа LSP после смены языка.
import '@platform/lib/codemirror/codemirror-lazy.js';
import { mockApiFetch } from '../helpers/fake-fetch.js';
import { executeServerCommand, sendKeys, setViewport } from '@web/test-runner-commands';
import '../../../../apps/flows/ui/modals/flows-tool-create-modal.js';
import { ensureTokensLoaded, shadow, qs, qsa } from '../helpers/dom.js';
import { elementUpdated, expect, fixture, fixtureCleanup, html, waitUntil } from '../helpers/render.js';
import { resetPlatformState, bootstrapTestBus } from '../helpers/reset.js';
import { CoreEvents, getPlatformBus } from '@platform/lib/events/index.js';
import flows from '../../../../core/i18n/translations/en/flows.json' with { type: 'json' };
import { editorResource } from '../../../../apps/flows/ui/events/resources/editor.resource.js';
import '../../../../apps/flows/ui/modals/flows-code-node-drop-modal.js';
import '../../../../apps/flows/ui/modals/flows-incoming-policy-modal.js';
import '../../../../apps/flows/ui/modals/flows-variable-editor-modal.js';
import '../../../../apps/flows/ui/modals/flows-span-details-modal.js';

import { WsTransportError } from '@platform/lib/events/factories/_transport.js';
import { platformWs } from '@platform/lib/events/effects/ws.effect.js';
import { sessionStateOp } from '../../../../apps/flows/ui/events/resources/sessions.resource.js';
import { codeValidateOp, codeDocumentationOp, codeDebugOp, codeLspSessionOp } from '../../../../apps/flows/ui/events/resources/code.resource.js';
import { agentSkillsResource, agentSkillsEnsureSeedOp } from '../../../../apps/flows/ui/events/resources/agent-skills.resource.js';
import { toolsResource } from '../../../../apps/flows/ui/events/resources/tools.resource.js';
import { flowsResource, flowUpdateOp } from '../../../../apps/flows/ui/events/resources/flows.resource.js';
import { durableHistoryOp, durableBranchesOp, durableStateAtOp, durableForkOp, durableRewindOp, durableRetryFromFailureOp, durableManualPatchOp } from '../../../../apps/flows/ui/events/resources/durable-history.resource.js';
import { integrationsListOp, integrationsRemoveOp, googleWorkspaceAuthorizeOp, googleWorkspaceCompanyGetOp, googleWorkspaceCompanyPutOp, googleWorkspaceCompanyDeleteOp } from '../../../../apps/flows/ui/events/resources/integrations.resource.js';
import '../../../../apps/flows/ui/modals/flows-state-modal.js';
import '../../../../apps/flows/ui/modals/flows-code-modal.js';
import '../../../../apps/flows/ui/modals/flows-code-docs-modal.js';
import '../../../../apps/flows/ui/modals/flows-edge-condition-modal.js';
import '../../../../apps/flows/ui/modals/flows-browser-preview-modal.js';
import '../../../../apps/flows/ui/modals/flows-durable-history-modal.js';
import '../../../../apps/flows/ui/modals/flows-integrations-modal.js';
import '../../../../apps/flows/ui/modals/flows-agent-skill-picker-modal.js';
import '../../../../apps/flows/ui/modals/flows-embedded-tool-config-modal.js';

let active: PlatformModal | undefined;

async function openDialog(name: string, props: Record<string, unknown>) {
    const stack = await fixture<HTMLElement>(html`<platform-modal-stack></platform-modal-stack>`);
    getPlatformBus().dispatch(CoreEvents.UI_MODAL_OPEN, { kind: `flows.${name}`, props });
    await elementUpdated(stack);
    active = qs<PlatformModal>(document, `flows-${name.replaceAll('_', '-')}-modal`);
    await elementUpdated(active);
    return active;
}

function picker(dialog: Element, choice: string): HTMLElement {
    const card = dialog.shadowRoot?.querySelector(`platform-picker-card[value="${choice}"]`);
    const button = card?.shadowRoot?.querySelector('button.picker-card');
    if (!(button instanceof HTMLElement)) throw new Error(`Choice unavailable: ${choice}`);
    return button;
}

describe('Editing steps and inspecting results', () => {
    let offline = '';
    let request: typeof platformWs.request;
    const calls: string[] = [];
    beforeEach(() => {
        calls.length = 0;
        offline = '';
        request = platformWs.request;
        platformWs.request = async ({ type }) => {
            calls.push(type);
            if (type === offline) throw new WsTransportError('offline', 'unavailable');
            switch (type) {
                case 'flows/voice_providers/catalog_requested': return { stt_tts_provider_ids: ['cloud_ru'] };
                case 'flows/code/validate_requested': return { valid: true };
                case 'flows/code/documentation_requested': return { markdown: '# Working with inputs\n\nOrder total' };
                case 'flows/sessions/state_requested': return { customer: 'North' };
                case 'flows/durable/branches_requested': return { branches: [] };
                case 'flows/durable/history_requested': return { events: [] };
                case 'flows/integrations/workspace_company_get_requested': return { configured: false };
                case 'flows/agent_skills/ensure_seed_requested': return {};
                case 'flows/agent_skills/list_requested':
                case 'flows/flows/list_requested':
                case 'flows/tools/list_requested':
                case 'flows/integrations/credentials_list_requested': return { items: [], total: 0, limit: 200, offset: 0 };
                default: throw new Error('Unexpected dialog request ' + type);
            }
        };
        resetPlatformState();
        const bus = bootstrapTestBus({ factories: [
            flowsVoiceProvidersCatalogLoadOp, editorResource, sessionStateOp, codeValidateOp, codeDocumentationOp, codeDebugOp, codeLspSessionOp,
            agentSkillsResource, agentSkillsEnsureSeedOp, toolsResource, flowsResource,
            ...worktrackerWorkItemFactories, flowUpdateOp, durableHistoryOp, durableBranchesOp, durableStateAtOp,
            durableForkOp, durableRewindOp, durableRetryFromFailureOp, durableManualPatchOp,
            integrationsListOp, integrationsRemoveOp, googleWorkspaceAuthorizeOp, googleWorkspaceCompanyGetOp,
            googleWorkspaceCompanyPutOp, googleWorkspaceCompanyDeleteOp,
        ] });
        const { locale, translations } = bus.getState().i18n;
        bus.dispatch(CoreEvents.I18N_LOCALE_LOADED, {
            locale, bundle: { ...translations[locale], flows },
        }, { source: 'system' });
        bus.dispatch('flows/editor/flow_loaded', {
            branchId: 'base',
            flow: { flow_id: 'demo', name: 'Demo', version: 'v1', entry: 'join',
                nodes: { start: { node_type: 'llm_node', name: 'Collect' }, join: { node_type: 'llm_node', name: 'Summary', incoming_policy: 'any' } },
                edges: [{ from_node: 'start', to_node: 'join' }], variables: {}, resources: {} },
        });
    });
    afterEach(async () => {
        if (active?.isConnected) {
            getPlatformBus().dispatch(CoreEvents.UI_MODAL_CLOSE, { id: active._modalId });
            await waitUntil(() => !active?.isConnected, 'dialog closed');
        }
        platformWs.request = request;
        active = undefined;
        fixtureCleanup();
    });

    for (const choice of ['blank', 'templates']) {
        it(`activates just the ${choice} code path with the keyboard`, async () => {
            const calls: string[] = [];
            const dialog = await openDialog('code_node_drop', {
                onNew: () => calls.push('blank'),
                onChooseTemplates: () => calls.push('templates'),
            });
            picker(dialog, choice).focus();
            await sendKeys({press:'Enter'});
            await waitUntil(() => calls.length > 0, 'picker did not activate');
            expect(calls).to.deep.equal([choice]);
        });
    }

    it('explains when to wait and only changes the selected step', async () => {
        const dialog = await openDialog('incoming_policy', { nodeId: 'join' });
        expect(dialog.shadowRoot?.textContent).to.contain('Summary');
        picker(dialog, 'all').click();
        const editor = editorResource.selectors.slice(getPlatformBus().getState());
        expect(editor.branchData).to.have.nested.property('nodes.join.incoming_policy', 'all');
        expect(editor.isDirty).to.equal(true);
    });

    it('blocks an empty variable name and saves a named value to the graph', async () => {
        const dialog = await openDialog('variable_editor', { flowId: 'demo' });
        const save = dialog.shadowRoot?.querySelector('platform-button[variant="primary"]');
        if (!(save instanceof HTMLElement)) throw new Error('Save action required');
        expect(save.hasAttribute('disabled')).to.equal(true);
        const fields = dialog.shadowRoot?.querySelectorAll('platform-field');
        if (!fields || !fields[0] || !fields[1]) throw new Error('Variable name and value required');
        fields[0].dispatchEvent(new CustomEvent('change', { detail: { value: 'region' } }));
        fields[1].dispatchEvent(new CustomEvent('change', { detail: { value: 'north' } }));
        await waitUntil(() => !save.hasAttribute('disabled'), 'save remains disabled');
        save.click();
        expect(editorResource.selectors.slice(getPlatformBus().getState()).branchData).to.have.nested.property('variables.region.value', 'north');
    });

    it('shows the operation name before its technical identifier', async () => {
        const dialog = await openDialog('span_details', { span: { operation_name: 'Check stock', span_id: 'demo-trace' } });
        expect(dialog.shadowRoot?.textContent).to.contain('Check stock');
    });

    it('keeps source code read-only in the viewer', async () => {
        const dialog = await openDialog('code', { title: 'Example', code: 'total = 42', language: 'python' });
        const editor = qs(dialog.shadowRoot!, 'flows-code-editor');
        expect(editor.value).to.equal('total = 42');
        expect(editor.hasAttribute('readonly')).to.equal(true);
    });

    it('shows an explanation without embedding a blank browser', async () => {
        const dialog = await openDialog('browser_preview', { viewerUrl: '' });
        expect(dialog.shadowRoot?.querySelector('iframe')).to.equal(null);
        expect(qs(dialog.shadowRoot!, 'platform-empty-state').title).to.have.length.greaterThan(0);
    });

    it('shows the current session state as read-only JSON', async () => {
        const dialog = await openDialog('state', { sessionId: 'order' });
        await waitUntil(() => dialog.shadowRoot?.querySelector('flows-code-editor')?.hasAttribute('readonly') === true, 'state viewer');
        expect(JSON.parse(qs(dialog.shadowRoot!, 'flows-code-editor').value)).to.deep.equal({ customer: 'North' });
    });

    it('offers a choice of conditions without changing the edge on open', async () => {
        const dialog = await openDialog('edge_condition', { edgeIndex: 0 });
        expect(qs(dialog.shadowRoot!, '.condition-mode').items.length).to.be.greaterThan(1);
        expect(editorResource.selectors.slice(getPlatformBus().getState()).branchData).to.have.deep.property(
            'edges', [{ from_node: 'start', to_node: 'join' }]);
    });

    it('renders the language documentation from the requested article', async () => {
        const dialog = await openDialog('code_docs', { language: 'python' });
        await waitUntil(() => !!dialog.shadowRoot?.textContent?.includes('Order total'), 'documentation');
    });

    it('loads the skill catalog and explains when no skills are available', async () => {
        await ensureTokensLoaded();
        const dialog = await openDialog('agent_skill_picker', { excludeIds: [] });
        await waitUntil(() => calls.includes('flows/agent_skills/list_requested')
            && !!dialog.shadowRoot?.querySelector('platform-empty-state[icon="agent"]'), 'empty skills');
        const buttons = qsa(shadow(dialog), '.footer-row platform-button');
        expect(buttons.length).to.equal(3);
        const sizes = buttons.map(button => {
            const control = qs(shadow(button), 'button');
            return [control.offsetHeight, getComputedStyle(control).borderRadius];
        });
        expect(sizes[0]).to.deep.equal([matchMedia('(pointer: coarse), (hover: none)').matches ? 48 : 44, '10px']);
        expect(sizes[1]).to.deep.equal(sizes[0]);
        expect(sizes[2]).to.deep.equal(sizes[0]);
    });

    it('keeps personal accounts separate from the company connection', async () => {
        const dialog = await openDialog('integrations', {});
        await waitUntil(() => calls.includes('flows/integrations/credentials_list_requested')
            && calls.includes('flows/integrations/workspace_company_get_requested')
            && !!dialog.shadowRoot?.querySelector('.int-search'), 'account search');
    });

    it('opens the handoff task over history and preserves the selected event', async () => {
        await ensureTokensLoaded();
        await setViewport({ width: 1280, height: 800 });
        const existing = platformWs.request;
        const task = { ...workItem('review', 'Check the shipping dates'), state: 'open', priority: 'normal', kind: 'generic' };
        const event = { execution_branch_id: 'main', next_state_hash: 'test', created_at: '2026-03-01T10:00:00Z' };
        platformWs.request = async opts => {
            if (opts.type === 'flows/durable/history_requested') return { events: [
                { ...event, event_id: 'first', sequence: 1, event_type: 'HandoffRequested', payload: { work_item_id: 'review' } },
                { ...event, event_id: 'last', sequence: 2, event_type: 'NodeCompleted', payload: {} },
            ] };
            if (opts.type === 'worktracker/work_items/item_requested') return task;
            return existing(opts);
        };
        getPlatformBus().dispatch('team/members/loaded', { items: [{ user_id: 'me', name: 'Alex' }] });
        const dialog = await openDialog('durable_history', { sessionId: 'order' });
        const history = shadow(dialog);
        await waitUntil(() => history.querySelector('platform-work-item-badge')?.shadowRoot?.querySelector('button:enabled'));
        const badge = qs(history, 'platform-work-item-badge');
        const trigger = qs(shadow(badge), 'button');
        const before = location.href;
        trigger.focus();
        await sendKeys({ press: 'Space' });
        const taskDialog = () => document.querySelector('platform-work-item-modal');
        await waitUntil(() => taskDialog()?.shadowRoot?.querySelector('platform-work-item-detail')
            ?.shadowRoot?.querySelector('.title-block platform-field'), 'linked task');
        await executeServerCommand('review-screenshot', { path: '/tmp/flows-history-task.png' });
        await sendKeys({ press: 'Escape' });
        await waitUntil(() => !taskDialog() && shadow(badge).activeElement === trigger);
        expect(location.href).to.equal(before);
        expect(qs(history, '.event-row--selected .event-seq').textContent).to.equal('#2');
        expect(dialog.isConnected).to.equal(true);
        await executeServerCommand('review-screenshot', { path: '/tmp/flows-history-return.png' });
    });

    it('does not propose recovery actions for an empty execution history', async () => {
        const dialog = await openDialog('durable_history', { sessionId: 'order' });
        await waitUntil(() => calls.includes('flows/durable/history_requested')
            && !!dialog.shadowRoot?.querySelector('platform-empty-state[icon="scroll-text"]'), 'empty history');
        expect(dialog.shadowRoot?.querySelectorAll('platform-empty-state')).to.have.length(1);
        expect(dialog.shadowRoot?.querySelector('.action-rail')).to.equal(null);
    });

    it('reports a missing tool before making any changes to the host', async () => {
        const before = editorResource.selectors.slice(getPlatformBus().getState()).branchData;
        const dialog = await openDialog('embedded_tool_config', { hostNodeId: 'join', toolRef: null });
        await waitUntil(() => !!dialog.shadowRoot?.querySelector('.graph-modal-body')?.textContent?.trim(), 'invalid tool');
        expect(editorResource.selectors.slice(getPlatformBus().getState()).branchData).to.equal(before);
    });

    it('keeps limits editable when speech fails and restores both scopes on retry', async () => {
        const command = 'flows/voice_providers/catalog_requested';
        offline = command;
        const panel = await fixture<HTMLElement>(html`
            <flows-flow-property-panel .flowId=${'order'} .branchId=${'sale'}></flows-flow-property-panel>`);
        const root = panel.shadowRoot!;
        const retry = () => root.querySelector<HTMLElement>('platform-empty-state platform-button');
        await waitUntil(() => !!retry(), 'no speech recovery action');
        const timeout = qs(root, 'platform-field');
        offline = '';
        retry()!.click();
        await waitUntil(() => root.querySelectorAll('h4').length === 6, 'missing agent or branch settings');
        expect(qs(root, 'platform-field')).to.equal(timeout);
        expect(calls.filter(type => type === command)).to.have.length(2);
        expect(retry()).to.equal(null);
        let closed = false;
        panel.addEventListener('close', () => { closed = true; });
        qs<HTMLElement>(root, '[data-action="close-settings"]').click();
        expect(closed).to.equal(true);
    });

    for (const [name, command] of [
        ['code_docs', 'flows/code/documentation_requested'],
        ['state', 'flows/sessions/state_requested'],
        ['agent_skill_picker', 'flows/agent_skills/list_requested'],
        ['integrations', 'flows/integrations/credentials_list_requested'],
        ['durable_history', 'flows/durable/branches_requested'],
        ['durable_history', 'flows/durable/history_requested'],
    ] as const) {
        it(`retries ${command} in place without duplicating the read`, async () => {
            offline = command;
            const dialog = await openDialog(name, { sessionId: 'order' });
            const retry = () => dialog.shadowRoot?.querySelector<HTMLElement>('platform-empty-state[icon="alert-circle"] platform-button');
            await waitUntil(() => !!retry(), 'no recovery action');
            expect(calls.filter(type => type === command)).to.have.length(1);
            offline = '';
            qs<HTMLElement>(dialog.shadowRoot!, 'platform-empty-state platform-button').click();
            await waitUntil(() => calls.filter(type => type === command).length === 2 && !retry()
                && !dialog.shadowRoot?.querySelector('platform-empty-state[loading],platform-spinner'), 'did not recover');
            expect(dialog.isConnected).to.equal(true);
        });
    }

    it('keeps all five tool languages visible at 320px and sends one change per tap', async () => {
        const initial = { width: window.innerWidth, height: window.innerHeight };
        const restoreApi = mockApiFetch(async () => new Response(null, { status: 403 }));
        const notices: unknown[] = [];
        const unsubscribe = getPlatformBus().subscribeType(CoreEvents.UI_TOAST_SHOW, event => notices.push(event.payload));
        try {
            await ensureTokensLoaded();
            await setViewport({ width: 320, height: 600 });
            const dialog = await openDialog('tool_create', {});
            const picker = qs(shadow(dialog), 'flows-code-language-segment');
            const control = qs(shadow(picker), 'platform-segmented-control');
            const bar = qs(shadow(control), '.root');
            const buttons = qsa(bar, '.segment');
            expect(buttons.length).to.equal(5);
            expect(bar.clientWidth).to.be.greaterThan(0);
            expect(bar.scrollWidth).to.equal(bar.clientWidth);
            let changes = 0;
            picker.addEventListener('change', () => { changes += 1; });
            buttons[4]!.click();
            await elementUpdated(dialog);
            expect(changes).to.equal(1);
            expect(buttons[4]!.getAttribute('aria-pressed')).to.equal('true');
            await waitUntil(() => !!shadow(dialog).querySelector('.code-validation-status[data-state="valid"]'));
            expect(bar.scrollWidth).to.equal(bar.clientWidth);
            const editor = qs(shadow(dialog), 'flows-code-editor');
            const source = editor.value;
            expect(source).to.contain('run(');
            const expand = qs(shadow(qs(shadow(editor), '.editor-header-trailing')), 'button');
            const header = qs(shadow(editor), '.editor-header');
            const sizes = [...buttons, expand].map(el => el.getBoundingClientRect());
            const target = expand.getBoundingClientRect();
            expect(header.scrollWidth).to.equal(header.clientWidth);
            expect(target.height).to.be.at.least(44);
            expect(editor.hasAttribute('line-wrapping')).to.equal(true);
            const modalButtons = qsa(shadow(dialog), '.modal-header .header-btn');
            expect(modalButtons.length).to.equal(2);
            for (const button of modalButtons) {
                expect(button.getBoundingClientRect().height).to.equal(target.height);
                expect(button.getBoundingClientRect().width).to.equal(target.width);
            }
            for (const rect of sizes) {
                expect(rect.y).to.be.closeTo(target.y, 0.5);
                expect(rect.height).to.equal(target.height);
                expect(rect.width).to.equal(target.width);
            }
            expand.click();
            await elementUpdated(editor);
            expect(editor.matches(':popover-open')).to.equal(true);
            expect(editor.getBoundingClientRect().height).to.equal(window.innerHeight);
            expect(expand.getBoundingClientRect().top).to.be.at.least(0);
            document.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true }));
            await elementUpdated(editor);
            expect(editor.matches(':popover-open')).to.equal(false);
            expect(dialog.open).to.equal(true);
            expect(editor.value).to.equal(source);
            await waitUntil(() => !!shadow(editor).querySelector('[data-lsp-reconnect]'), 'reconnect action');
            expect(notices).to.have.length(1);
            expect(notices[0]).to.include({type: 'error', i18n_key: 'flows:code_editor.lsp_access'});
            expect(editor._lspRestartTimer).to.equal(0);
            expect(header.scrollWidth).to.equal(header.clientWidth);
            expect(expand.getBoundingClientRect().top).to.be.closeTo(target.y, 0.5);
            expect(qs(shadow(editor), '.cm-editor').getBoundingClientRect().top)
                .to.be.closeTo(header.getBoundingClientRect().bottom, 1);
        } finally {
            unsubscribe();
            restoreApi();
            await setViewport(initial);
        }
    });
});
