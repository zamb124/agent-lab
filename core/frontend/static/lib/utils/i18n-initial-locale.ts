/**
 * Локаль UI до первого ответа GET /api/i18n/{locale} (экран загрузки, первый paint).
 * Порядок: язык публичного URL → localStorage → cookie language → navigator → ru.
 * URL-префикс — канонический сигнал (публичные /en/* страницы индексируются отдельно).
 * Допустимые значения для запроса бандла: ru | en.
 */

import { platformStorageKey } from './storage-keys.js';

export const PLATFORM_LOCALE_STORAGE_KEY = platformStorageKey('core', 'locale');
const LANGUAGE_COOKIE = 'language';

function normalizeToSupportedLocale(raw: unknown): string {
    const base = String(raw).toLowerCase().split('-')[0] ?? 'ru';
    return base === 'en' ? 'en' : 'ru';
}

function resolvePathLocale(): string | null {
    const loc = typeof globalThis.location === 'object' ? globalThis.location : null;
    if (loc === null || typeof loc.pathname !== 'string') {
        return null;
    }
    const path = loc.pathname.replace(/\/+$/, '') || '/';
    if (path === '/en' || path.startsWith('/en/')) {
        return 'en';
    }
    // У маркетинговых страниц без префикса тоже есть явный язык.
    // У личного кабинета и встроенных приложений hreflang отсутствует.
    const ru = globalThis.document?.head?.querySelector<HTMLLinkElement>('link[rel="alternate"][hreflang="ru"]');
    if (ru?.href && new URL(ru.href).pathname === path) return 'ru';
    return null;
}

/** Явный выбор пользователя имеет общий приоритет в оболочке и во встроенном чате. */
export function readStoredUiLocale(doc: Pick<Document, 'cookie'> | undefined = globalThis.document): string | undefined {
    const stored = globalThis.localStorage?.getItem?.(PLATFORM_LOCALE_STORAGE_KEY)?.trim();
    if (stored) return stored;
    const prefix = `${LANGUAGE_COOKIE}=`;
    const cookie = doc?.cookie?.split(';').map(part => part.trim()).find(part => part.startsWith(prefix));
    const value = cookie?.slice(prefix.length).trim();
    return value || undefined;
}

export function resolveInitialUiLocale(): string {
    const pathLocale = resolvePathLocale();
    if (pathLocale !== null) {
        return pathLocale;
    }
    const stored = readStoredUiLocale();
    if (stored) return normalizeToSupportedLocale(stored);
    const rawLang =
        globalThis.navigator && typeof globalThis.navigator.language === 'string'
            ? globalThis.navigator.language
            : 'ru';
    const nav = (rawLang.split('-')[0] ?? 'ru').toLowerCase();
    return normalizeToSupportedLocale(nav);
}
