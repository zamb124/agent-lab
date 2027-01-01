import { createAsyncOp } from '../index.js';
import type { ContextEstimate } from '../wire/flows.gen.js';

export const contextEstimateOp = createAsyncOp<ContextEstimate>({
    name: 'flows/llm_context_estimate',
    readOnly: true,
    silent: true,
    transport: 'ws',
    wsTimeoutMs: 15_000,
    commandType: 'flows/llm_context/estimate_requested',
    restMirror: { method: 'POST', path: '/flows/api/v1/llm-context/estimate' },
});

declare module '../factory-registry.js' {
    interface PlatformFactoryRegistry {
        'flows/llm_context_estimate': typeof contextEstimateOp;
    }
}
