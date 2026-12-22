/**
 * Персистентность масштаба и смещения mind map в localStorage — по корневой сущности
 * и режиму (полный экран vs компактная вкладка карточки).
 */

import { platformStorageKey } from '@platform/lib/utils/storage-keys.js';
import { storageGet, storageSetJson } from '@platform/lib/utils/platform-storage.js';
import { isPlainRecord } from '@platform/lib/events/payload.js';

function _segment(raw: string): string {
    const segment = raw.toLowerCase().replace(/[^a-z0-9_]+/g, '_');
    // UUID часто начинается с цифры. Отдельная группа сохраняет ключи буквенных ID без коллизий.
    return /^[a-z]/.test(segment) ? segment : `entity.id_${segment}`;
}

const MIN_ZOOM = 0.12;
const MAX_ZOOM = 4;

/**
 * @param {string} rootEntityId
 * @param {boolean} compact
 * @returns {string}
 */
export function buildMindmapViewStorageKey(rootEntityId: string, compact: boolean): string {
    if (typeof rootEntityId !== 'string' || rootEntityId.trim().length === 0) {
        throw new Error('mindmap-view-preference: rootEntityId must be non-empty string');
    }
    const id = rootEntityId.trim();
    const scope = compact === true ? 'c' : 'f';
    return platformStorageKey('networkle', `mindmap_view.v1.${_segment(id)}.${scope}`);
}

/**
 * @param {unknown} n
 * @returns {boolean}
 */
function _isFiniteNumber(n: unknown): n is number {
    return typeof n === 'number' && Number.isFinite(n);
}

/**
 * @param {string} rootEntityId
 * @param {boolean} compact
 * @returns {{ zoom: number, panUx: number, panUy: number } | null}
 */
export function readMindmapView(rootEntityId: string, compact: boolean): { zoom: number; panUx: number; panUy: number } | null {
    const key = buildMindmapViewStorageKey(rootEntityId, compact);
    const raw = storageGet(key);
    if (raw === null) {
        return null;
    }
    let parsed: unknown;
    try {
        parsed = JSON.parse(raw);
    } catch (e) {
        throw new Error(
            `readMindmapView: invalid JSON for ${JSON.stringify(key)}: ${e instanceof Error ? e.message : String(e)}`,
        );
    }
    if (!isPlainRecord(parsed)) {
        throw new Error(`readMindmapView: expected object at ${JSON.stringify(key)}`);
    }
    if (!Object.prototype.hasOwnProperty.call(parsed, 'zoom')) {
        throw new Error(`readMindmapView: missing zoom at ${JSON.stringify(key)}`);
    }
    if (!Object.prototype.hasOwnProperty.call(parsed, 'panUx')) {
        throw new Error(`readMindmapView: missing panUx at ${JSON.stringify(key)}`);
    }
    if (!Object.prototype.hasOwnProperty.call(parsed, 'panUy')) {
        throw new Error(`readMindmapView: missing panUy at ${JSON.stringify(key)}`);
    }
    const zoom = parsed.zoom;
    const panUx = parsed.panUx;
    const panUy = parsed.panUy;
    if (!_isFiniteNumber(zoom) || zoom < MIN_ZOOM || zoom > MAX_ZOOM) {
        throw new Error(`readMindmapView: zoom out of range at ${JSON.stringify(key)}`);
    }
    if (!_isFiniteNumber(panUx) || !_isFiniteNumber(panUy)) {
        throw new Error(`readMindmapView: pan must be finite numbers at ${JSON.stringify(key)}`);
    }
    return { zoom, panUx, panUy };
}

/**
 * @param {string} rootEntityId
 * @param {boolean} compact
 * @param {{ zoom: number, panUx: number, panUy: number }} view
 */
export function writeMindmapView(rootEntityId: string, compact: boolean, view: { zoom: number; panUx: number; panUy: number }): void {
    const key = buildMindmapViewStorageKey(rootEntityId, compact);
    if (view === null || typeof view !== 'object' || Array.isArray(view)) {
        throw new Error('writeMindmapView: view must be a plain object');
    }
    if (!_isFiniteNumber(view.zoom) || view.zoom < MIN_ZOOM || view.zoom > MAX_ZOOM) {
        throw new Error('writeMindmapView: zoom out of range');
    }
    if (!_isFiniteNumber(view.panUx) || !_isFiniteNumber(view.panUy)) {
        throw new Error('writeMindmapView: pan must be finite numbers');
    }
    const payload = {
        zoom: view.zoom,
        panUx: view.panUx,
        panUy: view.panUy,
    };
    storageSetJson(key, payload);
}
