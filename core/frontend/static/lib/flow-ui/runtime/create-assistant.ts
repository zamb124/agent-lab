import { isPlainRecord } from '../../events/payload.js';
import type { AssistantCreateRequest } from '../../events/wire/flows.gen.js';

/** REST mirror for a signed-in standalone client without the SPA event bus. */
export async function createCompanyAssistant(host: string, apiKey: string, payload: AssistantCreateRequest) {
    const response = await fetch(new URL('/flows/api/v1/flows/assistants', host), {
        method: 'POST', redirect: 'error', credentials: 'omit',
        headers: { Authorization: `Bearer ${apiKey}`, 'Content-Type': 'application/json' },
        body: JSON.stringify(payload),
    });
    if (!response.ok) throw new Error(`Create assistant: HTTP ${response.status}`);
    const result: unknown = await response.json();
    if (!isPlainRecord(result) || typeof result.flow_id !== 'string' || !result.flow_id.trim()
        || typeof result.name !== 'string' || !result.name.trim()
        || (result.description !== null && typeof result.description !== 'string')) {
        throw new Error('Create assistant: invalid response');
    }
    return {
        flow_id: result.flow_id, name: result.name, description: result.description,
        hidden: false, store_card_image_url: null,
    };
}
