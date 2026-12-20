/**
 * flow-card: cover gradient uses platform tokens, action chrome on platform-button.
 */

import { fixture, fixtureCleanup, html, expect, elementUpdated } from '../helpers/render.js';
import { resetPlatformState, bootstrapTestBus } from '../helpers/reset.js';
import '@platform/lib/components/platform-button.js';
import '../../../../apps/flows/ui/components/flow-card.js';
import { ensureTokensLoaded, q, qs, qsa, shadow, type TestEl } from '../helpers/dom.js';

describe('flow-card design tokens', () => {
    beforeEach(() => {
        resetPlatformState();
        bootstrapTestBus({ slices: {}, effects: [] });
    });

    afterEach(() => {
        fixtureCleanup();
    });

    it('avatar background uses --flows-cover-gradient token var', async () => {
        const el = await fixture<TestEl>(html`
            <flow-card .flow=${{
                flow_id: 'demo_flow',
                name: 'Demo Flow',
                branches: {},
            }}></flow-card>
        `);
        await elementUpdated(el);

        const avatar = q(shadow(el), '.catalog-cover');
        expect(avatar).to.not.equal(null);
        expect(avatar!.textContent?.trim()).to.equal('DF');
        const background = avatar!.style.background;
        expect(background).to.include('var(--flows-cover-gradient-');
        expect(background).to.not.include('#');
    });

    it('centres the complete avatar inside the collapsed chat button', async () => {
        await ensureTokensLoaded();
        const el = await fixture<TestEl>(html`
            <flow-card collapsed style="width:56px"
                .flow=${{ flow_id: 'demo_flow', name: 'Demo Flow', branches: {} }}></flow-card>
        `);
        const header = qs(shadow(el), '.flow-header');
        const button = qs(shadow(header), 'button').getBoundingClientRect();
        const avatar = qs(header, '.catalog-cover').getBoundingClientRect();
        expect(avatar.width).to.be.greaterThan(0);
        expect(avatar.left).to.be.at.least(button.left);
        expect(avatar.right).to.be.at.most(button.right);
        expect(avatar.left - button.left).to.be.closeTo(button.right - avatar.right, 1);
        expect(header.getAttribute('aria-label')).to.include('Demo Flow');
    });

    it('flow actions render platform-button', async () => {
        const el = await fixture<TestEl>(html`
            <flow-card
                expanded
                .flow=${{
                    flow_id: 'demo_flow',
                    name: 'Demo Flow',
                    branches: { main: { name: 'Main' } },
                }}
            ></flow-card>
        `);
        await elementUpdated(el);

        const buttons = qsa(shadow(el), '.flow-actions platform-button');
        expect(buttons.length).to.equal(3);
    });
});
