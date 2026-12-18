/** The empty route and Linnex Auto both delegate model choice to the agent. */
export const LINNEX_LLM_PROVIDER = 'linnex_llm';
export const LINNEX_LLM_AUTO_MODEL = 'auto';

export function modelChoice(config: { provider?: unknown; model?: unknown }): 'auto' | 'fixed' | 'incomplete' {
    const provider = typeof config.provider === 'string' ? config.provider.trim() : '';
    const model = typeof config.model === 'string' ? config.model.trim() : '';
    if ((!provider || provider === LINNEX_LLM_PROVIDER) && (!model || model === LINNEX_LLM_AUTO_MODEL)) return 'auto';
    return provider && model ? 'fixed' : 'incomplete';
}

export interface CatalogOption {
    value: string;
    label: string;
}

/** Providers and models are either ids or labeled entries in the AI catalog. */
export function catalogOption(item: unknown): CatalogOption {
    if (typeof item === 'string' && item.length > 0) return { value: item, label: item };
    if (!item || typeof item !== 'object') throw new Error('AI catalog entry required');
    const value = 'value' in item && typeof item.value === 'string' && item.value.length > 0
        ? item.value : 'id' in item ? item.id : null;
    if (typeof value !== 'string' || !value) throw new Error('AI catalog entry requires an id');
    const label = 'label' in item && typeof item.label === 'string' && item.label.length > 0 ? item.label : value;
    return { value, label };
}

/** Auto already clears a pinned model on the virtual provider. */
export function modelEnumConfig(provider: string, values: CatalogOption[]) {
    return { values, allowBlank: provider !== LINNEX_LLM_PROVIDER };
}
