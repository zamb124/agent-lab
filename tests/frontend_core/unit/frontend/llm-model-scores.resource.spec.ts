import { describe, it, expect, beforeEach, afterEach } from 'vitest';
import { normalizeLlmModelScoreList } from '../../../../apps/frontend/ui/events/resources/llm-model-scores.resource.js';
import { resetFactories } from '../../helpers/factory-fixtures.js';

beforeEach(() => {
    resetFactories();
});

afterEach(() => {
    resetFactories();
});

function validItem() {
    return {
        provider: 'openrouter',
        model_id: 'meta/llama',
        in_auto: true, access: { origin: 'zero_price', context_length: 32768, restrictions: [] },
        capability: 'llm_chat',
        score: 12.5,
        chat_health: null, chat_samples: null, chat_failures: null, chat_p90_ms: null,
        enabled: true,
        editorial_prior: 0,
        note: null,
        has_overlay_row: false,
        intelligence_index: null,
        coding_index: null,
        agentic_index: null,
        score_breakdown: { heuristic: 12.5 },
        updated_by_user_id: null,
        created_at: null,
        updated_at: null,
        availability: 'available',
        cooldown_seconds: null,
        error_class: null,
        error_text: null,
        http_status: null,
    };
}

function validProvider() {
    return {
        provider: 'openrouter',
        configured: true,
        diagnostics: {
            version: 'b'.repeat(64), managed: false, key_count: 2, valid_until: '2027-01-03T00:00:00Z',
            quota: null, quota_required: false, quota_managed: false,
            spend: 'confirmed', route: 'direct_then_proxy', eligible: 1, charge_review: 0,
            expired: 0, privacy_blocked: 0, quota_wait_seconds: 0, daily_remaining: null,
        },
        availability: 'available',
        model_count: 1,
        blocked_model_count: 0,
        cooldown_seconds: null,
        error_class: null,
        error_text: null,
        http_status: null,
        last_probe: null,
    };
}

describe('normalizeLlmModelScoreList', () => {
    it('принимает полный list-контракт', () => {
        const normalized = normalizeLlmModelScoreList({
            items: [validItem()],
            providers: [validProvider()],
        });
        expect(normalized.items).toHaveLength(1);
        expect(normalized.providers).toHaveLength(1);
        expect(normalized.items[0]?.availability).toBe('available');
        expect(normalized.providers[0]?.provider).toBe('openrouter');
        expect(normalized.providers[0]?.diagnostics).toStrictEqual(validProvider().diagnostics);
    });

    it('keeps catalog discovery separate from Auto eligibility', () => {
        const item = validItem();
        const parse = (patch: Record<string, unknown>) => normalizeLlmModelScoreList({
            items: [{ ...item, ...patch }], providers: [validProvider()],
        });
        const access = { origin: 'zero_price', context_length: null, restrictions: ['window_missing', 'spend_unconfirmed'] };
        expect(parse({ access, in_auto: false }).items[0]).toMatchObject({ access, availability: 'available', in_auto: false });
        expect(() => parse({ access })).toThrow('Inconsistent Auto');
        expect(() => parse({ access: undefined })).toThrow('Missing model access');
        expect(() => parse({ access: { ...item.access, origin: 'unknown' } })).toThrow('Invalid model origin');
        expect(() => parse({ access: { ...item.access, context_length: 0 } })).toThrow('Invalid context window');
        expect(() => parse({ access: { ...item.access, restrictions: ['new_reason'] } })).toThrow('Invalid model restrictions');
        expect(() => parse({ availability: 'cooldown' })).toThrow('Inconsistent Auto');
        expect(() => parse({ enabled: false })).toThrow('Inconsistent Auto');
    });

    it('rejects missing diagnostics and invalid routing, spend or counters', () => {
        const provider = validProvider();
        const parse = (diagnostics: unknown) => normalizeLlmModelScoreList({
            items: [validItem()], providers: [{ ...provider, diagnostics }],
        });
        expect(() => parse({ ...provider.diagnostics, version: '' })).toThrow(/Invalid Free policy/);
        expect(() => parse({ ...provider.diagnostics, quota: {} })).toThrow(/Invalid Free quota/);
        expect(() => parse({ ...provider.diagnostics, key_count: -1 })).toThrow(/Invalid Free count/);
        expect(() => parse({ ...provider.diagnostics, daily_remaining: -1 })).toThrow(/Invalid Free count/);
        expect(() => parse({ ...provider.diagnostics, daily_remaining: 0, spend: 'automatic' })).not.toThrow();
        expect(() => parse(undefined)).toThrow(/Missing Free diagnostics/);
        expect(() => parse({ ...provider.diagnostics, route: 'unknown' })).toThrow(/Invalid Free route/);
        expect(() => parse({ ...provider.diagnostics, spend: 'unknown' })).toThrow(/Invalid Free spend/);
        expect(() => parse({ ...provider.diagnostics, eligible: -1 })).toThrow(/Invalid Free count/);
    });

    it('keeps chat evidence distinct from quality and rejects impossible counts', () => {
        const item = { ...validItem(), chat_health: 'degraded', chat_samples: 31, chat_failures: 5, chat_p90_ms: 432 };
        const payload = { items: [item], providers: [validProvider()] };
        expect(normalizeLlmModelScoreList(payload).items[0]).toMatchObject(item);
        item.chat_failures = 32;
        expect(() => normalizeLlmModelScoreList(payload)).toThrow('inconsistent');
    });

    it('бросает без providers', () => {
        expect(() => normalizeLlmModelScoreList({
            items: [validItem()],
        })).toThrow(/providers must be an array/);
    });

    it('отклоняет другую задачу и противоречивые измерения чата', () => {
        const parse = (patch: Record<string, unknown>) => normalizeLlmModelScoreList({
            items: [{ ...validItem(), ...patch }], providers: [validProvider()],
        });
        expect(() => parse({ capability: 'image_gen' })).toThrow(/expected llm_chat/);
        expect(() => parse({ chat_health: 'ok' })).toThrow(/unknown chat health/);
        expect(() => parse({ chat_health: 'measured', chat_samples: 20, chat_failures: 21 })).toThrow(/inconsistent/);
        expect(() => parse({ chat_p90_ms: 1 })).toThrow(/inconsistent/);
    });

    it('бросает без items', () => {
        expect(() => normalizeLlmModelScoreList({
            providers: [validProvider()],
        })).toThrow(/items must be an array/);
    });

    it('бросает без availability на item', () => {
        const item: { availability?: string } & Omit<ReturnType<typeof validItem>, 'availability'> = validItem();
        delete item.availability;
        expect(() => normalizeLlmModelScoreList({
            items: [item],
            providers: [validProvider()],
        })).toThrow(/availability is required/);
    });
});
