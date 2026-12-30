/**
 * Smoke: platform-llm-context-editor — compact context policy editor.
 */

import { fixture, fixtureCleanup, html, expect, elementUpdated, waitUntil } from '../helpers/render.js';
import { executeServerCommand, setViewport } from '@web/test-runner-commands';
import { bootstrapLocalizedTestBus } from '../helpers/reset.js';
import { platformWs } from '@platform/lib/events/effects/ws.effect.js';
import { contextEstimateOp } from '@platform/lib/events/resources/flows-context-estimate.resource.js';
import { llmContextResolveParentOp } from '@platform/lib/events/resources/flows-llm-context.resource.js';
import { renderResourceDefinitionEditor } from '../../../../apps/flows/ui/components/editor/flows-resource-definition-editor-surface.js';
import '../../../../core/frontend/static/lib/components/llm/llm-context-editor.js';
import { ensureTokensLoaded, loadStylesheet, qs, qsa, shadow, type TestEl } from '../helpers/dom.js';

describe('platform-llm-context-editor', () => {
    let originalWsRequest: typeof platformWs.request;

    beforeEach(async () => {
        await ensureTokensLoaded();
        await loadStylesheet('/core/frontend/static/assets/css/reset.css');
        await bootstrapLocalizedTestBus('flows', { factories: [llmContextResolveParentOp, contextEstimateOp] });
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
        expect(fields.length).to.equal(21);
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

    for (const width of [390, 840]) {
        it(`синтетический пример • ${width}px • не сохраняет настройки, устаревшие цифры исчезают`, async () => {
            await setViewport({ width, height: 1100 });
            const calls: unknown[] = [];
            platformWs.request = async opts => {
                if (opts.type !== 'flows/llm_context/estimate_requested') throw new Error(opts.type);
                calls.push(opts.payload);
                if (calls.length > 1) return { before: 43000, after: 13241, input_limit: 13500,
                    calls: 4, instructions: 230, history: 42000, schemas: 770, tools: 0 };
                return { before: 12492, after: 7063, input_limit: 12384, instructions: 166, schemas: 640,
                    history: 4306, tools: 7380, memory: 120, retained: 21, tool_changes: 9, applied: ['trim'] };
            };
            const el = await fixture<TestEl>(html`
                <platform-llm-compaction-editor .config=${{ summary: { keep_last_messages: 0, model: 'current' } }}
                    .sampleModel=${{ context_length: 24576, input_token_limit: 14000, output_token_limit: 1536, max_tokens: 768 }}
                    locked .resolved=${{ mode: 'window', compaction: 'auto', budget: {
                        max_input_tokens: 32000, output_reserve_tokens: 2000, reasoning_reserve_tokens: 1000, safety_buffer_tokens: 1000,
                    }, summary: { model: 'company', max_calls: 8 }, rules: [
                        { id: 'trim', action: 'trim_results', when: [[{ metric: 'input_percent', value: 60 }]] },
                    ] }}>
                </platform-llm-compaction-editor>`);
            const root = shadow(el);
            qs(root, 'glass-button').click();
            await elementUpdated(el);
            qs(root, '.sample glass-button').click();
            await waitUntil(() => Boolean(root.querySelector('.report')));
            expect(calls).to.have.lengthOf(1);
            expect(calls[0]).to.deep.include({ window: 24576, input_cap: 14000, output_cap: 1536, summary_window: 4096, scenario: 'tools' });
            expect(calls[0]).to.have.deep.nested.property('policy.summary',
                { model: 'company', max_calls: 8, keep_last_messages: 0 });
            expect(el.scrollWidth).to.be.at.most(el.clientWidth + 1);
            await executeServerCommand('review-screenshot', {
                path: `artifacts/review/context-estimate-${width}.png`, x: 0, y: 0, width, height: 1070,
            });
            qs(root, '.sample platform-field').dispatchEvent(new CustomEvent('change', { detail: { value: 'file' } }));
            await elementUpdated(el);
            expect(root.querySelector('.report')).to.equal(null);
            expect(calls).to.have.lengthOf(1);
            qs(root, '.sample platform-field').dispatchEvent(new CustomEvent('change', { detail: { value: 'document' } }));
            await elementUpdated(el);
            const fields = qsa(root, '.sample platform-field');
            expect(fields).to.have.lengthOf(4);
            if (!fields[2] || !fields[3]) throw new Error('Missing input/output fields');
            fields[2].dispatchEvent(new CustomEvent('change', { detail: { value: 12000 } }));
            fields[3].dispatchEvent(new CustomEvent('change', { detail: { value: 1024 } }));
            await elementUpdated(el);
            qs(root, '.sample glass-button').click();
            await waitUntil(() => Boolean(root.querySelector('.report')));
            expect(calls[1]).to.deep.include({ scenario: 'document', input_cap: 12000, output_cap: 1024, requested_output: 768 });
            const report = qs(root, '.report');
            expect(report.textContent).to.contain('Исходный текст');
            expect(report.textContent).to.contain('Запросов к модели');
            expect(report.textContent).not.to.contain('Вызовов сводки');
            expect(el.scrollWidth).to.be.at.most(el.clientWidth + 1);
            await executeServerCommand('review-screenshot', {
                path: `artifacts/review/context-document-preview-${width}.png`, x: 0, y: 0, width, height: 1070,
            });
            Object.assign(el, { sampleModel: { context_length: 4096, max_tokens: 300 } });
            await elementUpdated(el);
            expect(root.querySelector('.report')).to.equal(null);
            qs(root, '.sample glass-button').click();
            await waitUntil(() => calls.length === 3);
            expect(calls[2]).to.deep.include({ window: 4096 });
        });
    }

    for (const width of [390, 840]) {
        it(`сжатие • правила и наследование • ${width}px`, async () => {
            await setViewport({ width, height: 1100 });
            const rules = [
                { id: 'tool', action: 'trim_results', when: [[{ metric: 'input_percent', value: 60 }]], keep_waves: 2, target_percent: 50 },
                { id: 'summary', action: 'summarize', when: [[{ metric: 'input_percent', value: 80 }], [{ metric: 'turns', value: 24 }]], target_percent: 65 },
            ];
            const el = await fixture<TestEl>(html`
                <platform-llm-context-editor .config=${{ profile: 'standard' }}
                    .summaryModels=${[{ provider: { value: 'custom:team', label: 'Team' }, models: ['summary-v1'] }]}
                    .resolved=${{ profile: 'off', compaction: 'off', rules, document_max_calls: 24,
                        origins: { rules: 'flow', keep_last_messages: 'company', document_max_calls: 'company' },
                        profile_options: { standard: { compaction: 'auto',
                            budget: { max_input_tokens: 12288, output_reserve_tokens: 1024, safety_buffer_tokens: 256 },
                        } },
                        summary: { keep_last_messages: 6, max_output_tokens: 640 } }}>
                </platform-llm-context-editor>`);
            const panel = qs(shadow(el), 'platform-llm-compaction-editor');
            el.addEventListener('change', (event) => {
                el.config = (event as CustomEvent).detail.config;
            });
            await elementUpdated(panel);
            qs(shadow(panel), 'glass-button').click();
            await elementUpdated(panel);
            await document.fonts.ready;
            expect(qs(shadow(panel), 'h4').textContent).to.equal('История и сжатие');
            expect(qsa(shadow(panel), '.rule').length).to.equal(3);
            expect(qs(shadow(panel), '[role="meter"]').getAttribute('aria-valuenow')).to.equal(String(100 * 11008 / 12288));
            expect(qs(shadow(panel), '.budget').textContent?.replace(/\D/g, '')).to.contain('11008');
            expect(panel.scrollWidth).to.be.at.most(panel.clientWidth + 1);
            await executeServerCommand('review-screenshot', {
                path: `artifacts/review/context-rules-${width}.png`, x: 0, y: 0, width, height: 1070,
            });
            const control = qs(shadow(panel), 'platform-segmented-control');
            const change = (field: Element, value: unknown) =>
                field.dispatchEvent(new CustomEvent('change', { detail: { value }, bubbles: true, composed: true }));
            change(control, 'auto');
            await elementUpdated(el);
            await elementUpdated(panel);
            const number = qs(shadow(panel), 'platform-field[type="integer"]');
            expect(number.hint).to.be.oneOf(['От компании', 'From company']);
            change(number, 0);
            await elementUpdated(el);
            expect(el.config).to.deep.equal({ profile: 'standard', compaction: 'auto', summary: { keep_last_messages: 0 } });
            await elementUpdated(panel);
            const model = qs(shadow(panel), 'platform-field[type="enum"]');
            const selection = ['custom:team', 'summary-v1'];
            const custom = model.config.values.find((row: { value: string }) => row.value === JSON.stringify(selection));
            expect(custom.badge.tone).to.equal('neutral');
            const pricing = () => qs(shadow(panel), 'platform-price-chip');
            expect(pricing().capability).to.equal('llm_summarize');
            change(model, 'company');
            await elementUpdated(el);
            await elementUpdated(panel);
            expect(pricing().modelRoute).to.equal('inherit');
            change(model, JSON.stringify(selection));
            await elementUpdated(el);
            expect(el.config.summary).to.deep.equal({ keep_last_messages: 0, model: { provider: 'custom:team', model: 'summary-v1' } });
            await elementUpdated(panel);
            expect(pricing().modelRoute).to.equal('byok');
            qs(shadow(panel), '.rule glass-button').click();
            await elementUpdated(panel);
            change(qs(shadow(panel), '.rule platform-field[type="boolean"]'), false);
            await elementUpdated(el);
            expect(el.config.rules[0].enabled).to.equal(false);
            expect(rules[0]).not.to.have.property('enabled');
            const section = qs(shadow(panel), '.documents');
            section.scrollIntoView({ block: 'center', behavior: 'instant' });
            await elementUpdated(panel);
            expect(section.scrollWidth).to.be.at.most(section.clientWidth + 1);
            const rect = section.getBoundingClientRect();
            await executeServerCommand('review-screenshot', {
                path: `artifacts/review/context-documents-${width}.png`,
                x: 0, y: Math.max(0, rect.top - 20), width, height: rect.height + 40,
            });
            const mode = qs(shadow(panel), '.documents platform-segmented-control');
            const cap = qs(shadow(panel), '.documents platform-field');
            change(cap, 500);
            await elementUpdated(el);
            await elementUpdated(panel);
            expect(el.config.document_max_calls).to.equal(128);
            change(mode, 'whole');
            await elementUpdated(el);
            await elementUpdated(panel);
            expect(el.config.document_strategy).to.equal('whole');
            expect(shadow(panel).querySelector('.documents platform-field')).to.equal(null);
            expect(el.config.compaction).to.equal('auto');
            change(mode, 'inherit');
            await elementUpdated(el);
            expect(el.config).not.to.have.property('document_strategy');
            await elementUpdated(panel);
            change(qs(shadow(panel), '.documents platform-field'), '');
            await elementUpdated(el);
            expect(el.config).not.to.have.property('document_max_calls');
            expect(el.config.rules[1].when).to.deep.equal(rules[1]?.when);
            await elementUpdated(panel);
            expect(panel.scrollWidth).to.be.at.most(panel.clientWidth + 1);
        });
    }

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
