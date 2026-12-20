import { modelChoice } from '../../components/llm/model-choice.js';
import type { LLMSelection } from '../../a2a/contract.gen.js';
import { isPlainRecord } from '../../events/payload.js';

/** Модель каталога компании для пикера композера. */
export interface FlowUiModelOption {
    selection: LLMSelection;
    label: string;
}

interface RegistryOption {
    value: string;
    label: string;
}

/** Элемент каталога `registry/providers/values` и `registry/models/values`: строка или `{value, label, ...}`. */
function registryOption(item: unknown, kind: string): RegistryOption {
    if (typeof item === 'string' && item !== '') return { value: item, label: item };
    if (isPlainRecord(item) && typeof item.value === 'string' && item.value !== '' && typeof item.label === 'string') {
        return { value: item.value, label: item.label === '' ? item.value : item.label };
    }
    throw new Error(`flow-ui: registry ${kind} item must be a string or {value, label}`);
}

export function chatModelOptions(body: unknown): FlowUiModelOption[] {
    if (!isPlainRecord(body) || !Array.isArray(body.items)) {
        throw new Error('flow-ui: registry items must be an array');
    }
    const options: FlowUiModelOption[] = [];
    for (const group of body.items) {
        if (!isPlainRecord(group) || !Array.isArray(group.models)) {
            throw new Error('flow-ui: expected a provider with its models');
        }
        const provider = registryOption(group.provider, 'provider');
        for (const item of group.models) {
            const model = registryOption(item, 'model');
            const selection = { provider: provider.value, model: model.value };
            if (modelChoice(selection) === 'auto') continue;
            options.push({
                selection,
                label: body.items.length > 1 ? `${provider.label} · ${model.label}` : model.label,
            });
        }
    }
    return options;
}
