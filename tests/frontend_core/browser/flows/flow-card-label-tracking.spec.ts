/**
 * Подпись веток на карточке flow использует общий широкий трекинг.
 */

import { fixture, fixtureCleanup, html, expect, waitUntil } from '../helpers/render.js';
import { resetPlatformState, bootstrapTestBus } from '../helpers/reset.js';
import { CoreEvents, getPlatformBus } from '@platform/lib/events/index.js';
import { setDefaultI18nNamespace } from '@platform/lib/utils/i18n-namespace.js';
import { executeServerCommand, setViewport } from '@web/test-runner-commands';
import flowsEn from '../../../../core/i18n/translations/en/flows.json' with { type: 'json' };
import '@platform/lib/components/layout/platform-island.js';
import '../../../../apps/flows/ui/components/flow-card.js';
import { type TestEl } from '../helpers/dom.js';

const TOKENS_HREF = '/core/frontend/static/assets/css/tokens.css';
const SHOT = '/tmp/flow-card-label-tracking.png';

function loadTokens() {
    return new Promise<void>((resolve, reject) => {
        const existing = document.querySelector(`link[rel="stylesheet"][href="${TOKENS_HREF}"]`);
        if (existing) {
            resolve();
            return;
        }
        const link = document.createElement('link');
        link.rel = 'stylesheet';
        link.href = TOKENS_HREF;
        link.onload = () => resolve();
        link.onerror = () => reject(new Error(`tokens.css: ${TOKENS_HREF}`));
        document.head.appendChild(link);
    });
}

function seedFlows() {
    const bus = getPlatformBus();
    const previous = bus.getState().i18n.translations.en;
    bus.dispatch(
        CoreEvents.I18N_LOCALE_LOADED,
        { locale: 'en', bundle: { ...previous, flows: flowsEn } },
        { source: 'system' },
    );
    bus.dispatch(
        CoreEvents.I18N_LOCALE_CHANGED,
        { locale: 'en', default_namespace: 'flows' },
        { source: 'system' },
    );
}

describe('flow card label tracking', function () {
    this.timeout(20_000);

    beforeEach(async () => {
        resetPlatformState();
        setDefaultI18nNamespace('flows');
        bootstrapTestBus();
        seedFlows();
        await loadTokens();
        await setViewport({ width: 900, height: 700 });
        document.body.style.margin = '0';
        document.body.style.background = 'var(--bg-primary)';
    });

    afterEach(() => {
        fixtureCleanup();
    });

    it('подпись веток стоит на общем трекинге', async () => {
        const stage = await fixture<TestEl>(html`
            <div style="padding:var(--space-6);">
                <span id="probe" style="display:none;font-size:var(--text-xs);letter-spacing:var(--tracking-wide);"></span>
                <platform-island style="display:block;width:420px;">
                    <flow-card
                        expanded
                        .flow=${{
                            flow_id: 'support_desk',
                            name: 'Support desk',
                            branches: {
                                main: { name: 'Основная', description: 'Ответы клиентам' },
                            },
                        }}
                    ></flow-card>
                </platform-island>
            </div>
        `);
        seedFlows();
        await waitUntil(() => {
            const card = document.querySelector('flow-card');
            if (!(card instanceof HTMLElement) || card.shadowRoot === null) return false;
            const branch = card.shadowRoot.querySelector('branch-item');
            const branchText = branch instanceof HTMLElement ? branch.shadowRoot?.textContent ?? '' : '';
            const text = card.shadowRoot.textContent ?? '';
            return text.includes('Branches') && text.includes('Support desk') && branchText.includes('Основная');
        }, 'flow card ready', { timeout: 4000 });

        const probe = document.querySelector('#probe');
        const card = document.querySelector('flow-card');
        const title = card instanceof HTMLElement ? card.shadowRoot?.querySelector('.branches-title') : null;
        if (!(probe instanceof HTMLElement) || !(title instanceof HTMLElement)) {
            throw new Error('flow card branches title required');
        }
        expect(getComputedStyle(title).letterSpacing).to.equal(getComputedStyle(probe).letterSpacing);

        const island = stage.querySelector('platform-island');
        if (!(island instanceof HTMLElement)) throw new Error('flow card island required');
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
