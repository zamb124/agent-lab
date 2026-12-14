/** Выбор LLM-модели композера: каталог моделей компании + последний выбор в platform storage. */

import { isPlainRecord } from '../../events/payload.js';
import type { LLMSelection } from '../../a2a/contract.gen.js';
import { storageGetJson, storageRemove, storageSetJson } from '../../utils/platform-storage.js';
import { platformStorageKey } from '../../utils/storage-keys.js';
import type { FlowUiModelOption } from './model-registry.js';

/** Use the same profile boundary for local chat history and model preferences. */
export function chatProfileKey(server: string, company: string, user: string, ...parts: string[]): string {
    if (!server.trim() || !company.trim() || !user.trim()) return '';
    return JSON.stringify([server.replace(/\/+$/, ''), company, user, ...parts]);
}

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
        throw new Error('platform-flow-ui: stored llm selection must be a map of scoped conversation keys to {provider, model}');
    }
    const map: Record<string, LLMSelection> = {};
    for (const [dialogKey, value] of Object.entries(stored)) {
        const selection = _validSelection(value);
        if (selection !== null) map[dialogKey] = selection;
    }
    if (Object.keys(map).length === 0) storageRemove(LLM_SELECTION_STORAGE_KEY);
    return map;
}

/** Сохранённый выбор текущего диалога; null — автоматический выбор. */
export function storedLlmSelection(dialogKey: string): LLMSelection | null {
    if (dialogKey.trim() === '') return null;
    return _readSelectionMap()[dialogKey] ?? null;
}

/**
 * Каталог моделей компании; сохранённый выбор, которого больше нет в каталоге, забывается.
 * Возвращает опции и валидный сохранённый выбор (null — автоматический выбор).
 */
export function resolveLlmCatalogSelection(dialogKey: string, options: FlowUiModelOption[]): LLMSelection | null {
    const stored = storedLlmSelection(dialogKey);
    if (stored === null) return null;
    const known = options.some((option) =>
        option.selection.provider === stored.provider && option.selection.model === stored.model);
    if (!known) persistLlmSelection(dialogKey, null);
    return known ? stored : null;
}

/** `null` — автоматический выбор, удаляет предпочтение только текущего диалога. */
export function persistLlmSelection(dialogKey: string, selection: LLMSelection | null): void {
    if (dialogKey.trim() === '') return;
    const map = _readSelectionMap();
    if (selection === null) delete map[dialogKey];
    else map[dialogKey] = selection;
    if (Object.keys(map).length === 0) storageRemove(LLM_SELECTION_STORAGE_KEY);
    else storageSetJson(LLM_SELECTION_STORAGE_KEY, map);
}
