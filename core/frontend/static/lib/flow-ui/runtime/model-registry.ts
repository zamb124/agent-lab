import { modelChoice } from '../../components/llm/model-choice.js';
import type { LLMSelection } from '../../a2a/contract.gen.js';
import { isPlainRecord } from '../../events/payload.js';

/** Модель каталога компании для пикера композера. */
export interface FlowUiModelOption {
    selection: LLMSelection;
    label: string;
}

export interface RegistryOption {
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

export function registryValues(body: unknown, kind: 'providers' | 'models'): RegistryOption[] {
    if (!isPlainRecord(body) || !Array.isArray(body.items)) {
        throw new Error(`flow-ui: registry ${kind} items must be an array`);
    }
    return body.items.map((item: unknown) => registryOption(item, kind));
}

export async function chatModelOptions(
    load: (kind: 'providers' | 'models', query: Record<string, string>) => Promise<RegistryOption[]>,
): Promise<FlowUiModelOption[]> {
    const providers = await load('providers', {});
    const options: FlowUiModelOption[] = [];
    for (const provider of providers) {
        const models = await load('models', { provider: provider.value });
        for (const model of models) {
            const selection = { provider: provider.value, model: model.value };
            if (modelChoice(selection) === 'auto') continue;
            options.push({
                selection,
                label: providers.length > 1 ? `${provider.label} · ${model.label}` : model.label,
            });
        }
    }
    return options;
}
