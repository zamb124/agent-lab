/**
 * Persist-эффект ТСД — офлайн-outbox переживает перезагрузку/свап
 * приложения через core storage-effect (localStorage).
 *
 * Подписывается на мутации `stock/tsd_outbox` и `stock/tsd_session`
 * → STORAGE_PERSIST_REQUESTED; на bootstrap диспатчит
 * STORAGE_LOAD_REQUESTED и на STORAGE_LOADED гидратирует слайсы
 * событиями `outbox_hydrated`/`session_hydrated`. Записи старше
 * суток не гидратируются — устаревшая команда после суток
 * в мёртвой зоне опаснее повторного скана. Сессия прогона персистится,
 * чтобы перезагрузка терминала не стирала набранные строки.
 */

import { utcFromMilliseconds } from '@platform/lib/utils/instant.js';
import { tsdRecordIsCurrent } from './resources/stock-tsd.resource.js';
import { CoreEvents } from '@platform/lib/events/index.js';
import type { EffectCtx, PlatformEvent } from '@platform/lib/events/contract.js';
import { isPlainRecord } from '@platform/lib/events/payload.js';
import { platformStorageKey } from '@platform/lib/utils/storage-keys.js';

const KEY = platformStorageKey('stock', 'tsd.outbox');
const SESSION_KEY = platformStorageKey('stock', 'tsd.session');
const CONTEXT_KEY = platformStorageKey('stock', 'tsd.context');

const MUTATED = new Set([
    'stock/tsd_outbox/outbox_hydrated',
    'stock/tsd_outbox/outbox_enqueued',
    'stock/tsd_outbox/outbox_delivered',
    'stock/tsd_outbox/outbox_attempt_failed',
    'stock/tsd_outbox/outbox_dropped',
]);

const SESSION_MUTATED = new Set([
    'stock/tsd_session/step_applied',
    'stock/tsd_session/run_opened',
    'stock/tsd_session/line_removed',
    'stock/tsd_session/session_cleared',
    'stock/tsd_session/commit_key_ensured',
]);

const CONTEXT_MUTATED = new Set([
    'stock/tsd_context/warehouse_set',
    'stock/tsd_context/zone_set',
    'stock/tsd_context/resource_set',
    'stock/tsd_context/wave_set',
    'stock/tsd_context/context_reset',
]);

function _outboxItems(getState: () => unknown): unknown[] {
    const state = getState();
    const slice = isPlainRecord(state) ? state.stockTsdOutbox : null;
    const items = isPlainRecord(slice) ? slice.items : null;
    return Array.isArray(items) ? items : [];
}

function _sessionSnapshot(getState: () => unknown, nowMs: number): Record<string, unknown> {
    const state = getState();
    const slice = isPlainRecord(state) ? state.stockTsdSession : null;
    const context = isPlainRecord(slice) ? slice.context : null;
    const moveId = isPlainRecord(slice) && typeof slice.move_id === 'string' ? slice.move_id : '';
    const commitKey = isPlainRecord(slice) && typeof slice.commit_key === 'string' ? slice.commit_key : '';
    const expected = isPlainRecord(slice) ? slice.expected : null;
    return { at: utcFromMilliseconds(nowMs), context, move_id: moveId, commit_key: commitKey, expected };
}

function _contextSnapshot(getState: () => unknown, nowMs: number): Record<string, unknown> {
    const state = getState();
    const slice = isPlainRecord(state) ? state.stockTsdContext : null;
    const fields = isPlainRecord(slice) ? slice : {};
    const read = (field: string): string =>
        typeof fields[field] === 'string' ? fields[field] as string : '';
    return {
        at: utcFromMilliseconds(nowMs),
        warehouse_id: read('warehouse_id'),
        warehouse_name: read('warehouse_name'),
        zone_location_id: read('zone_location_id'),
        zone_code: read('zone_code'),
        resource_id: read('resource_id'),
        resource_code: read('resource_code'),
        wave_id: read('wave_id'),
        wave_name: read('wave_name'),
    };
}

export function createTsdPersistEffect() {
    const keys = [KEY, SESSION_KEY, CONTEXT_KEY];
    const pending = new Set<string>(keys);
    let bootstrapDispatched = false;

    return async function tsdPersistEffect(event: PlatformEvent, ctx: EffectCtx) {
        // ТСД рендерится без platform-сессии (бейдж-логин) — гидратация
        // не ждёт auth-событий, читает storage на первом же событии.
        if (!bootstrapDispatched) {
            bootstrapDispatched = true;
            for (const key of pending) {
                ctx.dispatch(CoreEvents.STORAGE_LOAD_REQUESTED, { key }, { source: 'system' });
            }
        }

        if (event.type === CoreEvents.AUTH_COMPANY_SWITCHED) {
            // Очередь, сессия и контекст принадлежат складу прошлого
            // tenant'а — команды не доставятся, сбрасываем с persisted-
            // снапшотами.
            pending.clear();
            for (const key of keys) {
                ctx.dispatch(CoreEvents.STORAGE_PERSIST_REQUESTED, { key, value: null }, { source: 'system' });
            }
            ctx.dispatch('stock/tsd_outbox/outbox_hydrated', { items: [] }, { source: 'system' });
            ctx.dispatch('stock/tsd_session/session_hydrated', { context: null, move_id: '' }, { source: 'system' });
            ctx.dispatch('stock/tsd_context/context_hydrated', {}, { source: 'system' });
            return;
        }

        if (event.type === CoreEvents.STORAGE_LOADED) {
            if (!isPlainRecord(event.payload) || typeof event.payload.key !== 'string'
                || !pending.delete(event.payload.key)) return;
            const raw = event.payload.value;
            if (event.payload.key === KEY) {
                const saved = isPlainRecord(raw) && Array.isArray(raw.items) ? raw.items : [];
                // A scan can arrive while the initial storage read is still pending.
                const items = [...saved, ..._outboxItems(ctx.getState)];
                ctx.dispatch('stock/tsd_outbox/outbox_hydrated', { items }, { source: 'storage' });
                return;
            }
            if (!isPlainRecord(raw) || !tsdRecordIsCurrent(raw.at, event.meta.ts)) {
                if (raw != null) ctx.dispatch(CoreEvents.STORAGE_PERSIST_REQUESTED, {
                    key: event.payload.key, value: null,
                }, { source: 'system' });
                return;
            }
            if (event.payload.key === CONTEXT_KEY) {
                ctx.dispatch(
                    'stock/tsd_context/context_hydrated',
                    raw,
                    { source: 'storage' },
                );
                return;
            }
            if (event.payload.key !== SESSION_KEY) return;
            ctx.dispatch('stock/tsd_session/session_hydrated', raw, { source: 'storage' });
            return;
        }

        if (CONTEXT_MUTATED.has(event.type)) {
            pending.delete(CONTEXT_KEY);
            ctx.dispatch(
                CoreEvents.STORAGE_PERSIST_REQUESTED,
                { key: CONTEXT_KEY, value: _contextSnapshot(ctx.getState, event.meta.ts) },
                { source: 'system', causation_id: event.id },
            );
            return;
        }

        if (SESSION_MUTATED.has(event.type)) {
            pending.delete(SESSION_KEY);
            ctx.dispatch(
                CoreEvents.STORAGE_PERSIST_REQUESTED,
                { key: SESSION_KEY, value: _sessionSnapshot(ctx.getState, event.meta.ts) },
                { source: 'system', causation_id: event.id },
            );
            return;
        }

        if (!MUTATED.has(event.type) || pending.has(KEY)) return;
        if (event.type === 'stock/tsd_outbox/outbox_hydrated' && event.meta.source === 'system') return;
        ctx.dispatch(
            CoreEvents.STORAGE_PERSIST_REQUESTED,
            { key: KEY, value: { items: _outboxItems(ctx.getState) } },
            { source: 'system', causation_id: event.id },
        );
    };
}
