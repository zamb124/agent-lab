/**
 * Подписи биллинга используют общий широкий трекинг.
 */

import { fixture, fixtureCleanup, html, expect, waitUntil } from '../helpers/render.js';
import { resetPlatformState, bootstrapTestBus } from '../helpers/reset.js';
import { CoreEvents, getPlatformBus } from '@platform/lib/events/index.js';
import { setDefaultI18nNamespace } from '@platform/lib/utils/i18n-namespace.js';
import { platformWs } from '@platform/lib/events/effects/ws.effect.js';
import { executeServerCommand, setViewport } from '@web/test-runner-commands';
import billingEn from '../../../../core/i18n/translations/en/billing.json' with { type: 'json' };
import {
    billingSubscriptionLoadOp,
    billingUsageLoadOp,
    billingHistoryLoadOp,
    billingPlanChangeOp,
} from '../../../../apps/frontend/ui/events/resources/billing.resource.js';
import '@platform/lib/components/layout/platform-island.js';
import '@platform/lib/components/layout/page-header.js';
import '../../../../apps/frontend/ui/pages/billing/billing-page.js';
import { type TestEl } from '../helpers/dom.js';

const TOKENS_HREF = '/core/frontend/static/assets/css/tokens.css';
const SHOT = '/tmp/billing-label-tracking.png';
const realRequest = platformWs.request;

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

function seedBilling() {
    const bus = getPlatformBus();
    const previous = bus.getState().i18n.translations.en;
    bus.dispatch(
        CoreEvents.I18N_LOCALE_LOADED,
        { locale: 'en', bundle: { ...previous, billing: billingEn } },
        { source: 'system' },
    );
    bus.dispatch(
        CoreEvents.I18N_LOCALE_CHANGED,
        { locale: 'en', default_namespace: 'billing' },
        { source: 'system' },
    );
}

function pageRoot(): HTMLElement {
    const page = document.querySelector('frontend-billing-page');
    if (!(page instanceof HTMLElement) || page.shadowRoot === null) {
        throw new Error('billing page required');
    }
    return page;
}

describe('billing label tracking', function () {
    this.timeout(20_000);

    beforeEach(async () => {
        resetPlatformState();
        setDefaultI18nNamespace('billing');
        platformWs.request = (opts) => {
            if (opts.type === 'frontend/billing/subscription_requested') {
                return Promise.resolve({
                    plan: 'basic',
                    balance: 1200,
                    monthly_budget: 5000,
                    current_month_spent: 800,
                    billing_period_start: '2026-11-01',
                });
            }
            if (opts.type === 'frontend/billing/usage_requested') {
                return Promise.resolve(null);
            }
            if (opts.type === 'frontend/billing/payment_history_requested') {
                return Promise.resolve({
                    items: [{
                        created_at: '2026-11-20T12:00:00.000Z',
                        amount: 1500,
                        status: 'success',
                        payment_provider: 'tinkoff',
                        metadata: { note: 'Пополнение' },
                    }],
                });
            }
            return Promise.resolve({});
        };
        bootstrapTestBus({
            factories: [
                billingSubscriptionLoadOp,
                billingUsageLoadOp,
                billingHistoryLoadOp,
                billingPlanChangeOp,
            ],
        });
        seedBilling();
        await loadTokens();
        await setViewport({ width: 1400, height: 900 });
        document.body.style.margin = '0';
        document.body.style.background = 'var(--bg-primary)';
    });

    afterEach(() => {
        platformWs.request = realRequest;
        fixtureCleanup();
    });

    it('подписи плана и таблицы стоят на общем трекинге', async () => {
        const stage = await fixture<TestEl>(html`
            <div style="padding:var(--space-6);">
                <span id="probe" style="display:none;font-size:var(--text-xs);letter-spacing:var(--tracking-wide);"></span>
                <platform-island style="display:block;width:1040px;height:640px;">
                    <frontend-billing-page></frontend-billing-page>
                </platform-island>
            </div>
        `);
        seedBilling();
        await waitUntil(() => {
            const root = document.querySelector('frontend-billing-page');
            const text = root instanceof HTMLElement ? root.shadowRoot?.textContent ?? '' : '';
            return text.includes('Billing') && text.includes('Date') && text.includes('Пополнение');
        }, 'billing ready', { timeout: 4000 });

        const probe = document.querySelector('#probe');
        const heading = pageRoot().shadowRoot?.querySelector('th');
        const label = pageRoot().shadowRoot?.querySelector('.stat-label');
        if (!(probe instanceof HTMLElement) || !(heading instanceof HTMLElement) || !(label instanceof HTMLElement)) {
            throw new Error('billing labels required');
        }
        const tracking = getComputedStyle(probe).letterSpacing;
        expect(getComputedStyle(heading).letterSpacing).to.equal(tracking);
        expect(getComputedStyle(label).letterSpacing).to.equal(tracking);

        const box = stage.getBoundingClientRect();
        await executeServerCommand('review-screenshot', {
            path: SHOT,
            x: box.x,
            y: box.y,
            width: box.width,
            height: Math.min(box.height, 700),
        });
    });
});
