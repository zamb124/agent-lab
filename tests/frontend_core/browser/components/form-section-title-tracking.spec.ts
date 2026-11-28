/**
 * Общий заголовок секции формы использует широкий трекинг.
 */

import { css } from 'lit';
import { fixture, fixtureCleanup, html, expect, waitUntil } from '../helpers/render.js';
import { resetPlatformState, bootstrapTestBus } from '../helpers/reset.js';
import { executeServerCommand, setViewport } from '@web/test-runner-commands';
import { ensureTokensLoaded, type TestEl } from '../helpers/dom.js';
import { PlatformElement } from '@platform/lib/platform-element/index.js';
import '@platform/lib/components/layout/platform-island.js';

const SHOT = '/tmp/form-section-title-tracking.png';

class FormSectionProbe extends PlatformElement {
    static override styles = [
        PlatformElement.styles,
        css`:host { display: block; }`,
    ];

    override render() {
        return html`
            <section class="form-section">
                <h3 class="form-section-title">Delivery</h3>
                <p class="form-item-description">Zones, hours and the minimum order.</p>
            </section>
        `;
    }
}

if (customElements.get('form-section-probe') === undefined) {
    customElements.define('form-section-probe', FormSectionProbe);
}

describe('form section title tracking', function () {
    this.timeout(20_000);

    beforeEach(async () => {
        resetPlatformState();
        bootstrapTestBus();
        await ensureTokensLoaded();
        await setViewport({ width: 800, height: 420 });
        document.body.style.margin = '0';
        document.body.style.background = 'var(--bg-primary)';
    });

    afterEach(() => {
        fixtureCleanup();
    });

    it('заголовок секции стоит на общем трекинге', async () => {
        const stage = await fixture<TestEl>(html`
            <div style="padding:var(--space-6);">
                <span id="probe" style="display:none;font-size:var(--text-xs);letter-spacing:var(--tracking-wide);"></span>
                <platform-island style="display:block;width:420px;">
                    <form-section-probe></form-section-probe>
                </platform-island>
            </div>
        `);
        await waitUntil(() => {
            const probe = document.querySelector('form-section-probe');
            const title = probe instanceof HTMLElement ? probe.shadowRoot?.querySelector('.form-section-title') : null;
            return title instanceof HTMLElement && title.textContent === 'Delivery';
        }, 'form section ready', { timeout: 4000 });

        const probe = document.querySelector('#probe');
        const host = document.querySelector('form-section-probe');
        const title = host instanceof HTMLElement ? host.shadowRoot?.querySelector('.form-section-title') : null;
        if (!(probe instanceof HTMLElement) || !(title instanceof HTMLElement)) {
            throw new Error('form section title required');
        }
        expect(getComputedStyle(title).letterSpacing).to.equal(getComputedStyle(probe).letterSpacing);

        const island = stage.querySelector('platform-island');
        if (!(island instanceof HTMLElement)) throw new Error('form island required');
        const box = island.getBoundingClientRect();
        await executeServerCommand('review-screenshot', {
            path: SHOT,
            x: box.x,
            y: box.y,
            width: box.width,
            height: box.height,
        });
    });
});
