import { fixture, fixtureCleanup, html, expect, elementUpdated, waitUntil } from '../helpers/render.js';
import { resetPlatformState } from '../helpers/reset.js';
import { bootstrapFlowsEditor } from '../../helpers/flows-dataflow-fixtures.js';
import '../../../../apps/flows/ui/components/editor/flows-bottom-toolbar.js';
import { ensureTokensLoaded, qs, qsa, shadow, type TestEl } from '../helpers/dom.js';

describe('flows-bottom-toolbar data wires toggle', () => {
    beforeEach(() => resetPlatformState());
    afterEach(() => fixtureCleanup());

    it('fits the phone canvas and keeps secondary tools usable through the menu', async () => {
        await ensureTokensLoaded();
        const { getState } = bootstrapFlowsEditor();
        const wrap = await fixture<TestEl>(html`
            <div style="position:relative;container:workspace / inline-size;width:320px;height:460px">
                <flows-bottom-toolbar></flows-bottom-toolbar>
            </div>`);
        const bar = qs(wrap, 'flows-bottom-toolbar');
        const root = shadow(bar);
        await waitUntil(() => root.querySelector('.more') !== null);
        expect(bar.scrollWidth).to.be.at.most(bar.clientWidth);
        const more = qs(root, '.more');
        qs(shadow(more), 'button').click();
        await waitUntil(() => more.getAttribute('aria-expanded') === 'true');
        const wires = qs(root, '.tools platform-button:has(platform-icon[name="link"])');
        expect(wires.clientWidth).to.be.greaterThan(0);
        qs(shadow(wires), 'button').click();
        await waitUntil(() => more.getAttribute('aria-expanded') === 'false');
        expect(getState().flowsEditor.showDataWires).to.equal(true);
        wrap.style.width = '800px';
        await waitUntil(() => root.querySelector('.more') === null);
        expect(qsa(root, 'platform-button')).to.have.length(13);
    });

    it('toggles showDataWires in editor slice', async () => {
        const { getState } = bootstrapFlowsEditor();
        const el = await fixture<TestEl>(html`<flows-bottom-toolbar></flows-bottom-toolbar>`);
        await elementUpdated(el);

        const wiresBtn = qs(shadow(el), 'platform-button:has(platform-icon[name="link"])');
        expect(getState().flowsEditor.showDataWires).to.equal(false);

        wiresBtn.click();
        await elementUpdated(el);
        expect(getState().flowsEditor.showDataWires).to.equal(true);
    });
});
