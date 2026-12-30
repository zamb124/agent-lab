import { CoreEvents, getPlatformBus } from '@platform/lib/events/index.js';
import type { BillingQuotes, BillingRate } from '@platform/lib/events/wire/frontend.gen.js';

export function prices(company: string, amount: string): BillingQuotes {
    const stt: BillingRate = {
        key: 'stt', state: 'free', amount: '0', example_quantity: 120, example_total: '0',
    };
    return {
        usd_conversion: null, company_id: company, user_id: 'reader', company_name: company, plan: 'basic', currency: 'RUB',
        model_routes: { llm_chat: 'free' }, default_retrieval: { semantic: true, rerank: true }, rerank_models: {}, sandbox_remaining_ms: 10000, speech_sources: { stt: 'inference' },
        rates: [
            { key: 'room', state: 'paid', amount: '0.015', example_quantity: 20, example_total: '0.30' },
            { key: 'recording', state: amount === '0' ? 'free' : 'paid', amount, example_quantity: 20,
                example_total: amount === '0' ? '0' : '1.50' },
            { key: 'capture', state: 'paid', amount: '0.03', example_quantity: 10, example_total: '0.30' },
            stt,
        ],
        provider_options: {
            inference: [stt],
            cloud_ru: [{ key: 'stt', state: 'paid', amount: '0.012', example_quantity: 120, example_total: '1.44' }],
        },
    };
}

export function voicePrices(company: string): BillingQuotes {
    const data = prices(company, '0');
    const free: BillingRate = { key: 'vad', state: 'free', amount: '0', example_quantity: null, example_total: null };
    data.rates.push(free, { ...free, key: 'tts' });
    data.speech_sources.tts = 'inference';
    data.speech_sources.vad = 'inference';
    return data;
}

export function signIn(company: string): void {
    getPlatformBus().dispatch(CoreEvents.AUTH_USER_LOADED, { user: { id: 'reader', company_id: company } });
}
