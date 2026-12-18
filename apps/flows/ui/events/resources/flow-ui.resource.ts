/**
 * Спецификация Flow UI для редактора интерфейса: JSON Schema грамматики блоков,
 * галерея шаблонов.
 */

import { createAsyncOp } from '@platform/lib/events/index.js';

export const flowUiSchemaOp = createAsyncOp({
    name: 'flows/flow_ui_schema',
    silent: true,
    transport: 'ws',
    wsTimeoutMs: 15_000,
    commandType: 'flows/flow_ui/schema_requested',
    restMirror: { method: 'GET', path: '/flows/api/v1/flow-ui/schema' },
});

export const flowUiTemplatesOp = createAsyncOp({
    name: 'flows/flow_ui_templates',
    silent: true,
    transport: 'ws',
    wsTimeoutMs: 15_000,
    commandType: 'flows/flow_ui/templates_requested',
    restMirror: { method: 'GET', path: '/flows/api/v1/flow-ui/templates' },
});

declare module '@platform/lib/events/factory-registry.js' {
    interface PlatformFactoryRegistry {
        'flows/flow_ui_schema': typeof flowUiSchemaOp;
        'flows/flow_ui_templates': typeof flowUiTemplatesOp;
    }
}
