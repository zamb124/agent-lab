import { catalogOption, catalogProvider, modelChoice, stepRoute, type StepRoute, type CatalogOption, type UnavailableReason } from './model-choice.js';
import type { ChatPreference } from './llm-selection.js';
import type { LLMSelection } from '../../a2a/contract.gen.js';
import { availableFirst, catalogChoice, flowUIText } from '../../flow-ui/utils/text.js';
import { isPlainRecord } from '../../events/payload.js';

export type ChatModelOption = {
    label: string;
    providerLabel?: string;
} & (
    { selection: LLMSelection; unavailableReason?: UnavailableReason }
    | { selection: null; providerId: string; unavailableReason: UnavailableReason }
);

/** A Yandex model URI starts with a folder id shared by the whole catalogue. */
export function modelDisplayName(model: string): string {
    return model.replace(/^(?:gpt|emb):\/\/[^/]+\/(?=.)/, '');
}

export function selectedModelOption(options: ChatModelOption[], selection: ChatPreference) {
    if (selection === 'invalid') return { selection: null, unavailableReason: 'incomplete' as const };
    if (!selection) return undefined;
    if (modelChoice(selection) === 'incomplete') {
        return { selection, label: selection.model || selection.provider, unavailableReason: 'unavailable' as const };
    }
    return options.find(option => option.selection
        ? sameSelection(option.selection, selection)
        : option.providerId === selection.provider) ?? {
        selection, label: modelDisplayName(selection.model), providerLabel: selection.provider, unavailableReason: 'unavailable' as const,
    };
}

function modelEntry(provider: CatalogOption, model: CatalogOption) {
    const reason = model.unavailableReason ?? provider.unavailableReason;
    return {
        selection: { provider: provider.value, model: model.value },
        label: model.label === model.value ? modelDisplayName(model.value) : model.label,
        providerLabel: provider.label,
        ...(reason ? { unavailableReason: reason } : {}),
    };
}

export function chatModelOptions(body: unknown): ChatModelOption[] {
    if (!isPlainRecord(body) || !Array.isArray(body.items)) {
        throw new Error('flow-ui: registry items must be an array');
    }
    const options: ChatModelOption[] = [];
    for (const group of body.items) {
        if (!isPlainRecord(group) || !Array.isArray(group.models)) {
            throw new Error('flow-ui: expected a provider with its models');
        }
        const provider = catalogProvider(group.provider);
        if (!group.models.length && provider.unavailableReason) {
            options.push({ selection: null, providerId: provider.value, label: provider.label, unavailableReason: provider.unavailableReason });
        }
        for (const item of group.models) {
            const option = modelEntry(provider, catalogOption(item));
            const choice = modelChoice(option.selection);
            if (choice === 'incomplete') throw new Error('flow-ui: incomplete model identifier');
            options.push(option);
        }
    }
    return options;
}

/** Explicit pins use the selected connection, independently of the company chat default. */
export function selectedPaymentRoute(options: ChatModelOption[], selection: ChatPreference) {
    if (!selection) return undefined;
    if (selection === 'invalid' || selectedModelOption(options, selection)?.unavailableReason) return 'unavailable' as const;
    return stepRoute(selection.provider, false);
}

export function modelPayment(selection: ChatPreference, locale: string) {
    if (selection === 'invalid' || (selection && modelChoice(selection) === 'incomplete')) return null;
    return paymentLabel(stepRoute(selection?.provider ?? '', true), locale);
}

export function modelOptionBadge(provider: string, locale: string, ownKey = false) {
    const payment = paymentLabel(ownKey ? 'byok' : stepRoute(provider, false), locale);
    if (!payment) return undefined;
    const tone = payment.route === 'free' ? 'success' : payment.route === 'managed' ? 'accent' : 'neutral';
    return { label: payment.label, hint: payment.hint, tone };
}

function paymentLabel(route: StepRoute, locale: string) {
    if (route === 'choose') return null;
    return {
        route,
        label: flowUIText(locale, `model_payment_${route}`),
        hint: flowUIText(locale, `model_payment_${route}_hint`),
    };
}

export interface ModelPickerItem {
    disabledReason?: string | undefined;
    provider?: string | undefined;
    providerId?: string | undefined;
    label: string;
    meta: string;
    hint?: boolean;
    selection: LLMSelection | null;
}

export function sameSelection(left: LLMSelection, right: LLMSelection | 'invalid'): boolean {
    return right !== 'invalid' && left.provider === right.provider && left.model === right.model;
}

export function describeModel(
    selection: LLMSelection | null, option: { label: string; unavailableReason?: UnavailableReason }, locale: string,
) {
    const choice = selection && modelChoice(selection);
    if (choice === 'incomplete') {
        return { label: option.label, disabledReason: flowUIText(locale, 'model_incomplete') };
    }
    const free = choice === 'free';
    return {
        label: free ? flowUIText(locale, 'model_free') : option.label,
        hint: free ? flowUIText(locale, 'model_free_hint') : undefined,
        disabledReason: free && option.unavailableReason === 'no_models'
            ? flowUIText(locale, 'model_free_empty') : catalogChoice(option, locale).disabledReason,
    };
}

export function chatPickerItems(options: ChatModelOption[], locale: string): ModelPickerItem[] {
    const items: ModelPickerItem[] = [{
        label: flowUIText(locale, 'model_default'),
        meta: flowUIText(locale, 'model_payment_inherit_hint'), hint: true, selection: null,
    }];
    for (const option of options) {
        const providerId = option.selection ? option.selection.provider : option.providerId;
        const provider = option.providerLabel ?? providerId;
        const { label, hint, disabledReason } = describeModel(option.selection, option, locale);
        const id = option.selection?.model;
        const meta = hint ?? (id && label !== modelDisplayName(id) ? `${provider} · ${id}` : provider);
        items.push({ label, meta, hint: !!hint, provider, providerId, selection: option.selection, disabledReason });
    }
    return items.sort(availableFirst);
}

/** Keep a blocked pin visible exactly once without changing the keyboard order of selectable rows. */
export function selectedPickerIndex(selected: ChatPreference, items: ModelPickerItem[]): number {
    if (selected === null) return items.findIndex(item => !item.selection && !item.disabledReason);
    const index = items.findIndex(item => item.selection && sameSelection(item.selection, selected));
    return items[index]?.disabledReason ? -1 : index;
}

export function chatPickerView(
    options: ChatModelOption[], selected: ChatPreference, locale: string,
    matches: ModelPickerItem[], searching: boolean, availableOnly: boolean,
) {
    const items = visiblePickerItems(matches, availableOnly);
    const invalid = selected === 'invalid';
    const selection = selected === 'invalid' ? null : selected;
    const option = selectedModelOption(options, selection);
    const chosen = option && 'label' in option ? option : undefined;
    const descriptionForModel = chosen && describeModel(selection, chosen, locale);
    const current = invalid ? flowUIText(locale, 'model_choose_another')
        : (chosen?.selection ? descriptionForModel?.label : selection?.model) ?? flowUIText(locale, 'model_default');
    const provider = chosen?.selection === null ? chosen.label : chosen?.providerLabel;
    const description = provider ? `${provider} · ${current}` : current;
    const reason = invalid ? flowUIText(locale, 'model_incomplete') : descriptionForModel?.disabledReason;
    const currentPayment = reason ? null : modelPayment(selected, locale);
    const paymentText = selection && currentPayment && modelChoice(selection) !== 'free' ? currentPayment.label : '';
    const lockedCount = matches.filter(item => !!item.disabledReason).length;
    const total = matches.filter(item => item.providerId).length;
    const providers = new Set(matches.map(item => item.providerId).filter(Boolean));
    const settingsProvider = searching
        ? (providers.size === 1 ? [...providers][0] : '') : selection?.provider;
    const showIssue = reason && !searching && !availableOnly;
    const enabledCount = items.length - (availableOnly ? 0 : lockedCount);
    const locked = items.slice(enabledCount).filter(item =>
        !showIssue || !selection || (item.selection
            ? !sameSelection(item.selection, selection)
            : item.providerId !== selection.provider));
    return {
        current, currentPayment, paymentText, description, reason, showIssue, settingsProvider,
        total, lockedCount, enabledCount, locked, items,
    };
}

export function visiblePickerItems(matches: ModelPickerItem[], availableOnly: boolean) {
    return availableOnly ? matches.filter(item => !item.disabledReason) : matches;
}
