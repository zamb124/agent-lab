/**
 * Дефолтный конфиг новой code-ноды: тот же контракт, что у inline tool —
 * isolated code-runner вызывает экспорт/функцию run(args, state).
 */

import { normalizeFlowCodeLanguage, starterCodeForLanguage } from './flows-code-languages.js';
import { backendStarterForLanguage } from './flows-code-starters.js';

/**
 * Код новой code-ноды: живой backend-стартер при прогретом кэше,
 * иначе legacy-заглушка — редактор ноды обновит её при первом открытии.
 * @returns {string}
 */
export function getBlankCodeNodeCode(language = 'python') {
    const normalized = normalizeFlowCodeLanguage(language);
    const backend = backendStarterForLanguage(normalized);
    return backend !== null ? backend.code : starterCodeForLanguage(normalized);
}

/** @returns {{ code: string, language: string, parameters_schema?: Record<string, unknown> }} */
export function getBlankCodeNodeConfig(language: string = 'python') {
    const normalized = normalizeFlowCodeLanguage(language);
    const backend = backendStarterForLanguage(normalized);
    if (backend !== null) {
        return {
            code: backend.code,
            language: normalized,
            parameters_schema: backend.parametersSchema,
        };
    }
    return {
        code: starterCodeForLanguage(normalized),
        language: normalized,
    };
}
