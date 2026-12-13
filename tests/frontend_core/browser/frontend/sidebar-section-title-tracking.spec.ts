/**
 * Заголовок секции сайдбара консоли использует общий широкий трекинг.
 */

import { css } from 'lit';
import { fixture, fixtureCleanup, html, expect, waitUntil } from '../helpers/render.js';
import { resetPlatformState, bootstrapTestBus } from '../helpers/reset.js';
import { syncSupportResolveOp } from '@platform/lib/events/resources/sync-support.resource.js';
import { CoreEvents, getPlatformBus } from '@platform/lib/events/index.js';
import { setDefaultI18nNamespace } from '@platform/lib/utils/i18n-namespace.js';
import { executeServerCommand, setViewport } from '@web/test-runner-commands';
import { ensureTokensLoaded, type TestEl } from '../helpers/dom.js';
import { PlatformElement } from '@platform/lib/platform-element/index.js';
import { sidebarSectionStyles, sidebarStyles } from '@platform/lib/styles/shared/sidebar.styles.js';
import frontendEn from '../../../../core/i18n/translations/en/frontend.json' with { type: 'json' };
import '../../../../apps/frontend/ui/components/frontend-sidebar.js';

const SHOT = '/tmp/sidebar-section-title-tracking.png';

class SidebarSectionProbe extends PlatformElement {
    static override styles = [
        PlatformElement.styles,
        sidebarStyles,
        sidebarSectionStyles,
        css`:host { display: block; width: 280px; }`,
    ];

    override render() {
        return html`
            <div class="sidebar-section">
                <div class="sidebar-section-title">Workspace</div>
            </div>
            <div class="section">
                <div class="section-header">
                    <span class="section-title">Chats</span>
                    <div class="section-actions">
                        <button type="button" class="section-action-btn" aria-label="Add">+</button>
                    </div>
                </div>
            </div>
        `;
    }
}

if (customElements.get('sidebar-section-probe') === undefined) {
    customElements.define('sidebar-section-probe', SidebarSectionProbe);
}

function seedFrontend() {
    const bus = getPlatformBus();
    const previous = bus.getState().i18n.translations.en;
    bus.dispatch(
        CoreEvents.I18N_LOCALE_LOADED,
        { locale: 'en', bundle: { ...previous, frontend: frontendEn } },
        { source: 'system' },
    );
    bus.dispatch(
        CoreEvents.I18N_LOCALE_CHANGED,
        { locale: 'en', default_namespace: 'frontend' },
        { source: 'system' },
    );
}

describe('sidebar section title tracking', function () {
    this.timeout(20_000);

    beforeEach(async () => {
        resetPlatformState();
        setDefaultI18nNamespace('frontend');
        bootstrapTestBus({ factories: [syncSupportResolveOp] });
        seedFrontend();
        await ensureTokensLoaded();
        await setViewport({ width: 480, height: 800 });
        document.body.style.margin = '0';
        document.body.style.background = 'var(--bg-primary)';
    });

    afterEach(() => {
        fixtureCleanup();
    });

    it('секция консоли и общий заголовок стоят на общем трекинге', async () => {
        const stage = await fixture<TestEl>(html`
            <div style="padding:var(--space-6);">
                <span id="probe" style="display:none;font-size:var(--text-xs);letter-spacing:var(--tracking-wide);"></span>
                <sidebar-section-probe></sidebar-section-probe>
                <frontend-sidebar style="display:block;width:280px;"></frontend-sidebar>
            </div>
        `);
        seedFrontend();
        await waitUntil(() => {
            const sidebar = document.querySelector('frontend-sidebar');
            const title = sidebar instanceof HTMLElement ? sidebar.shadowRoot?.querySelector('.section-title') : null;
            return title instanceof HTMLElement && title.textContent === 'Documentation';
        }, 'sidebar section ready', { timeout: 4000 });

        const probe = document.querySelector('#probe');
        const shared = document.querySelector('sidebar-section-probe');
        const sharedTitle = shared instanceof HTMLElement ? shared.shadowRoot?.querySelector('.sidebar-section-title') : null;
        const chatTitle = shared instanceof HTMLElement ? shared.shadowRoot?.querySelector('.section-title') : null;
        const sidebar = document.querySelector('frontend-sidebar');
        const title = sidebar instanceof HTMLElement ? sidebar.shadowRoot?.querySelector('.section-title') : null;
        if (!(probe instanceof HTMLElement) || !(sharedTitle instanceof HTMLElement) || !(chatTitle instanceof HTMLElement) || !(title instanceof HTMLElement)) {
            throw new Error('sidebar section title required');
        }
        const probeSpacing = getComputedStyle(probe).letterSpacing;
        expect(getComputedStyle(sharedTitle).letterSpacing).to.equal(probeSpacing);
        expect(getComputedStyle(chatTitle).letterSpacing).to.equal(probeSpacing);
        expect(getComputedStyle(title).letterSpacing).to.equal(probeSpacing);

        if (!(shared instanceof HTMLElement)) throw new Error('sidebar probe required');
        const box = shared.getBoundingClientRect();
        await executeServerCommand('review-screenshot', {
            path: SHOT,
            x: box.x,
            y: box.y,
            width: box.width,
            height: box.height,
        });
        void stage;
        void sidebar;
    });
});
