import { isPlainRecord } from '../../events/payload.js';

export const LINNEX_LLM_PROVIDER = 'linnex_llm';
export const LINNEX_LLM_FREE_MODEL = 'free';

export function isModelIdentifier(value: unknown): value is string {
    return typeof value === 'string' && value.length > 0 && value.trim() === value && !/[\r\n]/.test(value);
}

/** Only an omitted pair delegates model choice. */
export function modelChoice(config: { provider?: unknown; model?: unknown }): 'inherit' | 'free' | 'fixed' | 'incomplete' {
    const { provider, model } = config;
    if (provider == null && model == null) return 'inherit';
    if (!isModelIdentifier(provider) || !isModelIdentifier(model)) return 'incomplete';
    return provider === LINNEX_LLM_PROVIDER && model === LINNEX_LLM_FREE_MODEL ? 'free' : 'fixed';
}

export type FallbackDraft = Record<string, unknown> & { provider?: string; model?: string };

export function fallbackDrafts(value: unknown): FallbackDraft[] {
    if (value == null) return [];
    if (!Array.isArray(value)) throw new Error('Expected a list of fallback models');
    return value.map((entry: unknown) => {
        if (!isPlainRecord(entry)) throw new Error('Expected a fallback model configuration');
        return entry;
    });
}

export function usesCompanyConnection(provider: unknown): boolean {
    return typeof provider === 'string' && provider.startsWith('custom:');
}

/** Pricing follows the connection. A provider model's name or :free suffix is not a tariff. */
export type StepRoute = 'byok' | 'managed' | 'free' | 'inherit' | 'choose';

export function stepRoute(provider: string, allowInheritance: boolean): StepRoute {
    if (!provider) return allowInheritance ? 'inherit' : 'choose';
    if (provider === LINNEX_LLM_PROVIDER) return 'free';
    return usesCompanyConnection(provider) ? 'byok' : 'managed';
}

export function matchesFallbackPayer(provider: string, companyPaid: boolean): boolean {
    return usesCompanyConnection(provider) === companyPaid;
}

export function completeFallbacks(entries: FallbackDraft[]): boolean {
    return entries.every(entry => isModelIdentifier(entry.provider) && isModelIdentifier(entry.model));
}

export type UnavailableReason = 'not_connected' | 'no_models' | 'disabled' | 'unavailable';

export interface CatalogOption {
    unavailableReason?: UnavailableReason;
    value: string;
    label: string;
}

/** A provider always has a display name, regardless of connection state. */
export function catalogProvider(item: unknown): CatalogOption {
    if (!isPlainRecord(item) || typeof item.label !== 'string' || !item.label.trim()) {
        throw new Error('AI catalog provider requires a label');
    }
    return catalogOption(item);
}

/** Individual model identifiers may be supplied without display metadata. */
export function catalogOption(item: unknown): CatalogOption {
    if (isModelIdentifier(item)) return { value: item, label: item };
    if (!item || typeof item !== 'object') throw new Error('AI catalog entry required');
    const value = 'value' in item ? item.value : undefined;
    if (!isModelIdentifier(value) || 'id' in item) throw new Error('AI catalog entry requires a single value');
    const label = 'label' in item && typeof item.label === 'string' && item.label.length > 0 ? item.label : value;
    const reason = 'unavailable_reason' in item ? item.unavailable_reason : null;
    if (reason == null) return { value, label };
    if (reason !== 'disabled' && reason !== 'unavailable' && reason !== 'not_connected' && reason !== 'no_models') {
        throw new Error('Unknown model availability reason');
    }
    return { value, label, unavailableReason: reason };
}

/** Voice can use its platform default. An explicit provider in a flow needs a model. */
export function requiresTaskModel(capability: string, provider: string): boolean {
    if (capability.startsWith('voice_')) return false;
    return !usesCompanyConnection(provider) || capability.startsWith('llm_')
        || capability === 'embedding' || capability === 'rerank';
}

export const PROVIDER_SETTINGS_PATH = '/ai-router/providers';

export function providerSettingsRoute(search: string) {
    const params = new URLSearchParams(search);
    const task = params.get('capability');
    const builtin = params.get('builtin');
    const providerId = params.get('provider');
    const focused = task !== null || builtin !== null || providerId !== null;
    const valid = !['capability', 'builtin', 'provider'].some(key => params.getAll(key).length > 1)
        && (providerId === null || (isModelIdentifier(providerId) && task === null && builtin === null))
        && (builtin === null || (isBuiltinProvider(builtin) && Boolean(task)))
        && task !== '';
    return { task, builtin, providerId, focused, valid };
}

export function providerSettingsPath(capability: string | null, provider = ''): string {
    const id = provider.startsWith('custom:') ? provider.slice('custom:'.length) : '';
    if (id) return PROVIDER_SETTINGS_PATH + '?provider=' + encodeURIComponent(id);
    if (!capability) return PROVIDER_SETTINGS_PATH;
    const params = new URLSearchParams({ capability });
    if (isBuiltinProvider(provider)) params.set('builtin', provider);
    return PROVIDER_SETTINGS_PATH + '?' + params.toString();
}

export function isBuiltinProvider(value: string): boolean {
    return isModelIdentifier(value) && value !== LINNEX_LLM_PROVIDER && !value.startsWith('custom:');
}
