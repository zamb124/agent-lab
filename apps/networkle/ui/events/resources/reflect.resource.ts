/**
 * Reflect — рассуждение над графом пространства с цитатами на сущности.
 *
 * Backend (`/networkle/api/v1/namespaces`):
 *   POST /reflect → NamespacesReflectResponse (answer, citations с живыми
 *   entity_id, layers_used, confidence, честный insufficient_evidence).
 *
 * Универсальная операция любого namespace: досье клиента в пространстве продаж
 * и рефлексия банка памяти — один op, один компонент, один транспорт.
 * Таймаут под blocking A2A: до ~50 секунд честного ожидания ответа.
 */

import { createAsyncOp } from '@platform/lib/events/index.js';

export const namespacesReflectOp = createAsyncOp({
    name: 'networkle/namespaces_reflect',
    silent: true,
    transport: 'ws',
    wsTimeoutMs: 55_000,
    commandType: 'networkle/namespaces/reflect_requested',
    restMirror: { method: 'POST', path: '/networkle/api/v1/namespaces/reflect' },
});

declare module '@platform/lib/events/factory-registry.js' {
    interface PlatformFactoryRegistry {
        'networkle/namespaces_reflect': typeof namespacesReflectOp;
    }
}
