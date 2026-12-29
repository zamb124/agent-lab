/** Выбор LLM-модели композера: каталог моделей компании + последний выбор в platform storage. */

import { isModelIdentifier } from './model-choice.js';
import { isPlainRecord } from '../../events/payload.js';
import type { LLMSelection } from '../../a2a/contract.gen.js';
import { storageGetJson, storageRemove, storageSetJson } from '../../utils/platform-storage.js';
import { llmSelectionKey } from '../../utils/chat-storage.js';

/** Use the same profile boundary for local chat history and model preferences. */
export function chatProfileKey(server: string, company: string, user: string, ...parts: string[]): string {
    if (!server.trim() || !company.trim() || !user.trim()) return '';
    return JSON.stringify([server.replace(/\/+$/, ''), company, user, ...parts]);
}

export type ChatPreference = LLMSelection | null | 'invalid';

export function parseLlmSelection(value: unknown): LLMSelection | null {
    if (!isPlainRecord(value) || Object.keys(value).length !== 2) return null;
    const { provider, model } = value;
    if (!isModelIdentifier(provider) || !isModelIdentifier(model)) return null;
    return { provider, model };
}

export function modelPickerSelection(event: Event): LLMSelection | null {
    if (!(event instanceof CustomEvent) || !isPlainRecord(event.detail)) {
        throw new Error('flow-ui conversation: model-select detail must be an object');
    }
    const selection = parseLlmSelection(event.detail.selection);
    if (!selection && event.detail.selection !== null) throw new Error('flow-ui conversation: invalid model selection');
    return selection;
}

function readSelectionMap(): Record<string, unknown> {
    const stored = storageGetJson(llmSelectionKey);
    if (stored === null) return {};
    if (!isPlainRecord(stored)) throw new Error('platform-flow-ui: invalid model preferences');
    return stored;
}

/** Only an absent record delegates. An invalid value must be explicitly replaced or cleared. */
export function storedLlmSelection(dialogKey: string): ChatPreference {
    if (!dialogKey) return null;
    const map = readSelectionMap();
    if (!Object.hasOwn(map, dialogKey)) return null;
    return parseLlmSelection(map[dialogKey]) ?? 'invalid';
}

export function persistLlmSelection(dialogKey: string, selection: LLMSelection | null): void {
    if (!dialogKey) return;
    const map = readSelectionMap();
    if (selection === null) delete map[dialogKey];
    else {
        if (!parseLlmSelection(selection)) throw new Error('platform-flow-ui: invalid model selection');
        map[dialogKey] = selection;
    }
    if (Object.keys(map).length === 0) storageRemove(llmSelectionKey);
    else storageSetJson(llmSelectionKey, map);
}
