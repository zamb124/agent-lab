import { html, nothing } from 'lit';
import type { PlatformElement } from '@platform/lib/platform-element/index.js';
import { providerSettingsPath } from '@platform/lib/components/llm/model-choice.js';
import { formatPlatformDateTime } from '@platform/lib/utils/format-platform-date.js';
import { formatBillingNumber, formatBillingRub } from '@platform/lib/utils/company-prices.js';
import {
    RouterMethodGroups, RouterMethodValues, type Money, type RouterChatProfile, type RouterDailyBudget, type RouterDailyLimit, type RouterKeyPolicy,
    type RouterImageParameter, type RouterMethod, type RouterProjectBudget, type RouterProjectCatalog, type RouterProjectMethod,
    type RouterRecipientChoice,
} from '@platform/lib/events/wire/frontend.gen.js';
import { isPlainRecord } from '@platform/lib/events/payload.js';
import { requireUtcInstant } from '@platform/lib/utils/instant.js';

export const MAX_ROUTER_MODELS = 256;
const methods = new Set<string>(RouterMethodValues);
const profileLabels = {
    text_chat_v1: 'api_key_modal.fixed_version',
    function_chat_v1: 'api_key_modal.function_version',
    vision_chat_v1: 'api_key_modal.vision_version',
} as const satisfies Record<RouterChatProfile, string>;

function isChatProfile(value: unknown): value is RouterChatProfile {
    return typeof value === 'string' && Object.hasOwn(profileLabels, value);
}

export function routerLimitWindow(host: PlatformElement, locale: string, project: RouterProjectBudget) {
    return host.t('router_limits.shared', { reset: formatPlatformDateTime(project.managed.resets_at, locale) });
}

/** Show the same server quote before and after opening a key draft. */
export function routerOfferTerms(host: PlatformElement, locale: string, offer: RouterProjectMethod, linkProviders = false, choice?: string) {
    const { maximum_token_rub, maximum_usd, project_check, publication } = offer;
    const pin = choice && publication?.choices?.find(row => row.choice_id === choice);
    const amount = maximum_token_rub != null
        ? formatBillingRub(maximum_token_rub, locale)
        : maximum_usd != null
            ? formatBillingNumber(maximum_usd, locale) + ' USD'
            : null;
    return html`
        ${publication ? html`
            <small data-publication>${host.t(profileLabels[publication.profile], { version: publication.version })}</small>
            ${pin ? html`<small data-recipient>${pin.provider}${pin.connection_label ? ' · ' + pin.connection_label : ''}</small>` : html`
            <small>${host.t('api_key_modal.providers')}</small>
            ${publication.providers.map((id, rank) => html`<small data-recipient>
                <span>${rank + 1}.</span>
                ${linkProviders ? html`<a href=${providerSettingsPath('llm_chat', id)}>${id}</a>` : id}
            </small>`)}`}
        ` : nothing}
        ${amount ? html`<small data-hold>${host.t('api_key_modal.hold')} ${amount}</small>` : nothing}
        ${project_check !== 'within_limit' ? html`<small class="notice" data-check=${project_check}>
            ${host.t('api_key_modal.' + project_check)}
        </small>` : nothing}
    `;
}

function isRouterMethod(value: unknown): value is RouterMethod {
    return typeof value === 'string' && methods.has(value);
}

function recipientChoices(raw: unknown, providers: string[], publicationId: string, byok: boolean): RouterRecipientChoice[] {
    if (!Array.isArray(raw) || raw.length > 32) throw new TypeError('Invalid Router choices');
    const ids = new Set([publicationId]);
    const labels = new Set<string>();
    const choices = raw.map((entry: unknown): RouterRecipientChoice => {
        if (!isPlainRecord(entry)) throw new TypeError('Invalid Router recipient');
        const { choice_id, provider, connection_label } = entry;
        if (typeof choice_id !== 'string' || !/^[0-9a-f]{64}$/.test(choice_id) || ids.has(choice_id)
            || typeof provider !== 'string' || !providers.includes(provider)
            || (connection_label != null && (!byok || typeof connection_label !== 'string'
                || !connection_label.trim() || [...connection_label].length > 128))) {
            throw new TypeError('Invalid Router recipient');
        }
        ids.add(choice_id);
        const name = JSON.stringify([provider, connection_label ?? null]);
        if (labels.has(name)) throw new TypeError('Ambiguous Router recipient');
        labels.add(name);
        return { choice_id, provider, connection_label };
    });
    if (providers.some(provider => !choices.some(c => c.provider === provider && !c.connection_label))
        || (providers.length === 1 && !choices.some(c => c.connection_label))) {
        throw new TypeError('Incomplete Router recipients');
    }
    return choices;
}

function readImageParameter(name: string, rule: unknown): RouterImageParameter {
    if (isPlainRecord(rule)) {
        const { type, min, max, values } = rule;
        if (type === 'boolean') return { type };
        if (type === 'range' && typeof min === 'number' && typeof max === 'number'
            && Number.isSafeInteger(min) && Number.isSafeInteger(max) && min >= 0 && max >= min) {
            const range: RouterImageParameter = { type, min, max };
            for (const key of ['min_edge', 'max_pixels'] as const) {
                const limit = rule[key];
                if (limit == null) continue;
                if (name !== 'image' || typeof limit !== 'number' || !Number.isSafeInteger(limit) || limit <= 0) {
                    throw new TypeError('Invalid source image limits');
                }
                range[key] = limit;
            }
            return range;
        }
        if (type === 'enum' && Array.isArray(values) && values.length
            && values.every(value => typeof value === 'string' && value.length)) return { type, values };
    }
    throw new TypeError('Invalid Router image parameter');
}

/** All query words may match across different fields of one offer. */
export function routerOfferSearch(query: string) {
    const terms = query.toLowerCase().split(/\s+/).filter(Boolean);
    return (...fields: string[]) => {
        if (!terms.length) return true;
        const text = fields.join(' ').toLowerCase();
        return terms.every(term => text.includes(term));
    };
}

export function readRouterCatalog(row: RouterProjectCatalog): RouterProjectCatalog {
    const { project_id } = row;
    if (typeof project_id !== 'string' || !project_id) throw new TypeError('Missing Router project');
    const ids = new Set<string>();
    function models(value: unknown, byok: boolean) {
        if (!isPlainRecord(value)) throw new TypeError('Invalid Router catalog');
        return Object.fromEntries(Object.entries(value).map(([id, raw]) => {
            if (!id || !Array.isArray(raw) || !raw.length) throw new TypeError('Invalid Router model');
            const seen = new Set<RouterMethod>();
            const allowed = raw.map((item: unknown): RouterProjectMethod => {
                if (!isPlainRecord(item) || !isRouterMethod(item.method) || seen.has(item.method)
                    || typeof item.offer_id !== 'string' || !/^[0-9a-f]{64}$/.test(item.offer_id)
                    || typeof item.provider !== 'string' || !item.provider || item.provider === 'custom:'
                ) throw new TypeError('Invalid Router connection');
                const custom = item.provider.startsWith('custom:');
                const task = item.byok_task;
                if ((task != null && (custom || typeof task !== 'string' || !/^[a-z_]+$/.test(task)))
                    || (custom || task != null) !== byok) throw new TypeError('Invalid Router billing mode');
                if (ids.has(item.offer_id)) throw new TypeError('Duplicate Router offer');
                ids.add(item.offer_id);
                seen.add(item.method);
                const { project_check } = item;
                const maximum_token_rub = item.maximum_token_rub === null ? null : money(item.maximum_token_rub);
                const maximum_usd = item.maximum_usd === null ? null : money(item.maximum_usd);
                if (byok ? maximum_token_rub !== null || maximum_usd !== null
                    : (maximum_token_rub === null) === (maximum_usd === null)) {
                    throw new TypeError('Invalid Router reservation');
                }
                if (project_check !== 'within_limit' && project_check !== 'pending_rate'
                    && project_check !== 'project_daily_limit_exceeded' && project_check !== 'project_byok_quota_exceeded') {
                    throw new TypeError('Invalid Router project check');
                }
                if ((project_check === 'pending_rate') !== (maximum_usd !== null)
                    || (byok && project_check === 'project_daily_limit_exceeded')
                    || (!byok && project_check === 'project_byok_quota_exceeded')) {
                    throw new TypeError('Inconsistent Router project check');
                }
                const { method, provider, provider_label, image_parameters, publication } = item;
                if (typeof provider_label !== 'string' || !provider_label.trim() || [...provider_label].length > 255) {
                    throw new TypeError('Invalid Router provider name');
                }
                const size = item.context_length;
                if (size != null && (typeof size !== 'number' || !Number.isSafeInteger(size) || size <= 0
                    || RouterMethodGroups[method] !== 'llm_chat' || custom)) {
                    throw new TypeError('Invalid Router context length');
                }
                const route: RouterProjectMethod = {
                    offer_id: item.offer_id, method, provider, byok_task: task ?? null, provider_label,
                    context_length: size ?? null, project_check, maximum_token_rub, maximum_usd,
                };
                if (publication != null) {
                    if (!isPlainRecord(publication) || method !== 'chat/completions' || raw.length !== 1
                        || typeof publication.publication_id !== 'string' || !/^[0-9a-f]{64}$/.test(publication.publication_id)
                        || !isChatProfile(publication.profile)
                        || typeof publication.version !== 'string' || !publication.version.trim()
                        || !Array.isArray(publication.providers) || !publication.providers.length
                        || publication.providers.length > 16 || publication.providers[0] !== provider
                        || publication.providers.some((id: unknown) => typeof id !== 'string' || !id.trim())
                        || new Set(publication.providers).size !== publication.providers.length) {
                        throw new TypeError('Invalid Router publication');
                    }
                    route.publication = {
                        publication_id: publication.publication_id, profile: publication.profile,
                        version: publication.version, providers: publication.providers,
                        choices: recipientChoices(publication.choices, publication.providers, publication.publication_id, byok),
                    };
                }
                if (image_parameters == null) return route;
                if ((method !== 'images/generations' && method !== 'images/edits') || !isPlainRecord(image_parameters)) {
                    throw new TypeError('Invalid Router image settings');
                }
                return {
                    ...route,
                    image_parameters: Object.fromEntries(Object.entries(image_parameters)
                        .map(([name, rule]) => [name, readImageParameter(name, rule)])),
                };
            });
            return [id, allowed] as const;
        }));
    }
    const budget = readRouterProject(row.budget);
    if (budget.project_id !== project_id) throw new TypeError('Router budget belongs to another project');
    return { project_id, budget, byok: models(row.byok, true), managed: models(row.managed, false) };
}

export function readRouterPolicy(policy: RouterKeyPolicy): RouterKeyPolicy {
    const { project_id, billing_mode, grants, daily_limit_rub, expires_at } = policy;
    if (!project_id || typeof project_id !== 'string' || !['byok', 'managed'].includes(billing_mode)
        || !isPlainRecord(grants) || !Object.keys(grants).length || Object.keys(grants).length > MAX_ROUTER_MODELS
        || (daily_limit_rub != null && (billing_mode !== 'managed'
            || !Number.isFinite(Number(daily_limit_rub)) || Number(daily_limit_rub) <= 0))) {
        throw new TypeError('Invalid Router policy');
    }
    for (const [model, allowed] of Object.entries(grants)) {
        if (!model || !Array.isArray(allowed) || !allowed.length || !allowed.every(isRouterMethod)
            || new Set(allowed).size !== allowed.length) throw new TypeError('Invalid Router grant');
    }
    const { publications } = policy;
    if (publications != null && (!isPlainRecord(publications) || !Object.keys(publications).length
        || Object.entries(publications).some(([model, id]) => !Object.hasOwn(grants, model)
            || grants[model]?.length !== 1 || grants[model]?.[0] !== 'chat/completions'
            || typeof id !== 'string' || !/^[0-9a-f]{64}$/.test(id)))) {
        throw new TypeError('Invalid Router publication grant');
    }
    return { project_id, billing_mode, grants, daily_limit_rub, expires_at: requireUtcInstant(expires_at),
        ...(publications ? { publications } : {}) };
}

function money(value: unknown): Money {
    if ((typeof value !== 'string' && typeof value !== 'number') || String(value).trim() === ''
        || !Number.isFinite(Number(value)) || Number(value) < 0) throw new TypeError('Invalid Router amount');
    return value;
}

export function readRouterBudget(budget: RouterDailyBudget): RouterDailyBudget {
    return {
        charged_rub: money(budget.charged_rub), held_rub: money(budget.held_rub),
        remaining_rub: budget.remaining_rub === null ? null : money(budget.remaining_rub),
        resets_at: requireUtcInstant(budget.resets_at),
    };
}

export function limitInput(amount: RouterDailyLimit | null | undefined) {
    const value = String(amount ?? '');
    return /e-/i.test(value) ? Number(value).toFixed(8) : value;
}

export function validDailyAmount(input: string) {
    return /^\d{1,10}(?:[.,]\d{1,8})?$/.test(input) && Number(input.replace(',', '.')) > 0;
}

export function readRouterProject(project: RouterProjectBudget): RouterProjectBudget {
    const { project_id, revision, updated_by, updated_at, managed_daily_limit_rub, byok_daily_requests, byok_admissions, byok_remaining } = project;
    if (typeof project_id !== 'string' || !project_id || !Number.isSafeInteger(revision) || revision < 0
        || (revision === 0 ? updated_by !== null || updated_at !== null
            : typeof updated_by !== 'string' || !updated_by.trim() || typeof updated_at !== 'string')
        || !Number.isSafeInteger(byok_admissions) || byok_admissions < 0
        || (byok_remaining !== null && (!Number.isSafeInteger(byok_remaining) || byok_remaining < 0))
        || (byok_daily_requests !== null && (!Number.isSafeInteger(byok_daily_requests) || byok_daily_requests <= 0))
        || (byok_daily_requests === null) !== (byok_remaining === null)
        || (managed_daily_limit_rub !== null && Number(money(managed_daily_limit_rub)) <= 0)
        || (managed_daily_limit_rub === null) !== (project.managed.remaining_rub === null)) {
        throw new TypeError('Invalid Router project budget');
    }
    return { project_id, revision, managed_daily_limit_rub, byok_daily_requests, byok_admissions, byok_remaining,
        updated_by, updated_at: updated_at === null ? null : requireUtcInstant(updated_at),
        managed: readRouterBudget(project.managed) };
}
