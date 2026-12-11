/** Выбор LLM-модели композера: каталог моделей компании + последний выбор в platform storage. */

import { isPlainRecord } from '../../events/payload.js';
import type { LLMSelection } from '../../a2a/contract.gen.js';
import { storageGetJson, storageRemove, storageSetJson } from '../../utils/platform-storage.js';
import { platformStorageKey } from '../../utils/storage-keys.js';
import type { FlowUiModelOption } from './flow-ui-client.js';

/**
 * Последняя модель, выбранная в композере — per агент (flowId): Lara и workspace-агент
 * имеют независимые выборы. Карта живёт внутри одного ключа как JSON, потому что
 * слаги flow содержат дефисы, запрещённые схемой platformStorageKey.
 */
const LLM_SELECTION_STORAGE_KEY = platformStorageKey('core', 'flow_ui.llm_selection');

function _validSelection(value: unknown): LLMSelection | null {
    if (!isPlainRecord(value) || typeof value.provider !== 'string' || typeof value.model !== 'string') {
        return null;
    }
    return { provider: value.provider, model: value.model };
}

function _readSelectionMap(): Record<string, LLMSelection> {
    const stored = storageGetJson(LLM_SELECTION_STORAGE_KEY);
    if (stored === null) return {};
    if (!isPlainRecord(stored)) {
        throw new Error('platform-flow-ui: stored llm selection must be a map of flowId to {provider, model}');
    }
    // Legacy-форма {provider, model} одного глобального выбора — забывается:
    // потеря одного предпочтения дешевле, чем неявная миграция неизвестно на какого агента.
    if (typeof stored.provider === 'string' && typeof stored.model === 'string') {
        storageRemove(LLM_SELECTION_STORAGE_KEY);
        return {};
    }
    const map: Record<string, LLMSelection> = {};
    for (const [flowId, value] of Object.entries(stored)) {
        const selection = _validSelection(value);
        if (selection !== null) map[flowId] = selection;
    }
    return map;
}

/** Сохранённый выбор конкретного агента; null — модель компании по умолчанию. */
export function storedLlmSelection(flowId: string): LLMSelection | null {
    if (flowId.trim() === '') return null;
    return _readSelectionMap()[flowId] ?? null;
}

/**
 * Каталог моделей компании; сохранённый выбор, которого больше нет в каталоге, забывается.
 * Возвращает опции и валидный сохранённый выбор (null — модель компании по умолчанию).
 */
export function resolveLlmCatalogSelection(flowId: string, options: FlowUiModelOption[]): LLMSelection | null {
    const stored = storedLlmSelection(flowId);
    if (stored === null) return null;
    const known = options.some((option) =>
        option.selection.provider === stored.provider && option.selection.model === stored.model);
    if (!known) persistLlmSelection(flowId, null);
    return known ? stored : null;
}

/** `null` — модель компании по умолчанию (запись об агенте снимается). */
export function persistLlmSelection(flowId: string, selection: LLMSelection | null): void {
    if (flowId.trim() === '') return;
    const map = _readSelectionMap();
    if (selection === null) delete map[flowId];
    else map[flowId] = selection;
    if (Object.keys(map).length === 0) storageRemove(LLM_SELECTION_STORAGE_KEY);
    else storageSetJson(LLM_SELECTION_STORAGE_KEY, map);
}
