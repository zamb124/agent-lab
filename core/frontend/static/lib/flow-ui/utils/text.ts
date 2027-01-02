/** Встроенный виджет переводит свой интерфейс автономно. Текст автора остаётся без изменений. */
import type { UnavailableReason } from '../../components/llm/model-choice.js';
import { readStoredUiLocale } from '../../utils/i18n-initial-locale.js';
import en from '../../../../../i18n/translations/en/flow_ui.json' with { type: 'json' };
import ru from '../../../../../i18n/translations/ru/flow_ui.json' with { type: 'json' };

const FLOW_UI_TEXT = { ru, en } satisfies Record<FlowUILocale, Record<keyof typeof ru | keyof typeof en, string>>;

export type FlowUILocale = 'ru' | 'en';

export function resolveFlowUILocale(locale?: string | null, doc: Document | undefined = globalThis.document): FlowUILocale {
    const explicit = locale?.trim().toLowerCase();
    const tag = explicit && explicit !== 'auto' ? explicit
        : readStoredUiLocale(doc) || doc?.documentElement?.lang?.trim() || globalThis.navigator?.language;
    return tag && /^ru(?:-|$)/i.test(tag) ? 'ru' : 'en';
}

/** Подпись кнопки отправки оператора; для обычного профиля — ``null`` (composer_send). */
export function hitlComposerSendLabel(locale: string, mode?: string | null): string | null {
    if (mode === undefined || mode === null) return null;
    if (mode === 'single_reply') return flowUIText(locale, 'hitl_submit_single_reply');
    if (mode === 'takeover') return flowUIText(locale, 'hitl_submit_takeover');
    throw new Error(`flow-ui: unsupported HITL mode ${JSON.stringify(mode)}`);
}

export function catalogChoice<T extends { unavailableReason?: UnavailableReason }>(option: T, locale: string): T & { disabledReason?: string } {
    return option.unavailableReason
        ? { ...option, disabledReason: flowUIText(locale, 'model_' + option.unavailableReason) }
        : option;
}

type ModelAvailability = { disabledReason?: string | undefined };

export const availableFirst = (a: ModelAvailability, b: ModelAvailability): number =>
    Number(!!a.disabledReason) - Number(!!b.disabledReason);

export function catalogChoices<T extends { unavailableReason?: UnavailableReason }>(items: T[], locale: string) {
    return items.map(item => catalogChoice(item, locale)).sort(availableFirst);
}

const translated = (locale: string, key: string, fallback: string): string =>
    Object.hasOwn(FLOW_UI_TEXT.ru, key) ? flowUIText(locale, key) : fallback;

export function flowUISkillTitle(locale: string, id: string, fallback = id): string {
    const name = translated(locale, 'skill_title_' + id.replaceAll('-', '_'), fallback);
    return flowUIText(locale, 'assistant_skill', { name });
}

export function flowUIField(locale: string, field: string): string {
    if (field === 'code') return flowUIText(locale, 'decision_code');
    return translated(locale, 'decision_field_' + field, field.replaceAll('_', ' '));
}

export function flowUIFieldValue(locale: string, field: string, value: string): string {
    const group = field === 'item_state' || field === 'terminal_state' ? 'state'
        : field === 'link_permission' ? 'permission' : field;
    return translated(locale, `decision_value_${group}_${value}`, value);
}

export function flowUIToolTitle(locale: string, name: string): string {
    if (name === 'search') return flowUIText(locale, 'assistant_search');
    const key = 'tool_title_' + name;
    if (Object.hasOwn(FLOW_UI_TEXT.ru, key)) return flowUIText(locale, key);
    return flowUIText(locale, 'assistant_tool', { name: name.replaceAll('_', ' ') });
}

export function flowUIText(locale: string, key: string, vars?: Record<string, string>): string {
    const bundle: Record<string, string> = FLOW_UI_TEXT[locale.toLowerCase().startsWith('ru') ? 'ru' : 'en'];
    const template = bundle[key];
    if (typeof template !== 'string') throw new Error(`flow-ui: unknown text key ${key}`);
    if (!vars) return template;
    return template.replace(/\{(\w+)\}/g, (match, name) => {
        const value = vars[name];
        if (typeof value !== 'string') throw new Error(`flow-ui: text ${key} missing variable ${name}`);
        return value;
    });
}
