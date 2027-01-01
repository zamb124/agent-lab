/**
 * Подписи биллинга используют общий широкий трекинг.
 */

import { fixture, fixtureCleanup, html, expect, waitUntil } from '../helpers/render.js';
import { resetPlatformState, bootstrapTestBus } from '../helpers/reset.js';
import { CoreEvents, getPlatformBus } from '@platform/lib/events/index.js';
import { setDefaultI18nNamespace } from '@platform/lib/utils/i18n-namespace.js';
import { platformWs } from '@platform/lib/events/effects/ws.effect.js';
import { executeServerCommand, sendKeys, setViewport } from '@web/test-runner-commands';
import billingRu from '../../../../core/i18n/translations/ru/billing.json' with { type: 'json' };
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
import '../../../../apps/frontend/ui/components/dashboard/dashboard-quick-actions.js';
import { ensureTokensLoaded, type TestEl } from '../helpers/dom.js';

const SHOT = '/tmp/billing-label-tracking.png';
const realRequest = platformWs.request;

function seedBilling(locale: 'en' | 'ru' = 'en') {
    const bus = getPlatformBus();
    const previous = bus.getState().i18n.translations[locale];
    bus.dispatch(
        CoreEvents.I18N_LOCALE_LOADED,
        { locale, bundle: { ...previous, billing: locale === 'en' ? billingEn : billingRu } },
        { source: 'system' },
    );
    bus.dispatch(
        CoreEvents.I18N_LOCALE_CHANGED,
        { locale, default_namespace: 'billing' },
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
    let permitted = true;

    beforeEach(async () => {
        permitted = true;
        resetPlatformState();
        setDefaultI18nNamespace('billing');
        platformWs.request = (opts) => {
            if (opts.type === 'frontend/billing/subscription_requested') {
                return Promise.resolve({
                    plan: 'basic',
                    can_topup: permitted,
                    can_change_plan: permitted,
                    balance: 1200,
                    available_balance: 950,
                    router_held: 250,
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
        await ensureTokensLoaded();
        await setViewport({ width: 1400, height: 900 });
        document.body.style.margin = '0';
        document.body.style.background = 'var(--bg-primary)';
    });

    afterEach(() => {
        delete document.documentElement.dataset.theme;
        document.documentElement.style.removeProperty('font-size');
        platformWs.request = realRequest;
        fixtureCleanup();
    });

    for (const decision of [true, false]) {
        it(`применяет разрешение на оплату в кабинете и на главной — ${decision}`, async () => {
            permitted = decision;
            const stage = await fixture<TestEl>(html`<platform-island>
                <frontend-billing-page></frontend-billing-page>
                <dashboard-quick-actions></dashboard-quick-actions>
            </platform-island>`);
            seedBilling();
            const billing = pageRoot().shadowRoot!;
            const dashboard = stage.querySelector('dashboard-quick-actions')!.shadowRoot!;
            await waitUntil(() => billing.textContent?.includes(billingEn.current_plan.router_held) === true);
            await waitUntil(() => dashboard.querySelectorAll('dashboard-quick-action-card').length === (decision ? 5 : 4));
            expect(Boolean(billing.querySelector('platform-button[slot="actions"]'))).to.equal(decision);
            expect(Boolean(billing.querySelector('.plan-row'))).to.equal(decision);
            const refresh = billing.querySelector<HTMLButtonElement>('.history-refresh')!;
            expect(getComputedStyle(refresh).borderRadius).to.equal('9999px');
            expect(refresh.offsetWidth).to.equal(refresh.offsetHeight);
        });
    }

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
            const title = root?.shadowRoot?.querySelector('page-header')?.getAttribute('title');
            return title === billingEn.frontend_console.page_title && text.includes(billingEn.history_table.date) && text.includes('Пополнение');
        }, 'billing ready', { timeout: 4000 });

        const probe = document.querySelector('#probe');
        const heading = pageRoot().shadowRoot?.querySelector('th');
        const label = pageRoot().shadowRoot?.querySelector('platform-metric-card')?.shadowRoot?.querySelector('.label');
        expect(label?.textContent?.trim()).to.equal(billingEn.current_plan.title);
        if (!(probe instanceof HTMLElement) || !(heading instanceof HTMLElement) || !(label instanceof HTMLElement)) {
            throw new Error('billing labels required');
        }
        const funds = pageRoot().shadowRoot?.querySelectorAll('platform-metric-card')[1];
        expect(funds?.shadowRoot?.textContent).to.contain(billingEn.current_plan.available);
        expect(funds?.shadowRoot?.textContent).to.contain('950');
        expect(funds?.textContent).to.contain(billingEn.current_plan.router_held);
        expect(funds?.textContent).to.contain('250');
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

    it('keeps charged fractions, exact zeros and missing amounts distinct in the ledger', async () => {
        const original = platformWs.request;
        platformWs.request = opts => opts.type !== 'frontend/billing/usage_requested' ? original(opts)
            : Promise.resolve({
                total_cost: '0.0000000000000123456789', total_calls: 2,
                by_resource: {
                    'llm:*': {calls: 1, cost: '0.0000000000000123456789'},
                    'stt:*': {calls: 1, cost: 0},
                    'tts:*': {calls: 0, cost: null},
                },
            });
        await fixture(html`<frontend-billing-page></frontend-billing-page>`);
        seedBilling('ru');
        const costs = () => [...pageRoot().shadowRoot!.querySelectorAll('tr td.num:last-child')]
            .map(cell => cell.textContent?.trim());
        await waitUntil(() => costs().length === 3);
        expect(costs()).to.deep.equal(['0,0000000000000123456789 ₽', '0 ₽', '—']);
    });

    it('shows the hold beside available funds on a narrow account page', async () => {
        await setViewport({ width: 390, height: 844 });
        document.documentElement.dataset.theme = 'light';
        seedBilling('ru');
        await fixture<TestEl>(html`
            <platform-island style="display:block;width:100%;height:844px;">
                <frontend-billing-page></frontend-billing-page>
            </platform-island>
        `);
        seedBilling('ru');
        await waitUntil(() => pageRoot().shadowRoot?.textContent?.includes(billingRu.current_plan.router_held) === true);
        const root = pageRoot();
        await executeServerCommand('review-screenshot', {
            path: '/tmp/billing-router-ru.png', x: 0, y: 0, width: 390, height: 844,
        });
        expect(root.scrollWidth).to.be.at.most(root.clientWidth);
        const funds = root.shadowRoot?.querySelectorAll('platform-metric-card')[1];
        expect(funds?.shadowRoot?.textContent).to.contain(billingRu.current_plan.available);
        expect(funds?.textContent).to.contain('250');
        await sendKeys({ press: 'Tab' });
        const topup = root.shadowRoot?.querySelector('platform-button[slot="actions"]');
        const action = topup?.shadowRoot?.querySelector('button');
        if (!action) throw new Error('Missing top-up action');
        expect(getComputedStyle(action).borderRadius).to.equal('9999px');
        expect(topup?.shadowRoot?.activeElement).to.equal(action);
        expect(root.shadowRoot?.activeElement).to.equal(topup);

        await setViewport({ width: 320, height: 844 });
        document.documentElement.dataset.theme = 'dark';
        document.documentElement.style.fontSize = '20px';
        await executeServerCommand('review-screenshot', {
            path: '/tmp/billing-router-zoom.png', x: 0, y: 0, width: 320, height: 844,
        });
        const cards = root.shadowRoot?.querySelectorAll('platform-metric-card');
        if (!cards || cards.length < 4) throw new Error('Subscription metrics missing');
        expect(cards.item(3).getBoundingClientRect().left).to.equal(cards.item(0).getBoundingClientRect().left);
        expect(cards.item(1).getBoundingClientRect().top).to.be.greaterThan(cards.item(0).getBoundingClientRect().top);
        expect(root.scrollWidth).to.be.at.most(root.clientWidth);
    });
});
