import { isPublicSearchMode } from './public-search-route.js';
import { isPlainRecord } from '@platform/lib/events/payload.js';

const PUBLIC_SEARCH_TRANSITION_STORAGE_KEY = 'platform:public_search_landing_transition';
const PUBLIC_SEARCH_TRANSITION_TTL_MS = 5000;

function _requireNonEmptyString(value: unknown, label: string) {
    if (typeof value !== 'string' || value.trim() === '') {
        throw new Error(`${label} must be a non-empty string`);
    }
    return value.trim();
}

function _requireSearchMode(value: unknown, label: string) {
    const mode = _requireNonEmptyString(value, label);
    if (!isPublicSearchMode(mode)) {
        throw new Error(`${label} is invalid`);
    }
    return mode;
}

function _requireTransitionPayload(value: unknown) {
    if (!isPlainRecord(value)) {
        throw new Error('public search transition payload must be object');
    }
    const source = _requireNonEmptyString(value.source, 'transition.source');
    if (source !== 'landing') {
        throw new Error('transition.source is invalid');
    }
    const createdAt = value.created_at;
    if (typeof createdAt !== 'number' || !Number.isFinite(createdAt)) {
        throw new Error('transition.created_at must be finite number');
    }
    return {
        source,
        query: _requireNonEmptyString(value.query, 'transition.query'),
        mode: _requireSearchMode(value.mode, 'transition.mode'),
        created_at: createdAt,
    };
}

export function markPublicSearchLandingTransition(query: string, mode: string) {
    const payload = {
        source: 'landing',
        query: _requireNonEmptyString(query, 'query'),
        mode: _requireSearchMode(mode, 'mode'),
        created_at: Date.now(),
    };
    sessionStorage.setItem(PUBLIC_SEARCH_TRANSITION_STORAGE_KEY, JSON.stringify(payload));
}

export function takePublicSearchLandingTransition(query: string, mode: string) {
    const expectedQuery = _requireNonEmptyString(query, 'query');
    const expectedMode = _requireSearchMode(mode, 'mode');
    const raw = sessionStorage.getItem(PUBLIC_SEARCH_TRANSITION_STORAGE_KEY);
    if (raw === null) {
        return false;
    }
    sessionStorage.removeItem(PUBLIC_SEARCH_TRANSITION_STORAGE_KEY);
    const payload = _requireTransitionPayload(JSON.parse(raw));
    return (
        payload.query === expectedQuery
        && payload.mode === expectedMode
        && Date.now() - payload.created_at <= PUBLIC_SEARCH_TRANSITION_TTL_MS
    );
}
