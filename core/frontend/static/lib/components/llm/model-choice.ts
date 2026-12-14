/** The empty route and Linnex Auto both delegate model choice to the agent. */
export const LINNEX_LLM_PROVIDER = 'linnex_llm';
export const LINNEX_LLM_AUTO_MODEL = 'auto';

export function modelChoice(config: { provider?: unknown; model?: unknown }): 'auto' | 'fixed' | 'incomplete' {
    const provider = typeof config.provider === 'string' ? config.provider.trim() : '';
    const model = typeof config.model === 'string' ? config.model.trim() : '';
    if ((!provider || provider === LINNEX_LLM_PROVIDER) && (!model || model === LINNEX_LLM_AUTO_MODEL)) return 'auto';
    return provider && model ? 'fixed' : 'incomplete';
}
