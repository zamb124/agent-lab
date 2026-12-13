import { mapStarterCodeForLanguage, normalizeFlowCodeLanguage, starterCodeForLanguage } from './flows-code-languages.js';

/** New nodes have a deterministic body. Opening an editor never replaces a saved draft. */
export function getBlankCodeNodeConfig(language = 'python', profile: 'code' | 'map' = 'code') {
    const normalized = normalizeFlowCodeLanguage(language);
    const code = profile === 'map' ? mapStarterCodeForLanguage(normalized) : starterCodeForLanguage(normalized);
    return { code, language: normalized };
}
