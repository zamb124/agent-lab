/**
 * Smoke: flows-editor-header tiered actions + overflow menu.
 */

import { setViewport } from '@web/test-runner-commands';
import { fixture, fixtureCleanup, html, expect, elementUpdated, waitUntil } from '../helpers/render.js';
import { resetPlatformState, bootstrapTestBus } from '../helpers/reset.js';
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
import {q, qs, qsa, shadow, type TestEl} from '../helpers/dom.js';

const FACTORIES = [editorResource, flowsResource, flowUpdateOp, flowReloadFromBundleOp, branchRemoveOp];

describe('flows-editor-header flow settings entry', () => {
    beforeEach(() => {
        resetPlatformState();
    });

    afterEach(() => {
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
