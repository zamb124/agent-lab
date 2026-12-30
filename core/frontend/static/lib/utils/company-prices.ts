import { httpRequest } from '../events/http.js';
import { isPlainRecord } from '../events/payload.js';
import type { AuthState } from '../events/reducers/auth.js';
import type { BillingQuotes, BillingRate, PriceKey, UsdConversion } from '../events/wire/frontend.gen.js';
import { isCalendarDay } from './instant.js';
import { formatPlatformDate } from './format-platform-date.js';
import { accountCompanyId, profileUserId } from './account-profile.js';

export const COMPANY_PRICES_PATH = '/frontend/api/billing/quotes';
export const PRICE_REFRESH_MS = 30_000;
export const PRICE_REQUEST_TIMEOUT_MS = 8_000;

export function companyQuotes(auth: AuthState, quotes: BillingQuotes | null | undefined): BillingQuotes | null {
    if (auth.status !== 'authenticated' || !quotes?.company_id || !quotes.user_id
        || quotes.company_id !== accountCompanyId(auth) || quotes.user_id !== profileUserId(auth)) return null;
    if (quotes.currency !== 'RUB' || !Array.isArray(quotes.rates) || !quotes.company_name?.trim()) return null;
    // A provider charge is only meaningful with the dated conversion from the same response.
    const usd = quotes.rates.filter(row => row.key === 'usd');
    if (!usd.length || (usd.length === 1 && usd[0]?.state === 'unavailable' && usd[0].amount === null)
        || (price(usd, 'usd') !== null && readConversion(quotes.usd_conversion))) return quotes;
    return {
        ...quotes, usd_conversion: null,
        rates: [...quotes.rates.filter(row => row.key !== 'usd'),
            {key: 'usd', amount: null, state: 'unavailable', example_quantity: null, example_total: null}],
    };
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

/** An agent inherits the company connection when its provider matches the saved speech profile. */
export function speechRate(snapshot: BillingQuotes, kind: string, provider: string) {
    return !provider || provider === snapshot.speech_sources[kind]
        ? snapshot.rates.find(row => row.key === kind)
        : providerRate(snapshot, kind, provider);
}

export function rateBadge(
    rate: BillingRate | undefined, locale: string, translate: (key: string) => string,
    status?: 'external' | 'per_model',
) {
    const state = status ?? rate?.state ?? 'unavailable';
    const label = translate(`price.state.${state}`);
    const hint = !status && rate?.amount != null
        ? `${formatBillingRub(rate.amount, locale)} ${translate(`price.unit.${rate.key}`)}` : label;
    const tone = state === 'free' ? 'success' : state === 'paid' ? 'accent' : 'neutral';
    return { label, hint, tone };
}

export function providerBadge(
    snapshot: BillingQuotes | null, action: string, provider: string, locale: string,
    translate: (key: string) => string, model?: string, external = false,
) {
    if (!snapshot) return undefined;
    const perModel = action === 'rerank' && !model && Object.hasOwn(snapshot.rerank_models, provider);
    const status = external ? 'external' : perModel ? 'per_model' : undefined;
    return rateBadge(status ? undefined : providerRate(snapshot, action, provider, model ?? '*'), locale, translate, status);
}

function decimal(value: unknown): value is number | `${number}` {
    return typeof value === 'number' ? Number.isFinite(value)
        : typeof value === 'string' && /^-?\d+(?:\.\d+)?(?:e[+-]?\d+)?$/i.test(value) && Number.isFinite(Number(value));
}

/** Intl accepts decimal strings. A Number conversion here can silently round a company tariff. */
export function formatBillingNumber(value: unknown, locale: string, minimumFractionDigits = 0): string {
    if (!decimal(value)) return '—';
    return new Intl.NumberFormat(locale, { minimumFractionDigits, maximumFractionDigits: 100 }).format(value);
}

export function formatBillingRub(value: unknown, locale: string): string {
    if (!decimal(value)) return '—';
    return `${formatBillingNumber(value, locale, Number(value) === 0 ? 0 : 2)} ₽`;
}

/** Show the exact factors captured by Billing. The server alone calculates the resulting charge. */
export function conversionTerms(conversion: UsdConversion, locale: string) {
    return {
        date: formatPlatformDate(conversion.rate_date, locale),
        rate: formatBillingRub(conversion.rub_per_usd, locale),
        factor: formatBillingNumber(conversion.multiplier, locale),
    };
}

function readConversion(value: unknown): UsdConversion | null {
    if (!isPlainRecord(value) || !isCalendarDay(value.rate_date)) return null;
    const {rate_date, rub_per_usd, multiplier} = value;
    if (!decimal(rub_per_usd) || Number(rub_per_usd) <= 0 || !decimal(multiplier) || Number(multiplier) < 0) return null;
    return {rate_date, rub_per_usd, multiplier};
}

function price(rates: unknown[], key: PriceKey, quantity?: number): string | null {
    const entries = rates.filter(item => isPlainRecord(item) && item.key === key);
    const row = entries[0];
    if (entries.length !== 1 || !isPlainRecord(row) || (row.state !== 'free' && row.state !== 'paid')) return null;
    if (quantity && row.example_quantity !== quantity) return null;
    const value = quantity ? row.example_total : row.amount;
    if (typeof value !== 'string' || !decimal(value) || Number(value) < 0
        || (row.state === 'free') !== (Number(value) === 0)) return null;
    return value;
}

/** Only the scoped model prices cross into the standalone chat. No account data is persisted. */
export function readModelPrices(body: unknown, companyId: string, userId: string) {
    if (!companyId || !userId || !isPlainRecord(body) || body.company_id !== companyId
        || body.user_id !== userId || body.currency !== 'RUB' || !Array.isArray(body.rates)
        || typeof body.company_name !== 'string' || !body.company_name.trim()) {
        throw new Error('Invalid billing scope');
    }
    const usd = price(body.rates, 'usd');
    const conversion = usd === null ? null : readConversion(body.usd_conversion);
    return {
        company: body.company_name, input: price(body.rates, 'input', 1000), output: price(body.rates, 'output', 1000),
        usd: conversion ? usd : null, conversion,
    };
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
