import { COMPANY_PRICES_PATH, PRICE_REQUEST_TIMEOUT_MS } from '../../utils/company-prices.js';
import { CoreEvents } from '../contract.js';
import { COMPANIES_EVENTS } from '../reducers/companies.js';
import { createAsyncOp, type AsyncOpSlice } from '../factories/async-op.js';
import type { BillingQuotes } from '../wire/frontend.gen.js';

interface QuoteSlice extends AsyncOpSlice<BillingQuotes> {
    receivedAt: number;
}

const clearOn = new Set<string>([
    CoreEvents.AUTH_LOGOUT_REQUESTED, CoreEvents.AUTH_LOGGED_OUT, CoreEvents.AUTH_UNAUTHORIZED,
    CoreEvents.AUTH_ASSUMED_ANONYMOUS, CoreEvents.AUTH_COMPANY_SWITCHED, CoreEvents.AUTH_USER_LOADED,
    CoreEvents.AUTH_VALIDATED, CoreEvents.AUTH_LOGIN_SUCCEEDED, COMPANIES_EVENTS.CREATED,
    'frontend/billing_plan_change/succeeded',
    'frontend/admin_billing_rules_update/succeeded',
    'frontend/admin_billing_company_prices_update/succeeded',
    'frontend/admin_billing_prices_global_update/succeeded',
    'search/provider_update/succeeded',
    'search/provider_reset/succeeded',
    'voice/company_voice_providers_upsert/succeeded',
    'voice/company_voice_providers_remove/succeeded',
    'frontend/ai_provider_capability_put/succeeded',
    'frontend/ai_provider_capability_delete/succeeded',
]);

/** One authenticated projection per shell. No persistent or cross-company cache. */
export const billingQuotesOp = createAsyncOp<'frontend/billing/quotes_requested', QuoteSlice>({
    name: 'frontend/billing_quotes',
    silent: true,
    latestResultOnly: true,
    transport: 'ws',
    wsTimeoutMs: PRICE_REQUEST_TIMEOUT_MS,
    commandType: 'frontend/billing/quotes_requested',
    restMirror: { method: 'GET', path: COMPANY_PRICES_PATH },
    extraInitial: { receivedAt: 0 },
    extraReducer(state, event, events) {
        if (clearOn.has(event.type) || (
            (event.type === events.SUCCEEDED || event.type === events.FAILED)
            && !state.lastRequestId
        )) {
            return { busy: false, error: null, lastRequestId: null, lastRequest: null, lastResult: null, receivedAt: 0 };
        }
        if (event.type === events.REQUESTED) return { ...state, lastResult: null };
        if (event.type === events.SUCCEEDED || event.type === events.FAILED) {
            return { ...state, receivedAt: event.meta.ts };
        }
        return state;
    },
});

declare module '@platform/lib/events/factory-registry.js' {
    interface PlatformFactoryRegistry {
        'frontend/billing_quotes': typeof billingQuotesOp;
    }
}
