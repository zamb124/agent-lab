import { translate } from '../events/effects/i18n.effect.js';
import { getPlatformBus, hasPlatformBus } from '../events/bus-singleton.js';

/**
 * Текст ошибки границы: `platform:errors.<error_code>` или `errors.unknown`.
 *
 * @param {string} errorCode
 * @param {Record<string, string|number|boolean>|null|undefined} errorParams
 * @returns {string}
 */
export function formatPlatformError(errorCode: string, errorParams?: Record<string, string | number | boolean> | null): string {
    if (typeof errorCode !== 'string' || errorCode.length === 0) {
        throw new Error('formatPlatformError: errorCode required');
    }
    const params: Record<string, string | number | boolean> = {
        ...(errorParams && typeof errorParams === 'object' && !Array.isArray(errorParams)
            ? errorParams
            : {}),
        code: errorCode,
    };
    if (!hasPlatformBus()) {
        return errorCode;
    }
    const i18nState = getPlatformBus().getState().i18n;
    // Список разделов приходит от сервиса без привязки к языку его процесса.
    if (typeof params.change_groups === 'string') {
        params.changes = params.change_groups.split(',').map(group =>
            translate(i18nState, `error_sections.${errorCode}.${group}`, null, 'platform'),
        ).join(', ');
    }
    const named = translate(i18nState, `errors.${errorCode}`, params, 'platform');
    if (named !== `errors.${errorCode}`) {
        return named;
    }
    return translate(i18nState, 'errors.unknown', params, 'platform');
}
