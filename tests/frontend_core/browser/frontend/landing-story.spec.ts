import { setViewport } from '@web/test-runner-commands';
import { CoreEvents } from '@platform/lib/events/index.js';
import { FrontendLeadFormModal } from '../../../../apps/frontend/ui/modals/lead-form-modal.js';
import { PLATFORM_LOCALE_STORAGE_KEY } from '@platform/lib/utils/i18n-initial-locale.js';
import { expect, fixture, fixtureCleanup, html, nextFrame, waitUntil } from '../helpers/render.js';
import { ensureTokensLoaded, qs, shadow } from '../helpers/dom.js';
import { bootstrapTestBus, resetPlatformState } from '../helpers/reset.js';
import { publicSiteBundleOp } from '../../../../apps/frontend/ui/events/resources/public-site.resource.js';
import { cookieConsentSlice } from '../../../../apps/frontend/ui/events/resources/cookie-consent.resource.js';
import { landingAgentsLoadOp, landingDemoSessionOp } from '../../../../apps/frontend/ui/events/resources/landing-demo.resource.js';
import { leadSubmitOp } from '../../../../apps/frontend/ui/events/resources/leads.resource.js';
import { compareCosts } from '../../../../apps/frontend/ui/components/landing/landing-costs.js';
import '../../../../apps/frontend/ui/app/marketing-pages.js';

describe('Главная страница', function () {
    this.timeout(30000);
    const initialLocale = localStorage.getItem(PLATFORM_LOCALE_STORAGE_KEY);
    const initialPath = location.href;
    beforeEach(() => resetPlatformState());
    afterEach(async () => {
        fixtureCleanup();
        resetPlatformState();
        history.replaceState({}, '', initialPath);
        if (initialLocale === null) localStorage.removeItem(PLATFORM_LOCALE_STORAGE_KEY);
        else localStorage.setItem(PLATFORM_LOCALE_STORAGE_KEY, initialLocale);
        await setViewport({ width: 1360, height: 900 });
    });

    const inputs = { rate: 600, months: 6, setup: 3600, hoursBefore: 10, hoursAfter: 4, paidBefore: 0, paidAfter: 900, countBefore: 100, countAfter: 100 };
    it('Отделяет затраты на запуск и сравнивает стоимость при разном объёме', () => {
        expect(compareCosts(inputs)).to.deep.equal({ before: 60, after: 39, firstMonth: 4500, hours: 6, sameVolume: true });
        expect(compareCosts({ ...inputs, countAfter: 60 })).to.deep.equal({ before: 60, after: 65, firstMonth: 4500, hours: 6, sameVolume: false });
        expect(compareCosts({ ...inputs, paidAfter: null })).to.equal('incomplete');
        expect(compareCosts({ ...inputs, countBefore: 0 })).to.equal('no_answers');
        for (const bad of [{ months: 0 }, { countAfter: 0.1 }, { setup: -1 }, { hoursAfter: Infinity }, { rate: NaN }, { rate: Number.MAX_SAFE_INTEGER }]) {
            expect(compareCosts({ ...inputs, ...bad })).to.equal('invalid');
        }
    });

    for (const locale of ['ru', 'en']) {
        it(`Проверка правила, стоимости и переходов (${locale})`, async () => {
            localStorage.setItem(PLATFORM_LOCALE_STORAGE_KEY, locale);
            const prefix = locale === 'en' ? '/en' : '';
            history.replaceState({}, '', prefix + '/');
            await ensureTokensLoaded();
            const bus = bootstrapTestBus({ factories: [publicSiteBundleOp, cookieConsentSlice, leadSubmitOp, landingAgentsLoadOp, landingDemoSessionOp] });
            await waitUntil(() => Boolean(bus.getState().i18n.translations[locale]?.landing));
            const page = await fixture<HTMLElement>(html`<landing-page></landing-page>`);
            const root = shadow(page);
            const hero = shadow(qs(root, 'landing-hero'));
            const example = shadow(qs(root, 'landing-example'));
            const costs = shadow(qs(root, 'landing-costs'));
            await document.fonts.ready;
            await nextFrame();
            expect(qs(hero, 'h1').textContent).to.contain(locale === 'ru' ? 'ИТ-отдела' : 'IT team');
            expect(qs<HTMLAnchorElement>(example, 'a').pathname).to.equal('/documentation' + prefix + '/scenarios/flows/create-first-agent/');
            expect(qs<HTMLAnchorElement>(example, 'a[href*="test-agent-in-chat"]').pathname)
                .to.equal('/documentation' + prefix + '/scenarios/flows/test-agent-in-chat/');
            expect(qs<HTMLAnchorElement>(example, 'a[href$="#worktracker-operators"]').pathname)
                .to.equal('/documentation' + prefix + '/start-here/');
            expect(qs<HTMLAnchorElement>(costs, 'a').pathname).to.equal(prefix + '/products/ai-router');
            expect(shadow(qs(root, 'landing-faq')).querySelectorAll('details')).to.have.length(10);
            const catalog = shadow(qs(root, 'landing-home-demo-agents'));
            const card = (flowId: string, language: string) => ({
                flow_id: flowId, branch_id: 'main', embed_id: flowId, interface_locale: language,
                name: flowId, greeting_message: flowId, landing_card_image_url: '/static/core/assets/service_logos/frontend_logo.svg',
            });
            const showCatalog = (language: string) => bus.dispatch(landingAgentsLoadOp.events.SUCCEEDED, {
                result: { items: [card('lawyer', 'auto'), card('support_demo', language)] },
            }, { source: 'system' });
            await waitUntil(() => Boolean(catalog.querySelector('.guide')));
            showCatalog(locale === 'ru' ? 'en' : 'ru');
            await waitUntil(() => Boolean(catalog.querySelector('.card-title')));
            expect(qs<HTMLAnchorElement>(catalog, '.guide').href).to.equal(qs<HTMLAnchorElement>(example, 'a').href);
            expect(catalog.querySelectorAll('.card-title')).to.have.length(1);
            showCatalog(locale);
            await waitUntil(() => catalog.querySelectorAll('.card-title').length === 2);
            expect(catalog.querySelector('.guide')).to.equal(null);
            expect(qs(catalog, '.card-title').textContent).to.equal(locale === 'ru' ? 'Где мой заказ?' : 'Where’s my order?');
            expect(qs(catalog, '.card-desc').textContent).to.contain('417');
            for (const width of [1440, 768, 390, 320]) {
                const height = width === 320 ? 640 : width === 390 ? 844 : 1024;
                await setViewport({ width, height });
                await nextFrame();
                const form = qs(hero, '.search-shell');
                const attach = qs(form, '.icon-tool');
                const send = qs(form, '.send-button');
                expect(send.getBoundingClientRect().left - attach.getBoundingClientRect().right).to.be.at.least(4);
                expect(attach.getBoundingClientRect().top).to.equal(send.getBoundingClientRect().top);
                expect(attach.offsetHeight).to.equal(send.offsetHeight);
                expect(attach.offsetWidth).to.equal(send.offsetWidth);
                expect(form.scrollWidth).to.be.at.most(form.clientWidth + 1);
                for (const item of hero.querySelectorAll('.hero-cta')) {
                    const rect = item.getBoundingClientRect();
                    expect(rect.left).to.be.at.least(0);
                    expect(rect.right).to.be.at.most(width);
                    expect(rect.bottom).to.be.at.most(height);
                }
            }
            qs(hero, 'a.hero-cta').click();
            expect(root.activeElement).to.equal(qs(root, '#example'));
            const buttons = example.querySelectorAll<HTMLButtonElement>('.choices button');
            const reply = () => qs(example, '.message:not(.customer)').textContent;
            const closed = reply();
            const prompt = qs(example, '.prompt');
            qs(example, '.practice summary').click();
            const questions = example.querySelectorAll('.checks dt');
            const expectations = example.querySelectorAll('.checks dd');
            expect(questions).to.have.length(2);
            expect(qs(example, '.customer').textContent).to.contain(questions.item(0).textContent);
            const noDelivery = expectations.item(0).textContent;
            const requiresApproval = expectations.item(1).textContent;
            expect(noDelivery).to.contain(locale === 'ru' ? 'субботу' : 'Saturday');
            const copied: unknown[] = [];
            bus.subscribeAny(event => {
                if (event.type === CoreEvents.UI_CLIPBOARD_COPY_REQUESTED) copied.push(event.payload);
            });
            qs(example, '.try summary').click();
            const weekdays = prompt.textContent;
            expect(weekdays).to.contain(locale === 'ru' ? 'по субботу' : 'to Saturday');
            buttons.item(1).click();
            await nextFrame();
            expect(reply()).not.to.equal(closed);
            const sunday = prompt.textContent;
            expect(expectations.item(0).textContent).to.contain(locale === 'ru' ? 'район' : 'neighbourhood');
            expect(sunday).to.contain(locale === 'ru' ? 'по воскресенье' : 'to Sunday');
            expect(sunday).to.contain(locale === 'ru' ? 'флорист' : 'florist');
            expect(sunday).not.to.contain('{{');
            expect(copied).to.be.empty;
            const copy = qs(shadow(qs(example, '.try platform-button')), 'button');
            expect(copy.getAttribute('aria-label')).to.equal(locale === 'ru' ? 'Скопировать инструкцию' : 'Copy instructions');
            copy.click();
            expect(copied[0]).to.include({ text: sunday, error_i18n_key: 'landing:example.copy_failed' });
            buttons.item(3).click();
            await nextFrame();
            const handoff = reply();
            expect(qs(example, '.customer').textContent).to.contain(questions.item(1).textContent);
            expect(expectations.item(1).textContent).to.equal(requiresApproval);
            expect(sunday).not.to.contain(questions.item(0).textContent);
            expect(handoff).to.contain(locale === 'ru' ? 'флорист' : 'florist');
            expect(prompt.textContent).to.equal(sunday);
            buttons.item(0).click();
            await nextFrame();
            expect(reply()).to.equal(handoff);
            expect(expectations.item(0).textContent).to.equal(noDelivery);
            expect(expectations.item(1).textContent).to.equal(requiresApproval);
            expect(prompt.textContent).to.equal(weekdays);
            copy.click();
            expect(copied[1]).to.include({ text: weekdays });
            qs(example, '.practice summary').click();
            qs(example, '.try summary').click();
            qs(costs, 'summary').click();
            await nextFrame();
            const output = qs(costs, 'output');
            for (const [field, value] of Object.entries(inputs)) {
                const control = qs(costs, `[data-cost="${field}"]`);
                const input = qs<HTMLInputElement>(shadow(qs(shadow(control), 'platform-field-number')), 'input');
                expect(input.getAttribute('aria-label')).not.to.equal('');
                input.value = String(value);
                input.dispatchEvent(new InputEvent('input', { bubbles: true, composed: true }));
            }
            await nextFrame();
            expect(output.textContent).to.contain('60').and.contain('39').and.not.contain('{{');
            const count = qs(costs, '[data-cost="countAfter"]');
            const finalInput = qs<HTMLInputElement>(shadow(qs(shadow(count), 'platform-field-number')), 'input');
            finalInput.value = '60';
            finalInput.dispatchEvent(new InputEvent('input', { bubbles: true, composed: true }));
            await nextFrame();
            expect(output.textContent).to.contain('65');
            qs(costs, 'platform-button').click();
            await nextFrame();
            expect(output.textContent).not.to.contain('65');
            expect(finalInput.value).to.equal('');
            const plans = shadow(qs(root, 'landing-plans'));
            const modals: unknown[] = [];
            bus.subscribeAny(event => {
                if (event.type === CoreEvents.UI_MODAL_OPEN) modals.push(event.payload);
            });
            qs(hero, 'button.hero-cta').click();
            qs(plans, '.self platform-button').click();
            qs(plans, '.business platform-button').click();
            expect(modals).to.have.length(3);
            expect(modals[0]).to.include({ kind: 'auth.login' });
            expect(modals[1]).to.include({ kind: 'auth.login' });
            expect(modals[2]).to.include({ kind: FrontendLeadFormModal.modalKind });
            expect(modals[2]).to.have.nested.property('props.initialComment').that.is.a('string').and.not.empty;
        });
    }
});
