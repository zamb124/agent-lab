import type { Money, RouterDailyBudget, RouterKeyPolicy, RouterMethod, RouterProjectBudget, RouterProjectCatalog } from '@platform/lib/events/wire/frontend.gen.js';
import { isPlainRecord } from '@platform/lib/events/payload.js';
import { requireUtcInstant } from '@platform/lib/utils/instant.js';

const methods: Record<RouterMethod, true> = {
    'chat/completions': true, responses: true, messages: true, generateContent: true,
    streamGenerateContent: true, embeddings: true, rerank: true, 'images/generations': true,
    'images/edits': true, 'audio/speech': true, 'audio/transcriptions': true,
};
export const ROUTER_METHODS = Object.keys(methods);

export function routerMethods(value: unknown): RouterMethod[] {
    if (!Array.isArray(value) || !value.every((v: unknown): v is RouterMethod =>
        typeof v === 'string' && Object.hasOwn(methods, v))) {
        throw new TypeError('Invalid Router methods');
    }
    return value;
}

export function readRouterCatalog(row: RouterProjectCatalog): RouterProjectCatalog {
    const { project_id } = row;
    if (typeof project_id !== 'string' || !project_id) throw new TypeError('Missing Router project');
    function models(value: unknown) {
        if (!isPlainRecord(value)) throw new TypeError('Invalid Router catalog');
        return Object.fromEntries(Object.entries(value).map(([id, raw]) => {
            const allowed = routerMethods(raw);
            if (!id || !allowed.length) throw new TypeError('Invalid Router model');
            return [id, allowed] as const;
        }));
    }
    return { project_id, byok: models(row.byok), managed: models(row.managed) };
}

export function readRouterPolicy(policy: RouterKeyPolicy): RouterKeyPolicy {
    const { project_id, billing_mode, models, daily_limit_rub, expires_at } = policy;
    if (!project_id || typeof project_id !== 'string' || !['byok', 'managed'].includes(billing_mode)
        || !Array.isArray(models) || !models.length || !models.every(m => typeof m === 'string' && m)
        || (daily_limit_rub != null && (billing_mode !== 'managed'
            || !Number.isFinite(Number(daily_limit_rub)) || Number(daily_limit_rub) <= 0))) {
        throw new TypeError('Invalid Router policy');
    }
    const allowed = routerMethods(policy.methods);
    if (!allowed.length) throw new TypeError('Missing Router methods');
    return { project_id, billing_mode, models, methods: allowed, daily_limit_rub, expires_at: requireUtcInstant(expires_at) };
}

function money(value: Money): Money {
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

export function validDailyAmount(input: string) {
    return /^\d{1,10}(?:[.,]\d{1,8})?$/.test(input) && Number(input.replace(',', '.')) > 0;
}

export function readRouterProject(project: RouterProjectBudget): RouterProjectBudget {
    const { project_id, revision, managed_daily_limit_rub, byok_daily_requests, byok_admissions, byok_remaining } = project;
    if (typeof project_id !== 'string' || !project_id || !Number.isSafeInteger(revision) || revision < 0
        || !Number.isSafeInteger(byok_admissions) || byok_admissions < 0
        || (byok_remaining !== null && (!Number.isSafeInteger(byok_remaining) || byok_remaining < 0))
        || (byok_daily_requests !== null && (!Number.isSafeInteger(byok_daily_requests) || byok_daily_requests <= 0))
        || (byok_daily_requests === null) !== (byok_remaining === null)
        || (managed_daily_limit_rub !== null && Number(money(managed_daily_limit_rub)) <= 0)
        || (managed_daily_limit_rub === null) !== (project.managed.remaining_rub === null)) {
        throw new TypeError('Invalid Router project budget');
    }
    return { project_id, revision, managed_daily_limit_rub, byok_daily_requests, byok_admissions, byok_remaining,
        managed: readRouterBudget(project.managed) };
}
