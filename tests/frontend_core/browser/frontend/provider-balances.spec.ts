import { executeServerCommand, sendKeys, sendMouse, setViewport } from '@web/test-runner-commands';
import { CoreEvents, getPlatformBus } from '@platform/lib/events/index.js';
import { platformWs, WsTransportError } from '@platform/lib/events/effects/ws.effect.js';
import { setDefaultI18nNamespace } from '@platform/lib/utils/i18n-namespace.js';
import {
    searchProvidersLoadOp, searchProviderPutOp, searchProviderOrderPutOp, searchProviderDeleteOp,
} from '@platform/lib/events/resources/search-providers.resource.js';
import { waitUntil, fixture, fixtureCleanup, html, expect, nextFrame } from '../helpers/render.js';
import { ensureTokensLoaded, qs, shadow, settleAnimations } from '../helpers/dom.js';
import { bootstrapTestBus, resetPlatformState } from '../helpers/reset.js';
import platformRu from '../../../../core/i18n/translations/ru/platform.json' with { type: 'json' };
import platformEn from '../../../../core/i18n/translations/en/platform.json' with { type: 'json' };
import ru from '../../../../core/i18n/translations/ru/frontend.json' with { type: 'json' };
import en from '../../../../core/i18n/translations/en/frontend.json' with { type: 'json' };
import { providerBalancesLoadOp, settingsLoadOp, settingsUpdateOp } from '../../../../apps/frontend/ui/events/resources/settings.resource.js';
import {
    llmModelScoresLoadOp, llmModelScoreUpsertOp, llmModelScoreDeleteOp, llmModelScoresRefreshCacheOp, llmModelScoresProbeProvidersOp,
} from '../../../../apps/frontend/ui/events/resources/llm-model-scores.resource.js';
import '../../../../apps/frontend/ui/pages/settings/settings-page.js';

const original = platformWs.request;
const background = document.documentElement.style.background;
function pendingRead() {
    let release!: () => void;
    const promise = new Promise<void>(resolve => { release = resolve; });
    return { promise, release };
}

const touch = navigator.maxTouchPoints > 0;
const point = (element: Element): [number, number] => {
    const rect = element.getBoundingClientRect();
    expect(rect.width).to.be.greaterThan(0);
    expect(rect.height).to.be.greaterThan(0);
    return [Math.round(rect.left + rect.width / 2), Math.round(rect.top + rect.height / 2)];
};

async function activate(element: Element) {
    const [x, y] = point(element);
    if (touch) await executeServerCommand('tap-control', { x, y });
    else await sendMouse({ type: 'click', position: [x, y] });
    await nextFrame();
}

describe('Platform balances', () => {
    afterEach(() => {
        platformWs.request = original;
        document.documentElement.style.background = background;
        delete document.documentElement.dataset.theme;
        fixtureCleanup();
        resetPlatformState();
    });

    for (const [width, locale, theme, company] of [
        [320, 'en', 'light', 'system'], [390, 'ru', 'dark', 'system'], [430, 'ru', 'light', 'byok'],
        [768, 'en', 'dark', 'byok'], [1024, 'ru', 'light', 'system'], [1440, 'ru', 'light', 'system'],
        [1280, 'en', 'dark', 'system'], [1200, 'ru', 'dark', 'byok'],
    ] as const) {
        it(`opens, refreshes, retries and clears ${company} balances at ${width}px`, async function () {
            this.timeout(15000);
            resetPlatformState();
            const height = width >= 768 ? 1024 : width === 430 ? 932 : 844;
            await setViewport({ width, height });
            const capture = async (name: string) => {
                await nextFrame();
                await executeServerCommand('review-screenshot', {
                    path: `/tmp/router-balances-${width}-${name}-${devicePixelRatio}.png`,
                });
            };
            setDefaultI18nNamespace('frontend');
            bootstrapTestBus({ factories: [
                providerBalancesLoadOp, settingsLoadOp, settingsUpdateOp, searchProvidersLoadOp, searchProviderPutOp,
                searchProviderOrderPutOp, searchProviderDeleteOp, llmModelScoresLoadOp, llmModelScoreUpsertOp,
                llmModelScoreDeleteOp, llmModelScoresRefreshCacheOp, llmModelScoresProbeProvidersOp,
            ] });
            await ensureTokensLoaded();
            document.documentElement.style.background = 'var(--bg-primary)';
            document.documentElement.dataset.theme = theme;
            const bus = getPlatformBus();
            const translations = locale === 'ru' ? ru : en;
            bus.dispatch(CoreEvents.I18N_LOCALE_LOADED, {
                locale, bundle: { ...bus.getState().i18n.translations[locale], platform: locale === 'ru' ? platformRu : platformEn, frontend: translations },
            }, { source: 'system' });
            bus.dispatch(CoreEvents.I18N_LOCALE_CHANGED, { locale, default_namespace: 'frontend' }, { source: 'system' });
            bus.dispatch(CoreEvents.AUTH_VALIDATED, { user: { user_id: 'u', company_id: company } }, { source: 'system' });
            const measured = '2026-12-24T09:30:00Z';
            const items = [
                ['OpenRouter','ai','ok','1455.52','USD'],
                ['AITUNNEL','ai','ok','0','RUB'],
                ['DeepInfra','ai','unavailable','8.40','USD'],
                ['Yandex LLM','ai','billing_required',null,null],
                ['Linkup','search','ok','250.25','credits'],
                ['Tavily','search','ok','5123','plan_credits'],
                ['Mistral','ai','ok','4.93258','USD'],
                ['BotHub','ai','ok','-127','caps'],
                ['Groq','ai','unsupported',null,null],
                ['OpenAI','ai','not_configured',null,null],
                ['Hugging Face','ai','ok','0.00000042','USD'],
                ['Requesty','ai','ok','0','USD'],
                ['Z.AI','ai','pending',null,null],
                ['Caila','ai','stale','300.08','RUB'],
                ['TinyFish','search','rate_limited',null,null],
                ['Serper','search','denied',null,null],
                ...['Cloud.ru','Cerebras','Google','NVIDIA NIM','SambaNova'].map(name => [name,'ai','unsupported',null,null]),
            ].map(([label,group,status,amount,unit]) => ({
                capability: company === 'byok' && label === 'OpenRouter' ? 'llm_chat' : null,
                provider: label, label: company === 'byok' && label === 'Requesty'
                    ? 'Requesty · Development_and_staging_europe_west_team' : label, group, status, measured_at: amount ? measured : null,
                balance: amount ? { amount, unit, estimated: label === 'DeepInfra' || label === 'Mistral',
                    period_budget: label === 'Mistral' } : null,
                checked_at: amount ? measured : null,
            }));
            if (company === 'byok') items.splice(12);
            let reads = 0;
            const initial = pendingRead();
            const refresh = pendingRead();
            const leaving = pendingRead();
            let result = { items, checking: false };
            let hold: Promise<void> | null = initial.promise;
            let fail = false;
            platformWs.request = opts => {
                if (opts.type === 'frontend/company_settings/get_requested') return Promise.resolve({
                    can_view_provider_balances: bus.getState().auth.user?.company_id === company,
                    company_id: bus.getState().auth.user?.company_id, metadata: {}, name: 'Test', monthly_budget: 0,
                });
                if (opts.type !== 'frontend/provider_balances/list_requested') throw new Error(opts.type);
                reads++;
                if (fail) return Promise.reject(new WsTransportError('Unavailable', 'unavailable'));
                const snapshot = result;
                return Promise.resolve(hold).then(() => snapshot);
            };
            const settings = await fixture<HTMLElement>(html`<frontend-settings-page></frontend-settings-page>`);
            const tabs = shadow(settings);
            const labels = translations.settings_page.balances;
            const balanceTab = () => Array.from(tabs.querySelectorAll('button.tab'))
                .find(button => button.textContent?.trim() === labels.title);
            await waitUntil(() => !!balanceTab());
            expect(reads).to.equal(0);
            const select = qs<HTMLElement>(tabs, '.settings-sections');
            const compact = select.getBoundingClientRect().width > 0;
            const navigate = async (balances: boolean) => {
                if (!compact) {
                    const tab = balances ? balanceTab() : tabs.querySelector('button.tab');
                    if (!tab) throw new Error('Missing settings tab');
                    await activate(tab);
                    return;
                }
                const field = shadow(qs(shadow(select), 'platform-field-enum'));
                if (width === 390 && !reads && !touch) {
                    const input = qs(field, 'input');
                    await activate(input);
                    await waitUntil(() => input.getAttribute('aria-expanded') === 'true');
                    await sendKeys({ press: 'Escape' });
                    await waitUntil(() => input.getAttribute('aria-expanded') === 'false');
                    expect(reads).to.equal(0);
                }
                await activate(qs(field, 'button'));
                const option = balances ? 'provider_balances' : 'company';
                const selector = `[data-enum-value="${option}"]`;
                await waitUntil(() => !!field.querySelector(selector)?.getBoundingClientRect().width);
                const menu = qs(field, 'platform-popover');
                await settleAnimations(menu);
                if (width === 390 && balances && !reads) await capture('menu');
                expect(field.querySelector('[data-enum-value=""]')).to.equal(null);
                await activate(qs(field, selector));
            };
            if (!compact) {
                const bar = qs(tabs, '.tabs');
                expect(bar.scrollWidth).to.be.at.most(bar.clientWidth);
            }
            await navigate(true);
            await waitUntil(() => !!tabs.querySelector('provider-balances'));
            const page = qs<HTMLElement>(tabs, 'provider-balances');
            const root = shadow(page);
            const button = () => qs<HTMLButtonElement>(shadow(qs(root, 'platform-button')), 'button');
            await waitUntil(() => !!root.querySelector('[aria-busy]'));
            expect(button().disabled).to.equal(true);
            if (width === 390) {
                await settleAnimations(qs(button(), 'platform-spinner'));
                await capture('loading');
            }
            initial.release();
            const loaded = () => waitUntil(() => root.querySelectorAll('li').length === items.length && !button().disabled);
            await loaded();
            expect(root.textContent).to.include(company === 'byok' ? labels.byok : labels.subtitle);
            if (company === 'byok') expect(root.textContent).to.include(translations.settings_page.ai_providers.cap_llm_chat);
            expect(qs(root, '[data-tone=empty]').textContent).to.include(labels.empty);
            expect(qs(root, '[data-tone=warning]').textContent).to.include(labels.previous);
            expect(qs(root, '[data-tone=warning]').textContent).to.include('≈');
            expect(qs(root, '[data-tone=neutral]').textContent).to.include('—');
            expect(root.textContent).to.include(labels.api_budget);
            expect(root.textContent).to.include(labels.negative);
            expect(root.textContent).to.include(labels.caps);
            expect(root.textContent).not.to.include('balances.');
            for (const cell of root.querySelectorAll('li > *, .summary span, h3')) {
                expect(cell.scrollWidth, cell.textContent ?? '').to.be.at.most(cell.clientWidth + 1);
            }
            expect(page.scrollWidth).to.be.at.most(page.clientWidth);
            await capture('first');
            if (!touch && width === 1440) {
                await sendMouse({ type: 'move', position: point(button()) });
                await sendMouse({ type: 'down' });
                await sendMouse({ type: 'move', position: [2, 2] });
                await sendMouse({ type: 'up' });
                expect(reads).to.equal(1);
            }
            hold = refresh.promise;
            await activate(button());
            await waitUntil(() => reads === 2);
            expect(button().disabled).to.equal(true);
            expect(root.querySelectorAll('li')).to.have.length(items.length);
            await activate(button());
            expect(reads).to.equal(2);
            if (width === 390) {
                await settleAnimations(qs(button(), 'platform-spinner'));
                await capture('refresh');
            }
            refresh.release();
            await loaded();
            hold = null;
            result = {items: [], checking: true};
            bus.dispatch('frontend/provider_balances/updated', { group: 'search' }, { source: 'system' });
            await waitUntil(() => reads === 3 && !!root.textContent?.includes(labels.checking));
            if (width === 430) await capture('checking');
            result = {items: [], checking: false};
            await activate(button());
            await waitUntil(() => !!root.textContent?.includes(labels.no_keys));
            if (width === 430) await capture('empty');
            fail = true;
            await activate(button());
            await waitUntil(() => !!root.querySelector('[role=alert]'));
            if (width === 390 || width === 1280) await capture('error');
            fail = false;
            result = {items, checking: false};
            if (touch) await activate(button());
            else {
                button().focus();
                await sendKeys({ press: 'Enter' });
            }
            await loaded();
            expect(reads).to.equal(6);
            hold = leaving.promise;
            await activate(button());
            await waitUntil(() => reads === 7);
            await navigate(false);
            await waitUntil(() => !tabs.querySelector('provider-balances'));
            leaving.release();
            await nextFrame();
            expect(providerBalancesLoadOp.selectors.lastResult(bus.getState())).to.equal(null);
            hold = null;
            await navigate(true);
            await waitUntil(() => reads === 8 && !!tabs.querySelector('provider-balances'));
            const reopened = shadow(qs(tabs, 'provider-balances'));
            await waitUntil(() => !!reopened.querySelector('li'));
            const bottom = qs(reopened, 'section:last-child li:last-child');
            const fullHeight = Math.ceil(settings.getBoundingClientRect().bottom + 16);
            if (fullHeight > height) {
                window.scrollTo(0, document.documentElement.scrollHeight);
                await nextFrame();
                expect(bottom.getBoundingClientRect().top).to.be.lessThan(height);
                window.scrollTo(0, 0);
                await setViewport({ width, height: fullHeight });
                await capture('full');
                await setViewport({ width, height });
            }
            bus.dispatch(CoreEvents.AUTH_COMPANY_SWITCHED, { company_id: 'other' }, { source: 'system' });
            expect(providerBalancesLoadOp.selectors.lastResult(bus.getState())).to.equal(null);
            bus.dispatch(CoreEvents.AUTH_VALIDATED, { user: { user_id: 'u', company_id: 'other' } }, { source: 'system' });
            await nextFrame();
            await waitUntil(() => !reopened.querySelector('li'));
            bus.dispatch(settingsLoadOp.events.REQUESTED, null, { source: 'local' });
            await waitUntil(() => !balanceTab() && !tabs.querySelector('provider-balances'));
            bus.dispatch('frontend/provider_balances/updated', { group: 'ai' }, { source: 'system' });
            await nextFrame();
            expect(reads).to.equal(8);
            if (width === 430 || width === 1440) {
                window.scrollTo(0, 0);
                if (compact) {
                    const field = shadow(qs(shadow(select), 'platform-field-enum'));
                    await activate(qs(field, 'button'));
                    await waitUntil(() => !!field.querySelector('[data-enum-value="company"]'));
                    await settleAnimations(qs(field, 'platform-popover'));
                    expect(field.querySelector('[data-enum-value="provider_balances"]')).to.equal(null);
                }
                await capture('restricted');
            }
        });
    }
});
