/**
 * Персистентность ракурса списков NETWORKLE в localStorage.
 */

import { platformStorageKey } from '@platform/lib/utils/storage-keys.js';
import { storageGet, storageSet } from '@platform/lib/utils/platform-storage.js';

const KEYS = Object.freeze({
    entities: platformStorageKey('networkle', 'entities.view_mode'),
});

const ALLOWED = Object.freeze({
    entities: new Set(['cards', 'table']),
});

function _key(scope: string): string {
    if (!Object.prototype.hasOwnProperty.call(KEYS, scope)) {
        throw new Error(`networkle-list-view-mode-preference: unknown scope "${scope}"`);
    }
    return KEYS[scope as keyof typeof KEYS];
}

function _allowed(scope: string): ReadonlySet<string> {
    if (!Object.prototype.hasOwnProperty.call(ALLOWED, scope)) {
        throw new Error(`networkle-list-view-mode-preference: unknown scope "${scope}"`);
    }
    return ALLOWED[scope as keyof typeof ALLOWED];
}

export function readNetworkleListViewMode(scope: string, fallback: string): string {
    const allowed = _allowed(scope);
    if (!allowed.has(fallback)) {
        throw new Error('readNetworkleListViewMode: fallback is not allowed for scope');
    }
    if (typeof window === 'undefined' || !window.localStorage) {
        return fallback;
    }
    const raw = storageGet(_key(scope));
    if (raw === null) return fallback;
    return allowed.has(raw) ? raw : fallback;
}

export function writeNetworkleListViewMode(scope: string, mode: string): void {
    const allowed = _allowed(scope);
    if (!allowed.has(mode)) {
        throw new Error('writeNetworkleListViewMode: mode is not allowed for scope');
    }
    if (typeof window === 'undefined' || !window.localStorage) {
        return;
    }
    storageSet(_key(scope), mode);
}
