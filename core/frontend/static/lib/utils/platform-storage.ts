/**
 * Каноничный синхронный доступ к localStorage платформы.
 *
 * Аргумент — полный ключ из `platformStorageKey(scope, key)` (`platform:<svc>:<key>`).
 * Прямые `localStorage.getItem/setItem/removeItem` вне этого модуля запрещены
 * (rule `localstorage_raw`, `check_ui_kit_canon.py`).
 *
 * Для bus-медиированных фича-флагов существует `storage.effect.js`
 * (`CoreEvents.STORAGE_*`) — эта утилита для синхронных чтений/записей
 * пользовательских предпочтений (layout, view-mode, dismissed).
 */

import { ChatStorage } from './chat-storage.js';

let chatStorage: ChatStorage | undefined;
let opening: Promise<void> | undefined;

export function prepareChatStorage(): Promise<void> {
    return opening ??= ChatStorage.open(globalThis.localStorage).then(storage => { chatStorage = storage; });
}

export function flushChatStorage(): Promise<void> | undefined {
    return chatStorage?.flush();
}

const _CANON_PREFIX = 'platform:';

function _assertKey(key: string): void {
    if (typeof key !== 'string' || !key.startsWith(_CANON_PREFIX)) {
        throw new Error(
            `platform-storage: key must come from platformStorageKey() (platform:<svc>:<key>); got ${JSON.stringify(key)}`,
        );
    }
}

/** Прочитать строковое значение; null если ключа нет. */
export function storageGet(key: string): string | null {
    _assertKey(key);
    return chatStorage?.owns(key) ? chatStorage.get(key) : globalThis.localStorage.getItem(key);
}

/** Записать строковое значение. */
export function storageSet(key: string, value: string): void {
    _assertKey(key);
    if (chatStorage?.owns(key)) chatStorage.set(key, value);
    else globalThis.localStorage.setItem(key, value);
}

/** Удалить ключ. */
export function storageRemove(key: string): void {
    _assertKey(key);
    if (chatStorage?.owns(key)) chatStorage.set(key, null);
    else globalThis.localStorage.removeItem(key);
}

/** Snapshot before deleting members so removal never skips the next key. */
export function storageGroupKeys(group: string): string[] {
    _assertKey(group);
    return chatStorage?.keys(group) ?? Object.keys(globalThis.localStorage).filter(key => key.startsWith(group + ':'));
}

function thrownMessage(err: unknown): string {
    if (err instanceof Error && err.message.length > 0) return err.message;
    throw new Error('storageGetJson: failure has no message');
}

/** Прочитать JSON-значение; null при отсутствии ключа, ошибка при битом JSON. */
export function storageGetJson(key: string): unknown {
    const raw = storageGet(key);
    if (raw === null) {
        return null;
    }
    try {
        const value: unknown = JSON.parse(raw);
        return value;
    } catch (err) {
        throw new Error(`storageGetJson: broken JSON at ${key}: ${thrownMessage(err)}`);
    }
}

/** Записать JSON-значение. */
export function storageSetJson(key: string, value: unknown): void {
    storageSet(key, JSON.stringify(value));
}

/** Tab-scoped documents survive a reload without sharing their contents with other sessions. */
export function readTabDocument(key: string, documentId: string): unknown {
    _assertKey(key);
    const raw = globalThis.sessionStorage.getItem(`${key}:${documentId}`);
    return raw === null ? null : JSON.parse(raw);
}

export function writeTabDocument(key: string, documentId: string, document: object | null): void {
    _assertKey(key);
    const storageKey = `${key}:${documentId}`;
    if (document === null) globalThis.sessionStorage.removeItem(storageKey);
    else globalThis.sessionStorage.setItem(storageKey, JSON.stringify(document));
}
