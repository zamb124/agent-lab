import { httpRequest } from '../events/http.js';
import { isPlainRecord } from '../events/payload.js';
import type { AuthState } from '../events/reducers/auth.js';
import type { BillingQuotes, BillingRate, PriceKey } from '../events/wire/frontend.gen.js';
import { accountCompanyId, profileUserId } from './account-profile.js';

export const COMPANY_PRICES_PATH = '/frontend/api/billing/quotes';
export const PRICE_REFRESH_MS = 30_000;
export const PRICE_REQUEST_TIMEOUT_MS = 8_000;

export function companyQuotes(auth: AuthState, quotes: BillingQuotes | null | undefined): BillingQuotes | null {
    if (auth.status !== 'authenticated' || !quotes?.company_id || !quotes.user_id
        || quotes.company_id !== accountCompanyId(auth) || quotes.user_id !== profileUserId(auth)) return null;
    return quotes;
}

/** The list preview and the selected draft must use the same company rate, including explicit zeroes. */
export function providerRate(quotes: BillingQuotes, action: string, provider: string, model = ''): BillingRate | undefined {
    if (!Object.hasOwn(quotes.provider_options, provider)) return undefined;
    if (action === 'rerank') {
        if (!model) return undefined;
        const choices = quotes.rerank_models[provider];
        if (choices && Object.hasOwn(choices, model)) return choices[model];
    }
    return quotes.provider_options[provider]?.find(row => row.key === action);
}

export function providerBadge(
    snapshot: BillingQuotes | null, action: string, provider: string, locale: string,
    translate: (key: string) => string, model?: string, external = false,
) {
    if (!snapshot) return undefined;
    const perModel = action === 'rerank' && !model && Object.hasOwn(snapshot.rerank_models, provider);
    const rate = external ? undefined : providerRate(snapshot, action, provider, model ?? '*');
    const state = external ? 'external' : perModel ? 'per_model' : rate?.state ?? 'unavailable';
    const label = translate(`price.state.${state}`);
    const hint = !perModel && rate?.amount != null
        ? `${formatBillingRub(rate.amount, locale)} ${translate(`price.unit.${action}`)}` : label;
    const tone = state === 'free' ? 'success' : state === 'paid' ? 'accent' : 'neutral';
    return { label, hint, tone };
}

export function formatBillingRub(value: string, locale: string): string {
    const number = new Intl.NumberFormat(locale, {
        minimumFractionDigits: Number(value) > 0 ? 2 : 0, maximumFractionDigits: 20,
    });
    return `${number.format(Number(value))} ₽`;
}

/** Only the scoped model prices cross into the standalone chat. No account data is persisted. */
export function readModelPrices(body: unknown, companyId: string, userId: string) {
    if (!companyId || !userId || !isPlainRecord(body) || body.company_id !== companyId
        || body.user_id !== userId || body.currency !== 'RUB' || !Array.isArray(body.rates)
        || typeof body.company_name !== 'string' || !body.company_name.trim()) {
        throw new Error('Invalid billing scope');
    }
    const rates: unknown[] = body.rates;
    function price(key: PriceKey, quantity?: number): string | null {
        const entries = rates.filter(item => isPlainRecord(item) && item.key === key);
        const row = entries[0];
        if (entries.length !== 1 || !isPlainRecord(row) || (row.state !== 'free' && row.state !== 'paid')) return null;
        if (quantity && row.example_quantity !== quantity) return null;
        const value = quantity ? row.example_total : row.amount;
        if (typeof value !== 'string' || !/^\d+(?:\.\d+)?$/.test(value) || !Number.isFinite(Number(value))
            || (row.state === 'free') !== (Number(value) === 0)) return null;
        return value;
    }
    return { company: body.company_name, input: price('input', 1000), output: price('output', 1000), usd: price('usd') };
}

export type ModelPrices = ReturnType<typeof readModelPrices>;

/** Flow UI also runs in desktop shells with a separate authorized transport. */
export async function requestModelPrices(
    baseUrl: string, credentials: RequestCredentials, requestHeaders: () => Promise<Record<string, string>>,
    canRead: () => boolean, companyId: string, userId: string, signal: AbortSignal,
) {
    if (!companyId || !userId || !canRead()) throw new Error('No chat pricing scope');
    const url = new URL(COMPANY_PRICES_PATH, new URL(baseUrl, location.href));
    const headers = await requestHeaders();
    if (!canRead() || signal.aborted) throw new Error('Chat pricing scope closed');
    const body: unknown = await httpRequest({
        url: url.href, headers, credentials, signal: AbortSignal.any([signal, AbortSignal.timeout(PRICE_REQUEST_TIMEOUT_MS)]),
    });
    if (!canRead() || signal.aborted) throw new Error('Chat pricing scope closed');
    return readModelPrices(body, companyId, userId);
}
