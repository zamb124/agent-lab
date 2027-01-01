/**
 * Smoke: flows-editor-header tiered actions + overflow menu.
 */

import { executeServerCommand, setViewport } from '@web/test-runner-commands';
import { fixture, fixtureCleanup, html, expect, elementUpdated, waitUntil } from '../helpers/render.js';
import { resetPlatformState, bootstrapLocalizedTestBus, bootstrapTestBus } from '../helpers/reset.js';
import type { FlowsEditorHeader } from '../../../../apps/flows/ui/components/editor/flows-editor-header.js';
import { nodeDraftTools } from '../../../../apps/flows/ui/components/editor/flows-node-draft.js';
import { CoreEvents } from '@platform/lib/events/contract.js';
import { collectFactories } from '@platform/lib/events/factories/register.js';
import { registerFactory } from '@platform/lib/events/factory-registry.js';
import { editorResource } from '../../../../apps/flows/ui/events/resources/editor.resource.js';
import {
    flowsResource,
    flowUpdateOp,
    flowReloadFromBundleOp,
    branchRemoveOp,
} from '../../../../apps/flows/ui/events/resources/flows.resource.js';
import '../../../../apps/flows/ui/components/editor/flows-editor-header.js';
import { ensureTokensLoaded, loadStylesheet, q, qs, qsa, shadow, type TestEl } from '../helpers/dom.js';

const FACTORIES = [editorResource, flowsResource, flowUpdateOp, flowReloadFromBundleOp, branchRemoveOp];

describe('flows-editor-header flow settings entry', () => {
    beforeEach(() => {
        resetPlatformState();
    });

    const originalTheme = document.documentElement.dataset.theme;
    afterEach(() => {
        if (originalTheme === undefined) delete document.documentElement.dataset.theme;
        else document.documentElement.dataset.theme = originalTheme;
        qsa(document!, '.flows-editor-header-menu-portal').forEach((node) => node.remove());
        fixtureCleanup();
    });

    it('кнопка flow-settings вызывает openModal(flows.flow_edit)', async () => {
        for (const factory of FACTORIES) {
            registerFactory(factory);
        }
        const collected = collectFactories(FACTORIES);
        bootstrapTestBus({ slices: collected.slices, effects: [] });

        const el = await fixture<TestEl>(html`
            <flows-editor-header flow-id="flow-demo"></flows-editor-header>
        `);
        await elementUpdated(el);

        const btn = q(shadow(el), '[data-action="flow-settings"]');
        expect(btn).to.not.equal(null);

        let opened = null;
        el.openModal = (kind: string, props: Record<string, unknown>) => {
            opened = { kind, props };
        };

        (btn as TestEl).click();
        await elementUpdated(el);

        expect(opened).to.deep.equal({ kind: 'flows.flow_edit', props: { flowId: 'flow-demo' } });
    });

    for (const [width, theme] of [[320, 'light'], [390, 'dark'], [1280, 'light']] as const) {
        it(`сравнивает имя в шапке, сохраняет кнопки и возвращает черновик, ${width}px`, async () => {
            await bootstrapLocalizedTestBus('flows', { factories: FACTORIES });
            await ensureTokensLoaded();
            await loadStylesheet('/core/frontend/static/assets/css/reset.css');
            document.documentElement.dataset.theme = theme;
            await setViewport({ width, height: 760 });
            const host = await fixture<FlowsEditorHeader>(html`
                <flows-editor-header flow-id="agent" branch-id="base" data-resolved-theme=${theme}
                    style="position:fixed;inset:0 0 auto;background:var(--bg-primary)"></flows-editor-header>
            `);
            const editor = host.useOp('flows/editor');
            editor.setFlow({ branchId: 'base', flow: {
                flow_id: 'agent', name: 'Продажи', version: 'v1', entry: 'start',
                nodes: { start: { node_type: 'code', name: 'Start' } }, edges: [],
            } });
            editor.setName({ name: 'Отчёт за неделю' });
            await elementUpdated(host);
            await document.fonts.ready;
            const el = shadow(host);
            const call = nodeDraftTools(editor, () => ({ flowId: 'agent', branchId: 'base' }), key => host.t(key));
            const signal = new AbortController().signal;
            const target = { flow_id: 'agent', branch_id: 'base' };
            const input = { node_id: 'main', tool_call_id: 'read', name: 'flows_read_context', arguments: target };
            const result = await call(input, 'turn', signal);
            const revision = JSON.parse(result.output!).flow_revision;
            const pending = call({ ...input, tool_call_id: 'write', name: 'flows_patch_flow',
                arguments: { ...target, revision, patch: { name: 'Продажи за неделю' } } }, 'turn', signal);
            const review = qs(el, 'platform-draft-review');
            await waitUntil(() => !!q(shadow(review), 'ins'));
            const capture = async (step: string) => {
                await elementUpdated(host);
                await executeServerCommand('review-screenshot', {
                    path: `artifacts/review/graph-agent-${width}-${step}.png`, x: 0, y: 0, width,
                    height: Math.ceil(host.getBoundingClientRect().height),
                });
            };
            await capture('proposal');
            const left = qs(shadow(review), '[data-action=reject]').getBoundingClientRect();
            const apply = qs(shadow(review), '[data-action=apply]');
            const right = apply.getBoundingClientRect();
            expect(left.left).to.be.at.least(0);
            expect(left.right).to.be.at.most(right.left);
            expect(right.right).to.be.at.most(width);
            expect(review.scrollWidth).to.be.at.most(review.clientWidth + 1);
            expect(qs(shadow(review), 'del').textContent).to.equal('Отчёт за неделю');
            apply.click();
            expect((await pending).output).to.include('applied_to_draft');
            await capture('applied');
            const title = qs(el, '.title-group');
            const field = qs(el, '.flow-name-field[data-lara-change]');
            expect(title.scrollWidth).to.be.at.most(title.clientWidth + 1);
            expect(field.getBoundingClientRect().width).to.be.at.least(85);
            const undo = qs(el, '.draft-feedback platform-button');
            expect(qs(shadow(undo), 'button').getBoundingClientRect().width).to.be.at.least(32);
            expect(undo.getBoundingClientRect().right).to.be.at.most(width);
            undo.click();
            await elementUpdated(host);
            expect(editor.state.flowConfig?.name).to.equal('Отчёт за неделю');
            expect(editor.state.isDirty).to.equal(true);
            expect(q(el, '[data-lara-change], .draft-feedback')).to.equal(null);
        });
    }

    it('desktop header renders overflow anchor and inline branches slot', async () => {
        for (const factory of FACTORIES) {
            registerFactory(factory);
        }
        const collected = collectFactories(FACTORIES);
        bootstrapTestBus({ slices: collected.slices, effects: [] });

        await setViewport({ width: 1440, height: 900 });
        const el = await fixture<TestEl>(html`
            <flows-editor-header flow-id="flow-demo" branch-id="base"></flows-editor-header>
        `);
        await elementUpdated(el);

        const actions = q(shadow(el), '.header-actions');
        expect(actions).to.not.equal(null);

        const overflowAnchor = q(shadow(el), '.overflow-anchor');
        expect(overflowAnchor).to.not.equal(null);

        const branchesSlot = q(shadow(el), '.branches-slot platform-segmented-control');
        expect(branchesSlot).to.not.equal(null);

        const branchesScroll = q(shadow(el), '.branches-slot .branches-scroll');
        const branchesAdd = q(shadow(el), '.branches-slot .branches-add');
        expect(branchesScroll).to.not.equal(null);
        expect(branchesAdd).to.not.equal(null);
        expect(branchesScroll!.contains(branchesSlot)).to.equal(true);

        await setViewport({ width: 820, height: 1024 });
        await waitUntil(() => q(shadow(el), '.chrome-row-branches platform-segmented-control') !== null);
        const title = qs(shadow(el), '.title-group');
        expect(title.scrollWidth).to.be.at.most(title.clientWidth + 1);
        expect(q(shadow(el), '.title-group .status-badge')).to.exist;
        await setViewport({ width: 320, height: 680 });
        expect(title.scrollWidth).to.be.at.most(title.clientWidth + 1);
        expect(qs(shadow(el), '.row-center').clientHeight).to.be.at.most(56);
        await setViewport({ width: 1440, height: 900 });
        await waitUntil(() => q(shadow(el), '.branches-slot platform-segmented-control') !== null);
    });

    it('overflow anchor не поднимает глобальный z-index без открытого меню', async () => {
        for (const factory of FACTORIES) {
            registerFactory(factory);
        }
        const collected = collectFactories(FACTORIES);
        bootstrapTestBus({ slices: collected.slices, effects: [] });

        const el = await fixture<TestEl>(html`
            <flows-editor-header flow-id="flow-demo" branch-id="base"></flows-editor-header>
        `);
        await elementUpdated(el);

        const overflowAnchor = qs(shadow(el), '.overflow-anchor');
        expect(overflowAnchor).to.not.equal(null);
        expect(overflowAnchor!.hasAttribute('data-open')).to.equal(false);
        expect(window.getComputedStyle(overflowAnchor).zIndex).to.equal('auto')!;
    });

    it('overflow menu закрывается при UI_MODAL_OPEN', async () => {
        for (const factory of FACTORIES) {
            registerFactory(factory);
        }
        const collected = collectFactories(FACTORIES);
        const bus = bootstrapTestBus({ slices: collected.slices, effects: [] });

        const el = await fixture<TestEl>(html`
            <flows-editor-header flow-id="flow-demo" branch-id="base"></flows-editor-header>
        `);
        el._overflowOpen = true;
        await elementUpdated(el);

        bus.dispatch(CoreEvents.UI_MODAL_OPEN, { kind: 'flows.flow_edit', props: { flowId: 'flow-demo' } });
        await elementUpdated(el);

        expect(el._overflowOpen).to.equal(false);
        expect(q(shadow(el), '.flows-editor-header-menu-portal')).to.equal(null);
    });

    it('mobile overflow menu uses block ghost buttons at 390px', async () => {
        await setViewport({ width: 390, height: 844 });
        for (const factory of FACTORIES) {
            registerFactory(factory);
        }
        const collected = collectFactories(FACTORIES);
        bootstrapTestBus({ slices: collected.slices, effects: [] });

        const el = await fixture<TestEl>(html`
            <flows-editor-header flow-id="flow-demo" branch-id="base"></flows-editor-header>
        `);
        el._overflowOpen = true;
        await elementUpdated(el);

        const flyout = q(shadow(el), '.flows-editor-header-menu-portal');
        expect(flyout).to.not.equal(null);

        const menuButtons = qsa(flyout!, 'platform-button[block]');
        expect(menuButtons.length).to.be.greaterThan(1);

        const employeeBtn = menuButtons[0];
        const settingsBtn = menuButtons[1];
        expect(q(shadow(settingsBtn!), 'button.ghost')).to.not.equal(null);

        let opened = null;
        el.openModal = (kind: string, props: Record<string, unknown>) => {
            opened = { kind, props };
        };

        (employeeBtn as TestEl).click();
        await elementUpdated(el);
        expect(opened).to.deep.equal({ kind: 'flows.employee_settings', props: { flowId: 'flow-demo' } });
        expect(el._overflowOpen).to.equal(false);

        el._overflowOpen = true;
        await elementUpdated(el);
        const flyoutAgain = q(shadow(el), '.flows-editor-header-menu-portal');
        expect(flyoutAgain).to.not.equal(null);
        const settingsBtnAgain = qsa(flyoutAgain!, 'platform-button[block]')[1];
        opened = null;
        (settingsBtnAgain as TestEl).click();
        await elementUpdated(el);

        expect(opened).to.deep.equal({ kind: 'flows.flow_edit', props: { flowId: 'flow-demo' } });
        expect(el._overflowOpen).to.equal(false);
    });

    it('overflow menu exposes guest preview share action', async () => {
        for (const factory of FACTORIES) {
            registerFactory(factory);
        }
        const collected = collectFactories(FACTORIES);
        bootstrapTestBus({ slices: collected.slices, effects: [] });

        const el = await fixture<TestEl>(html`
            <flows-editor-header flow-id="flow-demo" branch-id="base"></flows-editor-header>
        `);
        el._overflowOpen = true;
        await elementUpdated(el);

        const flyout = q(shadow(el), '.flows-editor-header-menu-portal');
        expect(flyout).to.not.equal(null);

        let opened = null;
        el.openModal = (kind: string, props: Record<string, unknown>) => {
            opened = { kind, props };
        };

        qs(flyout!, 'platform-button:has(platform-icon[name="share"])').click();
        await elementUpdated(el);

        expect(opened).to.deep.equal({
            kind: 'flows.preview_share',
            props: { flowId: 'flow-demo', branchId: 'default' },
        });
        expect(el._overflowOpen).to.equal(false);
    });

    it('overflow menu exposes API console action', async () => {
        for (const factory of FACTORIES) {
            registerFactory(factory);
        }
        const collected = collectFactories(FACTORIES);
        bootstrapTestBus({ slices: collected.slices, effects: [] });

        const el = await fixture<TestEl>(html`
            <flows-editor-header flow-id="flow-demo" branch-id="base"></flows-editor-header>
        `);
        el._overflowOpen = true;
        await elementUpdated(el);

        const flyout = q(shadow(el), '.flows-editor-header-menu-portal');
        expect(flyout).to.not.equal(null);

        let opened = null;
        el.openModal = (kind: string, props: Record<string, unknown>) => {
            opened = { kind, props };
        };

        qs(flyout!, 'platform-button:has(platform-icon[name="api"])').click();
        await elementUpdated(el);

        expect(opened).to.deep.equal({
            kind: 'flows.api_console',
            props: { flowId: 'flow-demo', branchId: 'base' },
        });
    });
});
