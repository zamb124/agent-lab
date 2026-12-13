import en from '../../../../i18n/translations/en/platform.json' with { type: 'json' };
import ru from '../../../../i18n/translations/ru/platform.json' with { type: 'json' };
import { resolveFlowUILocale } from '../flow-ui/utils/text.js';
import { hasPlatformBus } from '../events/bus-singleton.js';
import type { PlatformElement } from '../platform-element/index.js';

export function viewerLabels() {
    return resolveFlowUILocale() === 'ru' ? ru : en;
}

export function documentLabel(host: PlatformElement, key: keyof typeof en.document_viewer, vars?: Record<string, string>): string {
    if (hasPlatformBus()) return host.t(`document_viewer.${key}`, vars, 'platform');
    return viewerLabels().document_viewer[key].replace(/\{(\w+)\}/g, (_, name: string) => {
        const value = vars?.[name];
        if (value === undefined) throw new Error(`document viewer: missing ${name}`);
        return value;
    });
}
