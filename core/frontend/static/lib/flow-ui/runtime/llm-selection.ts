/** Выбор LLM-модели композера: каталог моделей компании + последний выбор в platform storage. */

import { isPlainRecord } from '../../events/payload.js';
import type { LLMSelection } from '../../a2a/contract.gen.js';
import { storageGetJson, storageRemove, storageSetJson } from '../../utils/platform-storage.js';
import { platformStorageKey } from '../../utils/storage-keys.js';
import type { FlowUiModelOption } from './flow-ui-client.js';

/** Последняя модель, выбранная в композере: следующий чат начинается с неё. */
const LLM_SELECTION_STORAGE_KEY = platformStorageKey('core', 'flow_ui.llm_selection');

export function storedLlmSelection(): LLMSelection | null {
    const stored = storageGetJson(LLM_SELECTION_STORAGE_KEY);
    if (stored === null) return null;
    if (!isPlainRecord(stored) || typeof stored.provider !== 'string' || typeof stored.model !== 'string') {
        throw new Error('platform-flow-ui: stored llm selection must be {provider, model}');
    }
    return { provider: stored.provider, model: stored.model };
}

/**
 * Каталог моделей компании; сохранённый выбор, которого больше нет в каталоге, забывается.
 * Возвращает опции и валидный сохранённый выбор (null — модель компании по умолчанию).
 */
export function resolveLlmCatalogSelection(options: FlowUiModelOption[]): LLMSelection | null {
    const stored = storedLlmSelection();
    const known = stored !== null && options.some((option) =>
        option.selection.provider === stored.provider && option.selection.model === stored.model);
    if (stored !== null && !known) storageRemove(LLM_SELECTION_STORAGE_KEY);
    return known ? stored : null;
}

/** `null` — модель компании по умолчанию. */
export function persistLlmSelection(selection: LLMSelection | null): void {
    if (selection === null) storageRemove(LLM_SELECTION_STORAGE_KEY);
    else storageSetJson(LLM_SELECTION_STORAGE_KEY, selection);
}
