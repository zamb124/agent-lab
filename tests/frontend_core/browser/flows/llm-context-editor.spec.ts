/**
 * Smoke: platform-llm-context-editor — compact context policy editor.
 */

import { fixture, fixtureCleanup, html, expect, elementUpdated } from '../helpers/render.js';
import { executeServerCommand, setViewport } from '@web/test-runner-commands';
import { resetPlatformState, bootstrapTestBus } from '../helpers/reset.js';
import { collectFactories } from '@platform/lib/events/factories/register.js';
import { registerFactory } from '@platform/lib/events/factory-registry.js';
import { platformWs } from '@platform/lib/events/effects/ws.effect.js';
import { llmContextResolveParentOp } from '../../../../apps/flows/ui/events/resources/llm-context.resource.js';
import { renderResourceDefinitionEditor } from '../../../../apps/flows/ui/components/editor/flows-resource-definition-editor-surface.js';
import '../../../../core/frontend/static/lib/components/llm/llm-context-editor.js';
import { qs, qsa, shadow, type TestEl } from '../helpers/dom.js';

describe('platform-llm-context-editor', () => {
    let originalWsRequest: typeof platformWs.request;

    beforeEach(() => {
        resetPlatformState();
        registerFactory(llmContextResolveParentOp);
        const collected = collectFactories([llmContextResolveParentOp]);
        bootstrapTestBus({ slices: collected.slices, effects: [] });
        originalWsRequest = platformWs.request;
        platformWs.request = async (opts) => {
            if (opts.type === 'flows/llm_context/resolve_parent_requested') {
                return {
                    resolved: {
                        profile: 'standard',
                        mode: 'smart',
                        retrieval: { mode: 'hybrid' },
                        budget: 'medium',
                    },
                    profiles: ['standard'],
                    budgets: ['medium'],
                };
            }
            return originalWsRequest.call(platformWs, opts);
        };
    });

    afterEach(() => {
        platformWs.request = originalWsRequest;
        fixtureCleanup();
    });

    it('рендерит три базовых настройки', async () => {
        const el = await fixture<TestEl>(html`
            <platform-llm-context-editor
                .config=${{ profile: 'standard', retrieval: { mode: 'hybrid' }, budget: 'medium' }}
                .profiles=${['standard', 'enterprise']}
                .budgets=${['medium', 'enterprise']}
            ></platform-llm-context-editor>
        `);
        await elementUpdated(el);

        const fields = qsa(shadow(el), 'platform-field');
        expect(fields.length).to.equal(3);
        expect(fields[0]!.type).to.equal('enum');
        expect(fields[0]!.config.values.some((item: { value: string }) => item.value === 'enterprise')).to.equal(true);
        const offOption = fields[1]!.config.values.find((item: { value: string }) => item.value === 'off');
        expect(offOption).to.not.equal(undefined);
        expect(offOption.label).to.not.equal('off');
        expect(fields[2]!.config.values.some((item: { value: string }) => item.value === 'enterprise')).to.equal(true);
        expect(fields[2]!.value).to.equal('medium');
    });

    it('advanced открывает числовые поля и режимы сжатия/кэша', async () => {
        const el = await fixture<TestEl>(html`
            <platform-llm-context-editor .config=${{ retrieval: { top_k: 16, min_score: 0.7 } }}></platform-llm-context-editor>
        `);
        await elementUpdated(el);

        qs(shadow(el), 'glass-button').click();
        await elementUpdated(el);

        const fields = Array.from(qsa(shadow(el), 'platform-field'));
        expect(fields.length).to.equal(22);
        expect(fields.every((field) => typeof field.hint === 'string' && field.hint.length > 0)).to.equal(true);
        expect(fields.some((field) => field.type === 'integer' && (field as TestEl).value === 16)).to.equal(true);
        expect(fields.some((field) => field.type === 'number' && (field as TestEl).value === 0.7)).to.equal(true);
        expect(fields.filter((field) => field.type === 'integer')).to.have.lengthOf(12);
        expect(fields.filter((field) => field.type === 'boolean')).to.have.lengthOf(0);
    });

    it('advanced показывает effective значения для inherited числовых полей', async () => {
        const el = await fixture<TestEl>(html`
            <platform-llm-context-editor
                .config=${{}}
                .resolved=${{
                    profile: 'standard',
                    mode: 'smart',
                    retrieval: { mode: 'hybrid', top_k: 32, min_score: 0.65, rerank: true },
                    budget: { max_input_tokens: 128000, active_window_tokens: 20000 },
                    compaction: 'auto',
                    cache: 'auto',
                }}
            ></platform-llm-context-editor>
        `);
        await elementUpdated(el);

        qs(shadow(el), 'glass-button').click();
        await elementUpdated(el);

        const fields = Array.from(qsa(shadow(el), 'platform-field'));
        expect(fields.some((field) => field.placeholder === '32')).to.equal(true);
        expect(fields.some((field) => field.placeholder === '0.65')).to.equal(true);
        expect(fields.some((field) => field.placeholder === '128000')).to.equal(true);
        expect(fields.some((field) => field.placeholder === '20000')).to.equal(true);
    });

    it('advanced пишет точные token budget override без отдельного UI-контракта', async () => {
        const el = await fixture<TestEl>(html`
            <platform-llm-context-editor .config=${{ budget: 'large' }}></platform-llm-context-editor>
        `);
        await elementUpdated(el);

        let last = null;
        el.addEventListener('change', (e) => {
            last = (e as CustomEvent).detail.config;
        });

        el._setBudget('active_window_tokens', 12000);
        expect(last).to.deep.equal({ budget: { active_window_tokens: 12000 } });

        el.config = last;
        await elementUpdated(el);
        el._setBudget('active_window_tokens', null);
        expect(last).to.deep.equal({});

        el.config = last;
        await elementUpdated(el);
        el._onBudgetNumber('max_input_tokens')({ detail: { value: 0 } });
        expect(last).to.deep.equal({ budget: { max_input_tokens: 1 } });
    });

    it('не пропускает внутренний change поля наружу без detail.config', async () => {
        const el = await fixture<TestEl>(html`
            <platform-llm-context-editor .config=${{}}></platform-llm-context-editor>
        `);
        await elementUpdated(el);

        const seen: unknown[] = [];
        el.addEventListener('change', (e) => {
            seen.push((e as CustomEvent).detail);
            const cfg = (e as CustomEvent).detail && (e as CustomEvent).detail.config && typeof (e as CustomEvent).detail.config === 'object'
                ? (e as CustomEvent).detail.config
                : {};
            el.config = { ...cfg };
        });

        const field = qs(shadow(el), 'platform-field');
        field.dispatchEvent(new CustomEvent('change', {
            detail: { value: 'agent' },
            bubbles: true,
            composed: true,
        }));
        await elementUpdated(el);

        expect(seen).to.deep.equal([{ config: { profile: 'agent' } }]);
        expect(el.config).to.deep.equal({ profile: 'agent' });
        expect(qs(shadow(el), 'platform-field').value).to.equal('agent');
    });

    it('rerank включает hybrid retrieval, если поиск был выключен', async () => {
        const el = await fixture<TestEl>(html`
            <platform-llm-context-editor .config=${{ retrieval: { mode: 'off' } }}></platform-llm-context-editor>
        `);
        await elementUpdated(el);

        let last = null;
        el.addEventListener('change', (e) => {
            last = (e as CustomEvent).detail.config;
        });

        el._setRetrieval('rerank', true);

        expect(last).to.deep.equal({ retrieval: { mode: 'hybrid', rerank: true } });
    });

    it('advanced пишет rrf_k и freshness_weight в retrieval patch', async () => {
        const el = await fixture<TestEl>(html`
            <platform-llm-context-editor .config=${{ retrieval: { mode: 'hybrid' } }}></platform-llm-context-editor>
        `);
        await elementUpdated(el);

        qs(shadow(el), 'glass-button').click();
        await elementUpdated(el);

        let last = null;
        el.addEventListener('change', (e) => {
            last = (e as CustomEvent).detail.config;
        });

        el._onRetrievalNumber('rrf_k')({ detail: { value: 40 } });
        expect(last).to.deep.equal({ retrieval: { mode: 'hybrid', rrf_k: 40 } });

        el.config = last;
        await elementUpdated(el);
        el._onRetrievalNumber('freshness_weight')({ detail: { value: 0.2 } });
        expect(last).to.deep.equal({ retrieval: { mode: 'hybrid', rrf_k: 40, freshness_weight: 0.2 } });
    });

    it('resource surface роутит llm_context в специализированный редактор', async () => {
        const host = await fixture<TestEl>(html`
            <div>
                ${renderResourceDefinitionEditor(
                    { resource_id: 'ctx', resource_type: 'llm_context', name: 'Context', config: { profile: 'agent' } },
                    () => {},
                )}
            </div>
        `);
        await elementUpdated(host);

        const editor = qs(host!, 'flows-llm-context-resource-editor');
        expect(editor).to.not.be.null;
        await elementUpdated(editor);
        expect(qs(shadow(editor), 'platform-llm-context-editor')).to.not.be.null;
    });

    it('визуальный кадр: три базовых поля без дропдауна памяти', async () => {
        await setViewport({ width: 1360, height: 900 });
        const el = await fixture<TestEl>(html`
            <platform-llm-context-editor
                .config=${{ profile: 'standard', retrieval: { mode: 'hybrid' }, budget: 'medium' }}
                .resolved=${{
                    profile: 'standard',
                    mode: 'smart',
                    retrieval: { mode: 'hybrid' },
                    budget: 'medium',
                }}
                .profiles=${['standard', 'enterprise']}
                .budgets=${['medium', 'enterprise']}
            ></platform-llm-context-editor>
        `);
        await elementUpdated(el);

        // дропдауна памяти нет: ровно три базовых поля — профиль, retrieval, бюджет
        const fields = qsa(shadow(el), 'platform-field');
        expect(fields.length).to.equal(3);

        // прогрев вложенных platform-field: их shadow-контент рендерится после первого updated
        await new Promise((resolve) => setTimeout(resolve, 300));
        await elementUpdated(el);
        const box = el.getBoundingClientRect();
        expect(box.height).to.be.greaterThan(20);
        await executeServerCommand('review-screenshot', {
            path: 'artifacts/review/llm-context-editor-no-memory-dropdown.png',
            x: 0,
            y: Math.max(0, box.y),
            width: 1360,
            height: Math.min(box.height + 60, 900),
        });
    });

});
