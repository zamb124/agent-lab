/**
 * Parent LLM context resolve — platform → company → resource (без node).
 * Для placeholders «Наследовать (…)» в platform-llm-context-editor.
 */

import { createAsyncOp } from '../index.js';
import type { LlmContextResolveParentResponse } from '../wire/flows.gen.js';

export const llmContextResolveParentOp = createAsyncOp<LlmContextResolveParentResponse>({
    name: 'flows/llm_context_resolve_parent',
    readOnly: true,
    silent: true,
    transport: 'ws',
    wsTimeoutMs: 15_000,
    commandType: 'flows/llm_context/resolve_parent_requested',
    restMirror: { method: 'POST', path: '/flows/api/v1/llm-context/resolve-parent' },
});

declare module '../factory-registry.js' {
    interface PlatformFactoryRegistry {
        'flows/llm_context_resolve_parent': typeof llmContextResolveParentOp;
    }
}
