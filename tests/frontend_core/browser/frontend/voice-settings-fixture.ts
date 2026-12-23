import { speechProfiles } from '../../helpers/speech-profiles.js';

/** Ответы страницы голосовых настроек для активной компании тестовой сессии. */
export function voiceSettingsFetch(fallback: typeof fetch): typeof fetch {
    return async (input, init) => {
        const url = input instanceof Request ? input.url : String(input);
        if (url.endsWith('/voice-providers/catalog')) {
            return Response.json({
                stt_tts_provider_ids: ['inference', 'cloud_ru', 'mock'],
                cloud_ru_tts_models: ['openai/tts-1', 'openai/tts-1-hd'],
                cloud_ru_tts_voice_ids: ['alloy'],
                tts_inference_models: ['local-tts'],
                response_format_ids: ['mp3'], inference_tts_format_ids: ['pcm'],
            });
        }
        if (url.endsWith('/companies/co_1/voice-providers')) {
            return Response.json(speechProfiles('co_1'));
        }
        if (url.endsWith('/companies/co_1/pronunciation-rules')) {
            return Response.json({ items: [] });
        }
        return fallback(input, init);
    };
}
