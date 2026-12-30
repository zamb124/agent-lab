/**
 * Ресурсы billing — подписка, usage, история транзакций, смена тарифа, пополнение баланса
 * (команды `frontend/billing/*`, REST-зеркало `apps/frontend/api/billing.py`).
 *
 * Состав:
 *   - billingSubscriptionLoadOp / billingUsageLoadOp / billingHistoryLoadOp: снимки, silent.
 *   - billingPlanChangeOp: успех показывает toast и перезапрашивает подписку.
 *   - billingTopupOp: успех показывает toast и уводит на `payment_url` провайдера.
 */

import { createAsyncOp } from '@platform/lib/events/index.js';
import { httpRequest } from '@platform/lib/events/http.js';
import { CoreEvents } from '@platform/lib/events/contract.js';
import { isPlainRecord } from '@platform/lib/events/payload.js';

const WS_TIMEOUT_MS = 8_000;

export const billingSubscriptionLoadOp = createAsyncOp({
    name: 'frontend/billing_subscription',
    silent: true,
    transport: 'ws',
    wsTimeoutMs: WS_TIMEOUT_MS,
    commandType: 'frontend/billing/subscription_requested',
    restMirror: { method: 'GET', path: '/frontend/api/billing/subscription' },
});

export const billingUsageLoadOp = createAsyncOp({
    name: 'frontend/billing_usage',
    silent: true,
    transport: 'ws',
    wsTimeoutMs: WS_TIMEOUT_MS,
    commandType: 'frontend/billing/usage_requested',
    restMirror: { method: 'GET', path: '/frontend/api/billing/usage' },
});

export const billingHistoryLoadOp = createAsyncOp({
    name: 'frontend/billing_history',
    silent: true,
    transport: 'ws',
    wsTimeoutMs: WS_TIMEOUT_MS,
    commandType: 'frontend/billing/payment_history_requested',
    restMirror: { method: 'GET', path: '/frontend/api/billing/history' },
});

export const billingPlanChangeOp = createAsyncOp({
    name: 'frontend/billing_plan_change',
    successToastKey: 'frontend:billing_page.toast_plan_changed',
    errorToastKey: 'frontend:billing_page.err_plan_change_failed',
    transport: 'ws',
    wsTimeoutMs: WS_TIMEOUT_MS,
    commandType: 'frontend/billing/plan_change_requested',
    restMirror: { method: 'PATCH', path: '/frontend/api/billing/plan' },
    onSuccess: (ctx) => {
        ctx.dispatch(billingSubscriptionLoadOp.events.REQUESTED, null, { source: 'local' });
    },
});

export const billingTopupQuoteOp = createAsyncOp({
    name: 'frontend/billing_topup_quote',
    silent: true,
    restMirror: { method: 'POST', path: '/frontend/api/billing/topup/quote' },
    request: ({ payload }) => httpRequest({
        method: 'POST', url: '/frontend/api/billing/topup/quote', body: payload,
    }),
});

export const billingTopupOp = createAsyncOp({
    name: 'frontend/billing_topup',
    silent: true,
    restMirror: { method: 'POST', path: '/frontend/api/billing/topup' },
    request: ({ payload }) => httpRequest({
        method: 'POST', url: '/frontend/api/billing/topup', body: payload,
    }),
    onSuccess: (ctx, result) => {
        if (isPlainRecord(result) && result.provider === 'invoice') {
            ctx.dispatch(billingHistoryLoadOp.events.REQUESTED, null, { source: 'local' });
            return;
        }
        ctx.dispatch(
            CoreEvents.UI_TOAST_SHOW,
            { i18n_key: 'frontend:topup_modal.toast_redirect' },
            { source: 'local' },
        );
        if (!isPlainRecord(result)) {
            throw new Error('billingTopupOp: payment_url required in result');
        }
        const paymentUrl = result.payment_url;
        if (typeof paymentUrl !== 'string' || paymentUrl === '') {
            throw new Error('billingTopupOp: payment_url required in result');
        }
        window.location.assign(paymentUrl);
    },
});

declare module '@platform/lib/events/factory-registry.js' {
    interface PlatformFactoryRegistry {
        'frontend/billing_subscription': typeof billingSubscriptionLoadOp;
        'frontend/billing_usage': typeof billingUsageLoadOp;
        'frontend/billing_history': typeof billingHistoryLoadOp;
        'frontend/billing_plan_change': typeof billingPlanChangeOp;
        'frontend/billing_topup_quote': typeof billingTopupQuoteOp;
        'frontend/billing_topup': typeof billingTopupOp;
    }
}
