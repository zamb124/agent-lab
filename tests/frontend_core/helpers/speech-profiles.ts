import type { SpeechConnection, VoiceProviderItem } from '@platform/lib/events/resources/voice-company-providers.resource.js';

type Profile = Pick<VoiceProviderItem, 'kind' | 'provider'> & Partial<VoiceProviderItem>;

/** The Voice API always returns both the company's profiles and its Router connections. */
export function speechProfiles(
    company_id: string,
    items: readonly Profile[] = [],
    connections: readonly SpeechConnection[] = [],
) {
    return { company_id, items, connections };
}

export function speechConnection(): SpeechConnection {
    return { kind: 'tts', provider: 'custom:lab', label: 'Lab', model: 'voice-a' };
}
