import { executeServerCommand, setViewport } from '@web/test-runner-commands';
import { CoreEvents, getPlatformBus } from '@platform/lib/events/index.js';
import { platformWs } from '@platform/lib/events/effects/ws.effect.js';
import { setDefaultI18nNamespace } from '@platform/lib/utils/i18n-namespace.js';
import {
    searchProvidersLoadOp, searchProviderPutOp, searchProviderOrderPutOp, searchProviderDeleteOp,
} from '@platform/lib/events/resources/search-providers.resource.js';
import { waitUntil, fixture, fixtureCleanup, html, expect, elementUpdated } from '../helpers/render.js';
import { ensureTokensLoaded, qs, shadow } from '../helpers/dom.js';
import { bootstrapTestBus, resetPlatformState } from '../helpers/reset.js';
import platformRu from '../../../../core/i18n/translations/ru/platform.json' with { type: 'json' };
import platformEn from '../../../../core/i18n/translations/en/platform.json' with { type: 'json' };
import ru from '../../../../core/i18n/translations/ru/frontend.json' with { type: 'json' };
import en from '../../../../core/i18n/translations/en/frontend.json' with { type: 'json' };
import { settingsLoadOp, settingsUpdateOp } from '../../../../apps/frontend/ui/events/resources/settings.resource.js';
import {
    llmModelScoresLoadOp, llmModelScoreUpsertOp, llmModelScoreDeleteOp, llmModelScoresRefreshCacheOp, llmModelScoresProbeProvidersOp,
} from '../../../../apps/frontend/ui/events/resources/llm-model-scores.resource.js';
import { FrontendSettingsPage } from '../../../../apps/frontend/ui/pages/settings/settings-page.js';

const original = platformWs.request;
const originalBackground = document.body.style.background;
describe('System model ranking', () => {
    afterEach(() => {
        document.body.style.background = originalBackground;
        delete document.documentElement.dataset.theme;
        platformWs.request = original;
        fixtureCleanup();
        resetPlatformState();
    });

    for (const [width, locale] of [[320, 'en'], [321, 'ru'], [390, 'ru'], [1200, 'en'], [1366, 'ru']] as const) {
        it(`separates quality from runtime evidence at ${width}px`, async () => {
            resetPlatformState();
            await setViewport({ width, height: 844 });
            setDefaultI18nNamespace('frontend');
            bootstrapTestBus({ factories: [
                settingsLoadOp, settingsUpdateOp, searchProvidersLoadOp, searchProviderPutOp,
                searchProviderOrderPutOp, searchProviderDeleteOp, llmModelScoresLoadOp, llmModelScoreUpsertOp,
                llmModelScoreDeleteOp, llmModelScoresRefreshCacheOp, llmModelScoresProbeProvidersOp,
            ] });
            await ensureTokensLoaded();
            document.body.style.background = 'var(--bg-primary)';
            const bus = getPlatformBus();
            document.documentElement.dataset.theme = width === 320 ? 'light' : 'dark';
            const base = {
                provider: 'openrouter', capability: 'llm_chat', enabled: true, availability: 'available',
                editorial_prior: 2, note: null, has_overlay_row: true, score: 52, intelligence_index: 50,
                agentic_index: 49, coding_index: 65, score_breakdown: { aa_intelligence: 50, base: 50, editorial_prior: 2, computed_score: 52 },
                updated_by_user_id: null, created_at: null, updated_at: null, cooldown_seconds: null,
                error_class: null, error_text: null, http_status: null,
            };
            const writes: unknown[] = [];
            platformWs.request = opts => {
                if (opts.type === 'frontend/llm_model_scores/upsert_requested') {
                    writes.push(opts.payload);
                    return Promise.resolve({ item: opts.payload, cache_rescore: {} });
                }
                if (opts.type === 'frontend/company_settings/get_requested') return Promise.resolve({
                    company_id: 'system', metadata: {}, name: 'System', monthly_budget: 0,
                });
                if (opts.type === 'search/providers/list_requested') return Promise.resolve({ providers: [] });
                if (opts.type !== 'frontend/llm_model_scores/list_requested') throw new Error(opts.type);
                const providers = ['openrouter', 'groq', 'requesty', 'mistral'].map((provider, index) => ({
                    diagnostics: {
                        spend: index === 3 ? 'unconfirmed' : 'confirmed',
                        route: index === 2 ? 'proxy' : 'direct', eligible: index === 3 ? 0 : 4, charge_review: 0,
                        expired: 0, privacy_blocked: 0, quota_wait_seconds: index === 2 ? 45 : 0,
                    },
                    provider, configured: true, availability: 'available', model_count: 4, blocked_model_count: 0,
                    cooldown_seconds: null, error_class: null, error_text: null, http_status: null,
                    last_probe: {
                        provider, probed_at: '2026-12-22T12:00:00Z', ok: index === 0,
                        error_class: index === 0 ? null : 'probe_denied', error_text: null,
                        http_status: index === 0 ? null : 403, smoke_model: 'nova/test',
                    },
                }));
                return Promise.resolve({ providers, items: [
                    { ...base, model_id: 'nova/atlas-70b', chat_health: 'measured', chat_samples: 41, chat_failures: 0, chat_p90_ms: 176 },
                    { ...base, score: 44, intelligence_index: 42, model_id: 'orbit/meridian-12b', chat_health: 'insufficient', chat_samples: 2, chat_failures: 0, chat_p90_ms: null },
                    { ...base, score: 41, model_id: 'atlas/sonata-32b-instruct', chat_health: 'measured', chat_samples: 68, chat_failures: 1, chat_p90_ms: 313 },
                    { ...base, score: 39, model_id: 'nova/lumen-8b', chat_health: 'measured', chat_samples: 36, chat_failures: 0, chat_p90_ms: 212 },
                    { ...base, score: 36, intelligence_index: 34, model_id: 'atlas/zenith-32b', chat_health: 'degraded', chat_samples: 30, chat_failures: 5, chat_p90_ms: 1260 },
                ] });
            };
            const page = await fixture<FrontendSettingsPage>(html`<frontend-settings-page ._activeTab=${'model_scoring'}></frontend-settings-page>`);
            expect(page).to.be.instanceOf(FrontendSettingsPage);
            const root = shadow(page);
            await waitUntil(() => root.querySelectorAll('.rank-row').length === 5);
            bus.dispatch(CoreEvents.I18N_LOCALE_LOADED, {
                locale, bundle: { ...bus.getState().i18n.translations[locale], platform: locale === 'ru' ? platformRu : platformEn, frontend: locale === 'ru' ? ru : en },
            }, { source: 'system' });
            bus.dispatch(CoreEvents.I18N_LOCALE_CHANGED, { locale, default_namespace: 'frontend' }, { source: 'system' });
            await waitUntil(() => bus.getState().i18n.locale === locale);
            await elementUpdated(page);
            const board = qs(root, '.ranking');
            await new Promise<void>(resolve => requestAnimationFrame(() => requestAnimationFrame(() => resolve())));
            const status = shadow(qs(root, 'llm-provider-status-strip'));
            const labels = (locale === 'ru' ? ru : en).settings_page.model_scoring;
            expect(qs(status, '[data-tone=success]').textContent).to.include(labels.probe_ok);
            expect(qs(status, '[data-tone=error]').textContent).to.include(labels.error_probe_denied);
            expect(status.textContent).not.to.include(labels.error_auth_rejected);
            expect(status.textContent).to.include(labels.quota_wait);
            expect(status.textContent).to.include(labels.spend_unconfirmed);
            expect(status.textContent).to.include('requesty');
            const editor = qs(root, '.inspector');
            expect(bus.getState().i18n.locale).to.equal(locale);
            expect(qs(board, "h2").textContent).to.include((locale === 'ru' ? ru : en).settings_page.model_scoring.title);
            expect(editor.textContent).to.include('176');
            expect(qs(board, '.rank-row[aria-pressed=true]').textContent).to.include('nova/atlas-70b');
            expect(board.textContent).not.to.include('model_scoring.');
            const button = qs(root, '[data-action=new-score]');
            const field = qs(root, '[data-field=search]');
            await elementUpdated(button);
            await elementUpdated(field);
            const realButton = qs(shadow(button), 'button');
            const realInput = qs(shadow(qs(shadow(field), 'platform-field-shell')), '.field-pill');
            expect(realButton.getBoundingClientRect().height).to.equal(realInput.getBoundingClientRect().height);
            expect(getComputedStyle(realButton).borderRadius).to.equal(getComputedStyle(realInput).borderRadius);
            expect(board.scrollWidth).to.be.at.most(width);
            const compact = qs(root, '.settings-sections').getBoundingClientRect().width > 0;
            const active = qs(root, compact ? '.settings-sections' : '.tab[data-active=true]').getBoundingClientRect();
            expect(active.height).to.be.greaterThan(0);
            expect(active.left).to.be.at.least(0);
            expect(active.right).to.be.at.most(width);
            const controlHeight = matchMedia('(pointer: coarse), (hover: none)').matches ? 48 : 44;
            expect(realButton.getBoundingClientRect().height).to.equal(controlHeight);
            for (const action of board.querySelectorAll('.rank-title platform-button')) {
                const inner = qs(shadow(action), 'button');
                expect(inner.getBoundingClientRect().height).to.equal(controlHeight);
                expect(inner.scrollWidth).to.be.at.most(inner.clientWidth);
                expect(inner.getBoundingClientRect().top).to.equal(realButton.getBoundingClientRect().top);
            }
            expect(getComputedStyle(realButton).borderRadius).to.equal(getComputedStyle(board).getPropertyValue('--radius-full').trim());
            await executeServerCommand('review-screenshot', {
                path: `/tmp/router-ranking-${width}.png`, x: 0, y: 0, width, height: 844,
            });
            if (width < 980) {
                expect(editor.getBoundingClientRect().height).to.equal(0);
                qs<HTMLElement>(root, '.rank-row').click();
                await elementUpdated(page);
            }
            if (width === 390) {
                editor.scrollIntoView({ block: 'center' });
                await executeServerCommand('review-screenshot', {
                    path: '/tmp/router-ranking-editor-390.png', x: 0, y: 0, width, height: 844,
                });
            }
            const measure = (selector: string) => {
                const control = qs(root, selector);
                return control.getBoundingClientRect().height;
            };
            expect(measure('[data-action=save-score]')).to.equal(realInput.getBoundingClientRect().height);
            const save = qs(shadow(qs(root, '[data-action=save-score]')), 'button');
            const formRadius = getComputedStyle(board).getPropertyValue('--control-radius').trim();
            expect(getComputedStyle(save).borderRadius).to.equal(formRadius);
            for (const name of ['editorial_prior', 'note']) {
                const input = qs(root, `[data-field=${name}]`);
                const shell = qs(shadow(qs(shadow(input), 'platform-field-shell')), '.field-pill');
                expect(shell.getBoundingClientRect().height).to.equal(realButton.getBoundingClientRect().height);
                expect(getComputedStyle(shell).borderRadius).to.equal(formRadius);
            }
            expect(editor.getBoundingClientRect().height).to.be.greaterThan(0);
            qs<HTMLElement>(editor, 'summary').click();
            expect(qs(editor, 'details').textContent).not.to.include('aa_intelligence');
            qs<HTMLElement>(root, '.score-filter button:last-child').click();
            await elementUpdated(page);
            expect(root.querySelectorAll('.rank-row')).to.have.length(1);
            if (width < 980) {
                qs<HTMLElement>(root, '.rank-row').click();
                await elementUpdated(page);
            }
            expect(editor.textContent).to.include('atlas/zenith-32b');
            qs<HTMLElement>(editor, 'platform-button[variant=ghost]').click();
            await elementUpdated(page);
            expect(editor.querySelector('[role=alert]')).to.exist;
            qs<HTMLElement>(editor, 'platform-button[variant=secondary]').click();
            await elementUpdated(page);
            expect(editor.querySelector('[role=alert]')).to.equal(null);
            qs(root, '[data-field=note]').dispatchEvent(new CustomEvent('change', { detail: { value: 'Check quota' } }));
            await elementUpdated(page);
            expect(qs(shadow(qs(editor, '[data-action=save-score]')), 'button').hasAttribute('disabled')).to.equal(false);
            qs<HTMLElement>(shadow(qs(editor, '[data-action=save-score]')), 'button').click();
            await waitUntil(() => writes.length === 1);
            expect(writes[0]).to.deep.equal({
                provider: 'openrouter', model_id: 'atlas/zenith-32b', capability: 'llm_chat',
                editorial_prior: 2, enabled: true, note: 'Check quota',
            });
            button.click();
            await elementUpdated(page);
            expect(root.querySelector('[data-field=model_id]')).to.exist;
            expect(board.scrollWidth).to.be.at.most(width);
            const edit = (name: string, value: string | number) =>
                qs(root, `[data-field=${name}]`).dispatchEvent(new CustomEvent('change', { detail: { value } }));
            edit('provider', 'openrouter');
            edit('model_id', 'nova/atlas-70b');
            await elementUpdated(page);
            expect(qs(shadow(qs(editor, '[data-action=save-score]')), 'button').hasAttribute('disabled')).to.equal(true);
            qs<HTMLElement>(editor, '[data-action=open-existing]').click();
            await elementUpdated(page);
            expect(editor.textContent).to.include('nova/atlas-70b');
            expect(root.querySelectorAll('.rank-row')).to.have.length(5);
            edit('editorial_prior', 6);
            await elementUpdated(page);
            expect(qs(editor, '[role=alert]').textContent).to.include('+5');
            expect(qs(shadow(qs(editor, '[data-action=save-score]')), 'button').hasAttribute('disabled')).to.equal(true);
            edit('search', 'lumen');
            await elementUpdated(page);
            expect(root.querySelectorAll('.rank-row')).to.have.length(1);
            expect(qs(root, '.rank-row').textContent).to.include('nova/lumen-8b');
            if (compact) {
                const sections = qs(root, '.settings-sections');
                for (const value of ['security', 'model_scoring']) {
                    sections.dispatchEvent(new CustomEvent('change', { detail: { value } }));
                    await elementUpdated(page);
                    expect(Boolean(root.querySelector('.ranking'))).to.equal(value === 'model_scoring');
                }
            }
        });
    }
});
