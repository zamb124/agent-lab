/**
 * Кэш стартеров code-ноды из backend-каталога (`flows/code_templates`, category starter).
 *
 * Backend — источник правды контента; кэш нужен синхронным точкам: создание ноды
 * на canvas и переключение языка. Прогрев — в редакторе ноды и на canvas; хелпер
 * дедуплицирует параллельные загрузки. При недоступном backend точки используют
 * legacy-константы из flows-code-languages.js.
 */

export interface CodeStarterTemplate {
    code: string;
    parametersSchema: Record<string, unknown>;
}

type StartersByLanguage = Record<string, CodeStarterTemplate>;

let startersCache: StartersByLanguage | null = null;
let inflight: Promise<StartersByLanguage | null> | null = null;

const STARTER_LANGUAGES = Object.freeze(['python', 'javascript', 'typescript', 'go', 'csharp']);

function isPlainObject(value: unknown): value is Record<string, unknown> {
    return value !== null && typeof value === 'object' && !Array.isArray(value);
}

function parseStarterTemplate(raw: unknown): { language: string; template: CodeStarterTemplate } | null {
    if (!isPlainObject(raw)) {
        return null;
    }
    const code = raw.code;
    const language = raw.language;
    if (typeof code !== 'string' || code.trim().length === 0) {
        return null;
    }
    if (typeof language !== 'string' || language.length === 0) {
        return null;
    }
    const schema = isPlainObject(raw.parameters_schema) ? raw.parameters_schema : {};
    return { language, template: { code, parametersSchema: schema } };
}

/**
 * Загружает стартеры всех языков в кэш. Повторные вызовы — no-op, параллельные
 * вызовы делят один запрос. При ошибке сети кэш остаётся пустым, а следующий
 * вызов повторит попытку.
 * @param {(payload: Record<string, unknown>) => Promise<unknown>} runOp — run контроллера `flows/code_templates`
 */
export async function ensureCodeStartersLoaded(
    runOp: (payload: Record<string, unknown>) => Promise<unknown>,
): Promise<StartersByLanguage | null> {
    if (startersCache !== null) {
        return startersCache;
    }
    if (inflight !== null) {
        return inflight;
    }
    if (typeof runOp !== 'function') {
        throw new Error('ensureCodeStartersLoaded: runOp required');
    }
    inflight = (async () => {
        const collected: StartersByLanguage = {};
        try {
            const results = await Promise.all(
                STARTER_LANGUAGES.map((language) => runOp({ language, category: 'starter' })),
            );
            for (const result of results) {
                if (!isPlainObject(result) || !Array.isArray(result.templates)) {
                    throw new Error('code starters: templates required');
                }
                for (const raw of result.templates) {
                    const parsed = parseStarterTemplate(raw);
                    if (parsed !== null && !(parsed.language in collected)) {
                        collected[parsed.language] = parsed.template;
                    }
                }
            }
            if (Object.keys(collected).length === 0) {
                return null;
            }
            startersCache = collected;
            return startersCache;
        } catch (err) {
            return null;
        } finally {
            inflight = null;
        }
    })();
    return inflight;
}

/** Стартер языка из кэша или null, если кэш ещё не прогрет. */
export function backendStarterForLanguage(language: string): CodeStarterTemplate | null {
    if (startersCache === null) {
        return null;
    }
    const hit = startersCache[language];
    return hit !== undefined ? hit : null;
}

/** True, если код совпадает со стартером backend-каталога любого языка. */
export function isBackendStarterCode(code: unknown): boolean {
    if (typeof code !== 'string' || startersCache === null) {
        return false;
    }
    const trimmed = code.trim();
    return Object.values(startersCache).some((template) => template.code.trim() === trimmed);
}

/** True, если parameters_schema совпадает со schema стартера backend-каталога. */
export function isBackendStarterSchema(schema: unknown): boolean {
    if (!isPlainObject(schema) || startersCache === null) {
        return false;
    }
    const fingerprint = JSON.stringify(schema);
    return Object.values(startersCache).some(
        (template) => JSON.stringify(template.parametersSchema) === fingerprint,
    );
}
