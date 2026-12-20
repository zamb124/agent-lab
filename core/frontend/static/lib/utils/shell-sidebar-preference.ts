import { MOBILE_MAX_WIDTH_PX } from './viewport-breakpoints.js';
import { platformStorageKey } from './storage-keys.js';
import { storageGet, storageSet } from './platform-storage.js';

export const SHELL_SIDEBAR_COLLAPSED_STORAGE_KEY = platformStorageKey('core', 'shell_sidebar_collapsed');

// На узком рабочем столе сохраняем выбор отдельно от широкого окна.
export const COMPACT_SIDEBAR_QUERY = `(${MOBILE_MAX_WIDTH_PX + 1}px <= width < 1024px)`;
export const COMPACT_SIDEBAR_COLLAPSED_STORAGE_KEY = platformStorageKey('core', 'shell_sidebar_compact_collapsed');

function isCompact(): boolean {
    return typeof window !== 'undefined' && window.matchMedia(COMPACT_SIDEBAR_QUERY).matches;
}

export function readShellSidebarCollapsed(): boolean {
    const compact = isCompact();
    const raw = storageGet(compact ? COMPACT_SIDEBAR_COLLAPSED_STORAGE_KEY : SHELL_SIDEBAR_COLLAPSED_STORAGE_KEY);
    if (raw === null) {
        return compact;
    }
    if (raw === 'true') {
        return true;
    }
    if (raw === 'false') {
        return false;
    }
    throw new Error(`readShellSidebarCollapsed: invalid stored value ${JSON.stringify(raw)}`);
}

export function writeShellSidebarCollapsed(collapsed: boolean): void {
    if (typeof collapsed !== 'boolean') {
        throw new Error('writeShellSidebarCollapsed: expected boolean');
    }
    storageSet(isCompact() ? COMPACT_SIDEBAR_COLLAPSED_STORAGE_KEY : SHELL_SIDEBAR_COLLAPSED_STORAGE_KEY, collapsed ? 'true' : 'false');
}
