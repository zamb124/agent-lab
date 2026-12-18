/**
 * Flows chrome density contract — shared control heights on editor/evaluation surfaces.
 */

import { setViewport } from '@web/test-runner-commands';
import { PLATFORM_LARA_TOGGLE_EVENT } from '@platform/lib/flow-ui/shell/preferences.js';
import flowsRu from '../../../../core/i18n/translations/ru/flows.json' with { type: 'json' };
import { fixture, fixtureCleanup, html, expect, elementUpdated, nextFrame } from '../helpers/render.js';
import { resetPlatformState, bootstrapTestBus } from '../helpers/reset.js';
import { CoreEvents, collectFactories, getPlatformBus } from '@platform/lib/events/index.js';
import { registerFactory } from '@platform/lib/events/factory-registry.js';
import { editorResource } from '../../../../apps/flows/ui/events/resources/editor.resource.js';
import {
    flowsResource,
    flowUpdateOp,
    flowReloadFromBundleOp,
    branchRemoveOp,
} from '../../../../apps/flows/ui/events/resources/flows.resource.js';
import '../../../../apps/flows/ui/components/editor/flows-editor-header.js';
import '../../../../apps/flows/ui/components/interface-editor/flows-interface-toolbar.js';
import { interfaceEditorSlice } from '../../../../apps/flows/ui/events/resources/interface-editor.resource.js';
import '../../../../apps/flows/ui/components/evaluation/flows-evaluation-run-toolbar.js';
import {ensureTokensLoaded, q, qs, qsa, shadow, type TestEl} from '../helpers/dom.js';

const FACTORIES = [editorResource, flowsResource, flowUpdateOp, flowReloadFromBundleOp, branchRemoveOp, interfaceEditorSlice];

function buttonHeight(platformButton: TestEl) {
    return qs(shadow(platformButton), 'button').getBoundingClientRect().height;
}

describe('flows chrome height canon', () => {
    beforeEach(() => {
        resetPlatformState();
    });

    afterEach(() => {
        fixtureCleanup();
    });

    it('editor header icon-only buttons stay within chrome tier (28–32px)', async () => {
        for (const factory of FACTORIES) {
            registerFactory(factory);
        }
        const collected = collectFactories(FACTORIES);
        bootstrapTestBus({ slices: collected.slices, effects: [] });

        const el = await fixture<TestEl>(html`
            <flows-editor-header flow-id="flow-demo" branch-id="base"></flows-editor-header>
        `);
        await elementUpdated(el);

        const iconButtons = [...qsa(shadow(el), 'platform-button[icon-only]')];
        expect(iconButtons.length).to.be.greaterThan(0);

        for (const btn of iconButtons) {
            const height = buttonHeight(btn);
            expect(height).to.be.at.least(27);
            expect(height).to.be.at.most(33);
        }

        const heights = iconButtons.map((btn) => buttonHeight(btn));
        const delta = Math.max(...heights) - Math.min(...heights);
        expect(delta).to.be.at.most(4);
    });

    it('editor header stack height stays within desktop chrome rhythm (≤64px)', async () => {
        for (const factory of FACTORIES) {
            registerFactory(factory);
        }
        const collected = collectFactories(FACTORIES);
        bootstrapTestBus({ slices: collected.slices, effects: [] });

        const wrap = await fixture<TestEl>(html`
            <div style="width: 1440px;">
                <flows-editor-header flow-id="flow-demo" branch-id="base"></flows-editor-header>
            </div>
        `);
        await elementUpdated(wrap);

        const el = qs(wrap!, 'flows-editor-header');
        const height = el.getBoundingClientRect().height;
        expect(height).to.be.at.most(64);

        const branches = q(shadow(el), '.branches-slot platform-segmented-control');
        expect(branches).to.not.equal(null);
        expect(qsa(shadow(el), '.status-badge').length).to.equal(1);
        expect(qsa(shadow(el), '[data-action="publish"]').length).to.equal(1);
    });

    it('unified chrome with interface tools stays one bar (≤64px) without a second publish', async () => {
        for (const factory of FACTORIES) {
            registerFactory(factory);
        }
        const collected = collectFactories(FACTORIES);
        bootstrapTestBus({ slices: collected.slices, effects: [] });
        getPlatformBus().dispatch('flows/editor/workspace_set', { workspace: 'interface' });

        const wrap = await fixture<TestEl>(html`
            <div style="width: 1440px;">
                <flows-editor-header flow-id="flow-demo" branch-id="base">
                    <flows-interface-toolbar slot="workspace-tools"></flows-interface-toolbar>
                </flows-editor-header>
            </div>
        `);
        await elementUpdated(wrap);
        await nextFrame();

        const el = qs(wrap!, 'flows-editor-header');
        expect(el.getBoundingClientRect().height).to.be.at.most(64);
        expect(qsa(shadow(el), '.status-badge').length).to.equal(1);
        expect(qsa(shadow(el), '[data-action="publish"]').length).to.equal(1);
        const toolbar = qs(el, 'flows-interface-toolbar');
        expect(q(shadow(toolbar), '.status')).to.equal(null);
        expect(qsa(el!, '[data-action="publish"]').length + qsa(shadow(el), '[data-action="publish"]').length).to.equal(1);
    });

    for (const width of [1440, 390, 320]) {
        it(`opens only the platform Lara assistant in the interface editor at ${width}px`, async () => {
            await setViewport({ width, height: 844 });
            await ensureTokensLoaded();
            const bus = bootstrapTestBus({ factories: FACTORIES });
            const locale = bus.getState().i18n.locale;
            bus.dispatch(CoreEvents.I18N_LOCALE_LOADED, { locale, bundle: { flows: flowsRu } }, { source: 'system' });
            bus.dispatch(CoreEvents.I18N_LOCALE_CHANGED, { locale, default_namespace: 'flows' }, { source: 'system' });
            bus.dispatch('flows/editor/workspace_set', { workspace: 'interface' });

            const header = await fixture<TestEl>(html`
                <flows-editor-header flow-id="flow-demo" branch-id="base">
                    <flows-interface-toolbar slot="workspace-tools" .needsSave=${true}></flows-interface-toolbar>
                </flows-editor-header>
            `);
            await nextFrame();
            const toolbar = shadow(qs(header, 'flows-interface-toolbar'));
            expect(qsa(toolbar, 'platform-icon[name="sparkle"], platform-icon[name="ai"], platform-field').length).to.equal(0);
            const templates = qs(toolbar, `platform-button[aria-label="${header.t('interface_editor.templates', null, 'flows')}"]`);
            expect(templates.getBoundingClientRect().right).to.be.at.most(width);

            const root = shadow(header);
            const mobile = width < 768;
            if (mobile) {
                qs(root, '.overflow-btn-wrap platform-button').click();
                await elementUpdated(header);
            }
            const lara = mobile
                ? qsa(root, '.flows-editor-header-menu-portal platform-button').find(button => button.textContent?.trim() === header.t('editor_header.menu_lara'))
                : qs(root, `platform-button[aria-label="${header.t('editor_header.lara')}"]`);
            if (!lara) throw new Error('Lara missing from the editor header');
            const requests: unknown[] = [];
            const record = (event: Event) => {
                if (event instanceof CustomEvent) requests.push(event.detail);
            };
            window.addEventListener(PLATFORM_LARA_TOGGLE_EVENT, record);
            try {
                qs(shadow(lara), 'button').click();
                expect(requests).to.deep.equal([{ open: true }]);
            } finally {
                window.removeEventListener(PLATFORM_LARA_TOGGLE_EVENT, record);
            }
        });
    }

    it('evaluation toolbar follows the shared control height', async () => {
        await ensureTokensLoaded();
        bootstrapTestBus();

        const el = await fixture<TestEl>(html`
            <div>
                <flows-evaluation-run-toolbar
                    branch-id="base"
                    .selectedSuite=${{ suite_id: 's1', name: 'Suite' }}
                    .selectedCase=${{ case_id: 'c1', name: 'Case' }}
                    .caseTemplates=${[]}
                    run-scope="suite"
                    trials="1"
                    max-concurrency="1"
                ></flows-evaluation-run-toolbar>
            </div>
        `);
        await nextFrame();

        const toolbar = qs(shadow(qs(el!, 'flows-evaluation-run-toolbar')), '.toolbar-shell');
        expect(toolbar).to.not.equal(null);

        const styles = getComputedStyle(toolbar)!;
        const height = styles.getPropertyValue('--control-height').trim();
        expect(height).to.equal('44px');
        expect(styles.minHeight).to.equal(height);
    });

    it('flow editor page registers the interface editor custom element', async function () {
        this.timeout(15_000);
        const { FlowEditorPage } = await import('../../../../apps/flows/ui/pages/flow-editor-page.js');
        expect(FlowEditorPage).to.be.a('function');
        expect(customElements.get('flows-interface-editor')).to.not.equal(undefined);
        expect(customElements.get('flow-editor-page')).to.not.equal(undefined);
    });
});
