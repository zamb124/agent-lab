/** Фабрика контекста рендера блоков страницы и карточек ленты для хоста ``<platform-flow-ui>``. */

import { isPlainRecord } from '../../events/payload.js';
import type { FlowUiBlock, FlowUiRecord, FlowUiRenderContext } from '../runtime/flow-ui-store.js';
import { flowRecord, presentText } from './platform-flow-ui-helpers.js';
import type { PlatformFlowUI } from './platform-flow-ui.js';

/** Контекст рендера блоков страницы и карточек ленты. */
export function buildFlowUiBlockContext(host: PlatformFlowUI): FlowUiRenderContext {
    const store = host.store;
    return {
        host,
        store,
        state: store.state,
        slots: store.slots,
        locale: host.resolvedLocale,
        personalWorkspace: host.personalWorkspace,
        readonly: host.effectiveReadonly,
        editing: host.editing,
        selectedBlockId: host.editing && host.selectedBlockId !== '' ? host.selectedBlockId : null,
        platformUiOrigin: host.platformUiOrigin,
        flowIdentity: isPlainRecord(host.interface?.flow_identity) ? host.interface.flow_identity : null,
        pending: store.turnActive || store.streaming || (host.hitlMode !== null && store.offline),
        fieldErrors: store.fieldErrors,
        uploading: store.uploading,
        // Страница и лента перерисовываются по подписке на store, а не по requestUpdate хоста
        requestUpdate: () => store.emitChange(),
        fieldValue: (field: unknown) => store.fieldValue(presentText(field)),
        onFieldChange: (field: unknown, value: unknown) => host.setFieldValue(presentText(field), value),
        onAction: (block: FlowUiBlock, action: unknown) => {
            const record = flowRecord(action);
            if (record === undefined) {
                throw new Error('platform-flow-ui: action required');
            }
            if (record.name === 'apply_pending_action' || record.name === 'reject_pending_action') {
                if (host.effectiveReadonly || !host.client) return;
                const id = flowRecord(record.payload)?.pending_action_id;
                if (typeof id !== 'string' || !id) throw new Error('flow-ui: missing pending action');
                void host.client.decisions.decide(id, record.name === 'apply_pending_action' ? 'apply' : 'reject');
                return;
            }
            void host.submitAction(block, record);
        },
        onNavigate: (pageId: unknown) => host.navigate(presentText(pageId)),
        onOpenUrl: (url: string) => { window.open(url, '_blank', 'noopener,noreferrer'); },
        onPrompt: (text: string) => { void host.sendText(text, []); },
        onFilesSelected: (block: FlowUiBlock, files: unknown) => { void host.uploadFieldFiles(block, files); },
        onHtmlBridgeEvent: null,
    };
}
