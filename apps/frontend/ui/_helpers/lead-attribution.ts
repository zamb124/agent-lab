/**
 * Атрибуция источника заявки: захват UTM/referer первого визита и передача
 * в payload формы заявки.
 *
 * Семантика захвата — «первый вход, но последняя кампания»: запись создаётся
 * только при действующем разрешении на аналитику, включая визиты без UTM;
 * визит с ``utm_source`` перезаписывает запись целиком, обычные возвраты
 * её не трогают. Хранилище — ``platform:frontend:lead_attribution``
 * (platform-storage), чтение синхронно в момент отправки формы.
 */

import { isPlainRecord } from '@platform/lib/events/payload.js';
import { storageGetJson, storageSetJson } from '@platform/lib/utils/platform-storage.js';
import { analyticsAllowed, attributionKey, storedGrant } from './analytics-permission.js';

const UTM_KEYS = ['utm_source', 'utm_medium', 'utm_campaign', 'utm_term', 'utm_content'] as const;
const UTM_VALUE_MAX_LENGTH = 200;
const REFERER_HOST_MAX_LENGTH = 200;
const LANDING_PATH_MAX_LENGTH = 500;

export interface LeadAttribution {
    utm_source: string | null;
    utm_medium: string | null;
    utm_campaign: string | null;
    utm_term: string | null;
    utm_content: string | null;
    referer_host: string | null;
    landing_path: string | null;
}

function _truncatedOrNull(value: string, maxLength: number): string | null {
    const trimmed = value.trim();
    if (trimmed === '') return null;
    return trimmed.slice(0, maxLength);
}

/**
 * Чистый разбор входа на сайт: utm-метки query, хост referer и путь входа.
 *
 * Ключи меток сравниваются в lowercase, значения усекаются до лимитов
 * backend-валидации (200/500) — форма не упадёт на длинной метке.
 *
 * @param {{search: string, referer: string, pathname: string}} params
 * @returns {LeadAttribution}
 */
export function parseAttributionInput(params: {
    search?: unknown;
    referer?: unknown;
    pathname?: unknown;
}): LeadAttribution {
    if (!params || typeof params !== 'object') {
        throw new Error('parseAttributionInput: params required');
    }
    const { search, referer, pathname } = params;
    if (typeof search !== 'string' || typeof referer !== 'string' || typeof pathname !== 'string') {
        throw new Error('parseAttributionInput: search, referer and pathname strings required');
    }
    const query = new URLSearchParams(search);
    const utm: Record<string, string | null> = {};
    for (const key of UTM_KEYS) {
        utm[key] = null;
    }
    for (const [rawKey, value] of query.entries()) {
        const key = rawKey.toLowerCase();
        if ((UTM_KEYS as readonly string[]).includes(key) && utm[key] === null) {
            utm[key] = _truncatedOrNull(value, UTM_VALUE_MAX_LENGTH);
        }
    }
    let refererHost: string | null = null;
    if (referer.trim() !== '') {
        try {
            refererHost = _truncatedOrNull(new URL(referer).hostname, REFERER_HOST_MAX_LENGTH);
        } catch {
            refererHost = null;
        }
    }
    return {
        utm_source: utm.utm_source ?? null,
        utm_medium: utm.utm_medium ?? null,
        utm_campaign: utm.utm_campaign ?? null,
        utm_term: utm.utm_term ?? null,
        utm_content: utm.utm_content ?? null,
        referer_host: refererHost,
        landing_path: _truncatedOrNull(pathname, LANDING_PATH_MAX_LENGTH),
    };
}

/**
 * Решение о записи: нет сохранённого — писать всегда (первый вход); вход
 * с ``utm_source`` — перезапись целиком (последняя кампания); иначе не трогать.
 *
 * @param {{stored: LeadAttribution | null, incoming: LeadAttribution}} params
 * @returns {boolean}
 */
export function shouldCaptureAttribution(params: {
    stored?: unknown;
    incoming?: unknown;
}): boolean {
    if (!params || typeof params !== 'object') {
        throw new Error('shouldCaptureAttribution: params required');
    }
    if (params.stored !== null && !isPlainRecord(params.stored)) {
        throw new Error('shouldCaptureAttribution: stored record or null required');
    }
    if (!isPlainRecord(params.incoming)) {
        throw new Error('shouldCaptureAttribution: incoming record required');
    }
    if (params.stored === null) return true;
    const incoming = params.incoming as unknown as LeadAttribution;
    return typeof incoming.utm_source === 'string' && incoming.utm_source !== '';
}

function _attributionFromStored(raw: unknown): LeadAttribution | null {
    if (raw === null || raw === undefined) return null;
    if (!isPlainRecord(raw)) {
        throw new Error('lead-attribution: stored value is not a record');
    }
    const attribution: Record<string, string | null> = {};
    for (const key of [...UTM_KEYS, 'referer_host', 'landing_path']) {
        const value = raw[key];
        if (value !== null && value !== undefined && typeof value !== 'string') {
            throw new Error(`lead-attribution: stored ${key} is not a string`);
        }
        attribution[key] = typeof value === 'string' && value !== '' ? value : null;
    }
    return attribution as unknown as LeadAttribution;
}

/**
 * Сохранённая атрибуция из localStorage или null, если захвата ещё не было.
 *
 * @returns {LeadAttribution | null}
 */
export function readStoredLeadAttribution(): LeadAttribution | null {
    return analyticsAllowed() ? _attributionFromStored(storageGetJson(attributionKey)) : null;
}

/**
 * Запись атрибуции в localStorage целиком (перезапись, не merge).
 *
 * @param {LeadAttribution} attribution
 */
export function writeStoredLeadAttribution(attribution: LeadAttribution): void {
    if (!isPlainRecord(attribution)) {
        throw new Error('writeStoredLeadAttribution: attribution record required');
    }
    if (analyticsAllowed()) storageSetJson(attributionKey, attribution);
}

/**
 * Захват атрибуции текущего публичного визита по правилам shouldCapture.
 * Зовётся на публичных маршрутах; решение о записи принимает чистая
 * ``shouldCaptureAttribution``.
 *
 * @param {{search: string, referer: string, pathname: string}} params
 */
export function captureLeadAttribution(params: {
    search?: unknown;
    referer?: unknown;
    pathname?: unknown;
}): void {
    if (!analyticsAllowed()) return;
    const incoming = parseAttributionInput(params);
    const stored = readStoredLeadAttribution();
    if (shouldCaptureAttribution({ stored, incoming })) {
        writeStoredLeadAttribution(incoming);
    }
}

/**
 * Поля атрибуции для payload заявки: только непустые значения, ключи —
 * имена полей backend-модели. Пустой объект, если захвата не было.
 *
 * @returns {Record<string, string>}
 */
export function buildLeadAttributionPayload(): Record<string, string> {
    const stored = readStoredLeadAttribution();
    const grant = storedGrant();
    if (stored === null || !grant) return {};
    const payload: Record<string, string> = { cookie_consent_id: grant.id };
    const keys: readonly (keyof LeadAttribution)[] = [...UTM_KEYS, 'referer_host', 'landing_path'];
    for (const key of keys) {
        const value = stored[key];
        if (typeof value === 'string' && value !== '') {
            payload[key] = value;
        }
    }
    return payload;
}
