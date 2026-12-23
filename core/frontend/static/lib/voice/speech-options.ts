import { isPlainRecord } from '../events/payload.js';

function ids(catalog: unknown, key: string): string[] {
    if (!isPlainRecord(catalog)) return [];
    const values = catalog[key];
    if (values === undefined) return [];
    if (!Array.isArray(values) || !values.every(item => typeof item === 'string')) {
        throw new Error(`Invalid voice catalog field ${key}`);
    }
    return [...new Set<string>(values)];
}

export function speechProviders(catalog: unknown): string[] {
    return ids(catalog, 'stt_tts_provider_ids').filter(id => id !== 'mock');
}

export function speechModels(catalog: unknown, kind: string, provider: string): string[] {
    switch (provider) {
        case 'inference': return ids(catalog, `${kind}_inference_models`);
        case 'cloud_ru': return ids(catalog, `cloud_ru_${kind}_models`);
        default: return [];
    }
}

export function synthesisFormats(catalog: unknown, provider: string): string[] {
    return ids(catalog, provider === 'inference' ? 'inference_tts_format_ids' : 'response_format_ids');
}

export function synthesisVoices(catalog: unknown, provider: string, model: unknown): string[] {
    if (provider && provider !== 'inference') return ids(catalog, `${provider}_tts_voice_ids`);
    if (!isPlainRecord(catalog) || !Array.isArray(catalog.tts_inference_voice_hints)) return [];
    const voices = new Set<string>();
    for (const hint of catalog.tts_inference_voice_hints) {
        if (!isPlainRecord(hint) || (model && hint.api_model_id !== model)) continue;
        for (const id of ids(hint, 'voice_ids')) voices.add(id);
    }
    return [...voices].sort();
}

export function synthesisRates(catalog: unknown): number[] {
    if (!isPlainRecord(catalog) || !Array.isArray(catalog.tts_sample_rate_ids)) return [];
    return catalog.tts_sample_rate_ids.filter((rate): rate is number => Number.isInteger(rate) && rate > 0);
}
