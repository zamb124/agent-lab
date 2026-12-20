/**
 * Текущий CRM/RAG namespace для HTTP X-Platform-Namespace.
 *
 * Источник правды о выборе namespace — state.ui.namespace (см. reducers/ui.js).
 * Хранилище localStorage поддерживается ui.effect.js при UI_NAMESPACE_SELECT_REQUESTED;
 * утилита используется только http-слоем для подмешивания заголовка и
 * легаси-чтения сразу при старте, до того как bus прогрузит state.
 */

import type { PlatformBusState } from '../events/bus-state.js';
import { CoreEvents } from '../events/contract.js';
import { getPlatformBus } from '../events/bus-singleton.js';
import { platformStorageKey } from './storage-keys.js';
import { storageGet } from './platform-storage.js';

export const LAST_NAMESPACE_STORAGE_KEY = platformStorageKey('crm', 'last_namespace_by_company');
const ALL_NAMESPACES_SENTINEL = '__ALL__';

export function requireNamespaceName(value: unknown): string {
    if (typeof value !== 'string' || !value.trim() || value === ALL_NAMESPACES_SENTINEL) {
        throw new Error('A namespace card requires a namespace name');
    }
    return value;
}

/**
 * @returns {Record<string, string> | null}
 */
function readNamespaceMap(): Record<string, string> | null {
    const raw = storageGet(LAST_NAMESPACE_STORAGE_KEY);
    if (!raw) {
        return null;
    }
    const parsed = JSON.parse(raw);
    if (!parsed || typeof parsed !== 'object' || Array.isArray(parsed)) {
        return null;
    }
    return parsed;
}

/**
 * Режим сайдбара как в CRM: «все пространства» (пустое значение в select) или конкретное имя.
 *
 * @param {string | null | undefined} companyId
 * @returns {'all' | string}
 */
export function getPlatformNamespaceSidebarSelection(companyId: string | null | undefined, selectionByCompany?: Record<string, string> | null): string {
    if (typeof companyId !== 'string' || companyId.trim().length === 0) {
        return 'all';
    }
    const key = companyId.trim();
    if (selectionByCompany && Object.hasOwn(selectionByCompany, key)) {
        const selected = selectionByCompany[key];
        if (selected === undefined) throw new Error('Workspace selection missing for active company');
        return selected;
    }
    const map = readNamespaceMap();
    if (!map) {
        return 'all';
    }
    const v = map[companyId.trim()];
    if (v === ALL_NAMESPACES_SENTINEL) {
        return 'all';
    }
    if (typeof v !== 'string' || v.trim().length === 0) {
        return 'all';
    }
    return v.trim();
}

/**
 * Имя пространства для фильтрации CRM API (query/body): null — все пространства.
 * Если для компании в bus ещё нет ключа (до гидратации в crm-app), берётся тот же
 * localStorage, что и у CRM-сайдбара — иначе первый запрос после F5 уходит без namespace.
 *
 * @param {string} companyId
 * @param {Record<string, string> | null | undefined} selectionByCompany
 * @returns {string | null}
 */
export function getEffectiveCrmNamespaceApiFilter(companyId: string, selectionByCompany: Record<string, string> | null | undefined): string | null {
    if (typeof companyId !== 'string' || companyId.trim().length === 0) {
        return null;
    }
    const sidebar = getPlatformNamespaceSidebarSelection(companyId, selectionByCompany);
    return sidebar === 'all' ? null : sidebar;
}

/** Shared reactive selector. An empty value represents CRM's company-wide view. */
export function selectWorkspaceName(state: PlatformBusState): string {
    const id = state.auth.user?.company_id;
    const value = getPlatformNamespaceSidebarSelection(typeof id === 'string' ? id : null, state.ui.namespace.selectionByCompany);
    return value === 'all' ? '' : value;
}

/**
 * Сохранить выбор из сайдбара: пустая строка / null — как «Все» в NetWorkle (`__ALL__`).
 *
 * @param {string | null | undefined} companyId
 * @param {string | null | undefined} rawName
 */
export function setPlatformNamespaceSelection(companyId: string | null | undefined, rawName: string | null | undefined): void {
    if (typeof companyId !== 'string' || companyId.trim().length === 0) {
        throw new Error('setPlatformNamespaceSelection: companyId is required');
    }
    const cid = companyId.trim();
    const useAll =
        rawName === null ||
        rawName === undefined ||
        (typeof rawName === 'string' && rawName.trim().length === 0);
    const selection = useAll ? 'all' : rawName.trim();
    getPlatformBus().dispatch(
        CoreEvents.UI_NAMESPACE_SELECT_REQUESTED,
        { company_id: cid, selection },
        { source: 'local' },
    );
}

/**
 * @param {string | null | undefined} companyId
 * @returns {string}
 */
export function getActivePlatformNamespaceName(companyId: string | null | undefined): string {
    if (typeof companyId !== 'string' || companyId.trim().length === 0) {
        return 'default';
    }
    const map = readNamespaceMap();
    if (!map) {
        return 'default';
    }
    const v = map[companyId.trim()];
    if (typeof v !== 'string' || v.trim().length === 0) {
        return 'default';
    }
    if (v === ALL_NAMESPACES_SENTINEL) {
        return 'default';
    }
    return v.trim();
}

/**
 * @param {string | null | undefined} companyId
 * @param {string} namespaceName
 */
export function setActivePlatformNamespaceName(companyId: string | null | undefined, namespaceName: string): void {
    if (typeof companyId !== 'string' || companyId.trim().length === 0) {
        throw new Error('setActivePlatformNamespaceName: companyId is required');
    }
    if (typeof namespaceName !== 'string' || namespaceName.trim().length === 0) {
        throw new Error('setActivePlatformNamespaceName: namespaceName is required');
    }
    setPlatformNamespaceSelection(companyId, namespaceName.trim());
}
