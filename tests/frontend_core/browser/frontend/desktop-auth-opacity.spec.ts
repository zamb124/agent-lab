/**
 * Вход Linnex Desktop: ссылка клиента без параметра — ошибка ссылки,
 * без сессии — приглашение войти, сотрудник подтверждает вход командой с device_name;
 * кнопка в работе сохраняет размер и блокирует повтор, отказ сервера показывает причину на месте.
 */

import { fixture, fixtureCleanup, html, expect, elementUpdated, waitUntil } from '../helpers/render.js';
import { resetPlatformState, bootstrapTestBus } from '../helpers/reset.js';
import { executeServerCommand, setViewport } from '@web/test-runner-commands';
import { ensureTokensLoaded, shadow, type TestEl } from '../helpers/dom.js';
import '@platform/lib/components/platform-modal-stack.js';
import '@platform/lib/components/company-modal.js';
import '@platform/lib/components/auth-modal.js';
import { CoreAuthEvents } from '@platform/lib/events/effects/auth.effect.js';
import { CoreEvents, getPlatformBus } from '@platform/lib/events/index.js';
import type { PlatformEvent } from '@platform/lib/events/contract.js';
import { _resetPlatformWsForTests, platformWs } from '@platform/lib/events/effects/ws.effect.js';
import { waitForPlatformMotion } from '@platform/lib/utils/motion.js';
import { setDefaultI18nNamespace } from '@platform/lib/utils/i18n-namespace.js';
import { desktopAuthApproveOp } from '../../../../apps/frontend/ui/events/resources/desktop-auth.resource.js';
import frontendEn from '../../../../core/i18n/translations/en/frontend.json' with { type: 'json' };
import '../../../../apps/frontend/ui/pages/desktop-auth-page.js';

const LINK = '?challenge=chal-1&state=st-1&callback_port=9&device_name=Linnex%20Agent%20%C2%B7%20box';
const LINK_WITHOUT_DEVICE = '?challenge=chal-1&state=st-1&callback_port=9';
const LINK_SHOT = '/tmp/desktop-auth-link-invalid.png';
const LOGIN_SHOT = '/tmp/desktop-auth-login.png';
const READY_SHOT = '/tmp/desktop-auth-ready.png';
const BUSY_SHOT = '/tmp/desktop-auth-busy.png';
const ERROR_SHOT = '/tmp/desktop-auth-error.png';

function shown(copy: string): string {
    return copy.replaceAll('{platformName}', 'Linnex');
}

/** Bootstrap грузит platform-бандл асинхронно и перезаписал бы засеянный frontend — ждём его. */
async function seedFrontendI18n(): Promise<void> {
    const bus = getPlatformBus();
    await waitUntil(
        () => {
            const i18n = bus.getState().i18n;
            const bundle = i18n.translations[i18n.locale];
            return !i18n.loading && bundle !== undefined && 'platform' in bundle;
        },
        'platform i18n bootstrap loaded',
        { timeout: 15_000 },
    );
    const prevEn = bus.getState().i18n.translations.en;
    bus.dispatch(
        CoreEvents.I18N_LOCALE_LOADED,
        { locale: 'en', bundle: { ...prevEn, frontend: frontendEn } },
        { source: 'system' },
    );
    bus.dispatch(CoreEvents.I18N_LOCALE_CHANGED, { locale: 'en', default_namespace: null }, { source: 'system' });
}

function openLink(search: string): void {
    history.replaceState(null, '', `/desktop-auth${search}`);
    getPlatformBus().dispatch(
        CoreEvents.ROUTER_ROUTE_CHANGED,
        { routeKey: 'desktop-auth', params: {}, pathname: '/desktop-auth', search },
        { source: 'router' },
    );
}

function page(): TestEl {
    const el = document.querySelector('desktop-auth-page');
    if (!(el instanceof HTMLElement)) throw new Error('desktop auth page required');
    return el;
}

function cardOf(root: TestEl): HTMLElement {
    const card = shadow(root).querySelector('.card');
    if (!(card instanceof HTMLElement)) throw new Error('desktop auth card required');
    return card;
}

function textOf(root: TestEl, selector: string): string {
    const el = shadow(root).querySelector(selector);
    if (!(el instanceof HTMLElement) || el.textContent === null) throw new Error(`desktop auth ${selector} required`);
    return el.textContent.trim();
}

function ctaHost(root: TestEl): HTMLElement {
    const host = shadow(root).querySelector('platform-button');
    if (!(host instanceof HTMLElement)) throw new Error('desktop auth cta required');
    return host;
}

function ctaButton(root: TestEl): HTMLButtonElement {
    const button = shadow(ctaHost(root)).querySelector('button');
    if (!(button instanceof HTMLButtonElement)) throw new Error('desktop auth cta button required');
    return button;
}

async function shoot(el: HTMLElement, path: string): Promise<void> {
    const box = el.getBoundingClientRect();
    if (box.width < 280 || box.height < 180 || box.top < 0 || box.bottom > window.innerHeight) {
        throw new Error(`desktop auth clip ${path} ${box.x},${box.y} ${box.width}x${box.height}`);
    }
    await executeServerCommand('review-screenshot', {
        path,
        x: box.x,
        y: box.y,
        width: box.width,
        height: box.height,
    });
}

async function mountPage(): Promise<TestEl> {
    await fixture<TestEl>(html`
        <desktop-auth-page></desktop-auth-page>
    `);
    const root = page();
    await elementUpdated(root);
    return root;
}

describe('desktop auth page', function () {
    this.timeout(20_000);
    const realFetch = window.fetch;
    const startUrl = window.location.pathname + window.location.search;

    beforeEach(async () => {
        resetPlatformState();
        setDefaultI18nNamespace('frontend');
        bootstrapTestBus({ factories: [desktopAuthApproveOp] });
        await seedFrontendI18n();
        await ensureTokensLoaded();
        await setViewport({ width: 1100, height: 900 });
        document.body.style.margin = '0';
        document.body.style.background = 'var(--bg-primary)';
    });

    afterEach(() => {
        window.fetch = realFetch;
        _resetPlatformWsForTests();
        history.replaceState(null, '', startUrl);
        document.querySelectorAll('auth-modal, company-modal').forEach(el => el.remove());
        fixtureCleanup();
    });

    it('ссылка без device_name показывает ошибку ссылки и не даёт подтвердить вход', async () => {
        openLink(LINK_WITHOUT_DEVICE);
        getPlatformBus().dispatch(CoreEvents.AUTH_VALIDATED, { user: { user_id: 'u-1' } }, { source: 'system' });
        const root = await mountPage();

        expect(textOf(root, 'h1')).to.equal(shown(frontendEn.desktop_auth.title));
        expect(textOf(root, 'p.error')).to.equal(frontendEn.desktop_auth.link_invalid);
        expect(shadow(root).querySelector('platform-button')).to.equal(null);
        await shoot(cardOf(root), LINK_SHOT);
    });

    it('без сессии предлагает войти и открывает окно входа с возвратом на ссылку', async () => {
        openLink(LINK);
        const root = await mountPage();
        expect(shadow(root).querySelector('platform-spinner')).to.not.equal(null);

        getPlatformBus().dispatch(CoreEvents.AUTH_ASSUMED_ANONYMOUS, null, { source: 'system' });
        await waitUntil(() => shadow(root).querySelector('platform-button') !== null, 'login cta', { timeout: 3000 });
        expect(textOf(root, 'p')).to.equal(frontendEn.desktop_auth.login_required);
        expect(ctaHost(root).textContent?.trim()).to.equal(frontendEn.desktop_auth.login_cta);
        await shoot(cardOf(root), LOGIN_SHOT);
        const opened: PlatformEvent[] = [];
        const unsubscribe = getPlatformBus().subscribeType(CoreEvents.UI_MODAL_OPEN, (event) => opened.push(event));
        ctaButton(root).click();
        unsubscribe();

        expect(opened.map((event) => event.payload)).to.deep.equal([
            { kind: 'auth.login', props: { returnPath: `/desktop-auth${LINK}` } },
        ]);
    });

    it('Desktop сразу открывает выбор провайдера с исходным запросом входа', async () => {
        await setViewport({ width: 520, height: 700 });
        window.fetch = async (input, init) => {
            if (String(input).endsWith('/api/auth/providers')) {
                return Response.json({ providers: [{ name: 'yandex' }, { name: 'google' }, { name: 'github' }] });
            }
            if (String(input).endsWith('/api/auth/demo/status')) return Response.json({ enabled: false });
            return realFetch(input, init);
        };
        const search = LINK + '&client=desktop';
        openLink(search);
        getPlatformBus().dispatch(CoreEvents.AUTH_ASSUMED_ANONYMOUS, null, { source: 'system' });
        await mountPage();
        await fixture<TestEl>(html`<platform-modal-stack></platform-modal-stack>`);
        const stack = getPlatformBus().getState().modals.stack;
        expect(stack.map(({ kind, props }) => ({ kind, props }))).to.deep.equal([
            { kind: 'auth.login', props: { returnPath: `/desktop-auth${search}`, embedded: true } },
        ]);
        const login = document.querySelector('auth-modal');
        if (!(login instanceof HTMLElement)) throw new Error('auth modal required');
        await waitUntil(() => shadow(login).querySelector('platform-icon[name="yandex"]') !== null, 'providers');
        expect(shadow(login).querySelector('platform-icon[name="google"]')).to.not.equal(null);
        expect(shadow(login).querySelectorAll('platform-icon[name="external-link"]').length).to.equal(2);
        expect(shadow(login).querySelector('platform-icon[name="github"]')).to.not.equal(null);
        await waitForPlatformMotion(shadow(login).querySelector('.modal'));
        await executeServerCommand('review-screenshot', { path: '/tmp/linnex-signin-providers.png' });
        getPlatformBus().dispatch(CoreAuthEvents.OAUTH_REDIRECTED, { provider: 'yandex', auth_url: 'https://oauth.yandex.ru/authorize' }, { source: 'http' });
        await elementUpdated(login);
        expect(shadow(login).querySelector('[role="status"]')).to.equal(null);
        getPlatformBus().dispatch(CoreAuthEvents.OAUTH_REDIRECTED, { provider: 'google', auth_url: 'https://accounts.google.com/o/oauth2/auth' }, { source: 'http' });
        await elementUpdated(login);
        expect(shadow(login).querySelector('[role="status"]')).to.not.equal(null);
    });

    for (const firstLogin of [true, false]) {
        it(firstLogin ? 'новый аккаунт сразу создаёт компанию' : 'участник без активной компании выбирает её', async () => {
            await setViewport({ width: 520, height: 700 });
            openLink(LINK + '&client=desktop');
            const bus = getPlatformBus();
            const requests: string[] = [];
            const creation = new EventTarget();
            bus.dispatch(CoreEvents.AUTH_VALIDATED, { user: { user_id: 'u-1', company_id: '' } }, { source: 'system' });
            window.fetch = async (input, init) => {
                if (String(input).endsWith('/api/companies/check-slug')) {
                    return Response.json({ slug: 'lab', available: true });
                }
                if (String(input).endsWith('/api/companies/offer')) {
                    expect(JSON.parse(String(init?.body))).to.deep.equal({
                        draft: { name: 'Lab', slug: 'lab' }, party: { kind: 'personal', authority: 'self', inn: '', registered_name: '' },
                    });
                    return Response.json({
                        offer_id: 'a'.repeat(32), digest: 'c'.repeat(64), expires_at: '2099-01-01T00:00:00Z',
                        text: 'Exact offer', action: 'Accept and create', adult_label: 'I am 18 or older',
                        authority_label: '',
                    });
                }
                if (String(input).endsWith('/api/companies')) {
                    requests.push(String(init?.body));
                    await new Promise<void>(resolve => creation.addEventListener('release', () => resolve(), { once: true }));
                    return Response.json({ company_id: 'c-1', name: 'Lab', redirect_url: '#dashboard' });
                }
                if (String(input).endsWith('/api/companies/me')) {
                    return Response.json({ items: firstLogin ? [] : [{ company_id: 'c-1', name: 'LongCompanyName'.repeat(12) }] });
                }
                return realFetch(input, init);
            };
            const root = await mountPage();
            const picker = shadow(root).querySelector('select-company-page');
            if (!(picker instanceof HTMLElement)) throw new Error('company picker required');
            await waitUntil(() => !bus.getState().companies.loading, 'companies loaded');
            expect(shadow(root).querySelector('platform-button')).to.equal(null);
            if (firstLogin) {
                await waitUntil(() => bus.getState().modals.stack.length > 0, 'create company');
                const modal = bus.getState().modals.stack[0];
                expect(modal?.kind).to.equal('platform.company_create');
                expect(modal?.props).to.deep.equal({ resumeOnCreate: true });
                await fixture<TestEl>(html`<platform-modal-stack></platform-modal-stack>`);
                const create = document.querySelector('company-modal');
                if (!(create instanceof HTMLElement)) throw new Error('company modal required');
                const form = shadow(create);
                await waitForPlatformMotion(form.querySelector('.modal'));
                const name = form.querySelector('platform-field');
                const submit = form.querySelector('platform-button[data-form-submit]')?.shadowRoot?.querySelector('button');
                if (!name || !(submit instanceof HTMLButtonElement)) throw new Error('company form required');
                name.dispatchEvent(new CustomEvent('change', { detail: { value: 'Lab' } }));
                form.querySelector<HTMLButtonElement>('.choices button')?.click();
                await waitUntil(() => !submit.disabled, 'generated company address checked');
                submit.click();
                await waitUntil(() => !!form.querySelector('.agreement'), 'offer required');
                expect(form.querySelector('.agreement-text')?.textContent).to.equal('Exact offer');
                expect(submit.disabled).to.equal(true);
                expect(requests).to.have.length(0);
                form.querySelector('.agreement platform-field')?.dispatchEvent(new CustomEvent('change', { detail: { value: true } }));
                await waitUntil(() => !submit.disabled, 'explicit age confirmation');
                await executeServerCommand('review-screenshot', { path: '/tmp/linnex-signin-create.png' });
                submit.click();
                await waitUntil(() => requests.length === 1 && submit.disabled, 'pending creation');
                submit.click();
                expect(requests.map(body => JSON.parse(body))).to.deep.equal([{
                    draft: { name: 'Lab', slug: 'lab' },
                    confirmation: { offer_id: 'a'.repeat(32), digest: 'c'.repeat(64), adult: true, accepted: true, authorized: false },
                }]);
                creation.dispatchEvent(new Event('release'));
                await waitUntil(() => bus.getState().auth.activeCompanyId === 'c-1', 'new session loaded');
                expect(location.hash).to.equal('');
            } else {
                await waitUntil(() => shadow(picker).querySelector('.company-card') !== null, 'company choice');
                const card = shadow(picker).querySelector<HTMLElement>('.company-card')!;
                const grid = card.parentElement!;
                grid.style.width = '180px';
                expect(card.offsetWidth).to.equal(180);
                expect(card.scrollWidth).to.equal(card.clientWidth);
                expect(card.scrollHeight).to.equal(card.clientHeight);
                grid.style.removeProperty('width');
                expect(bus.getState().modals.stack).to.have.length(0);
                bus.dispatch(CoreEvents.AUTH_VALIDATED, { user: { user_id: 'u-1', company_id: 'c-1' } }, { source: 'system' });
            }
            await elementUpdated(root);
            expect(ctaHost(root).textContent?.trim()).to.equal(frontendEn.desktop_auth.approve);
            expect(location.search).to.equal(LINK + '&client=desktop');
        });
    }

    it('подтверждение шлёт payload ссылки с device_name, кнопка в работе блокирует повтор, отказ показывает причину', async () => {
        openLink(LINK);
        getPlatformBus().dispatch(CoreEvents.AUTH_VALIDATED, { user: { user_id: 'u-1', company_id: 'c-1' } }, { source: 'system' });
        const root = await mountPage();
        const initialWidth = ctaButton(root).offsetWidth;
        expect(textOf(root, 'p')).to.equal(shown(frontendEn.desktop_auth.description));
        expect(ctaHost(root).textContent?.trim()).to.equal(frontendEn.desktop_auth.approve);
        expect(getComputedStyle(ctaButton(root)).opacity).to.equal('1');
        await shoot(cardOf(root), READY_SHOT);

        expect(platformWs.isOpen()).to.equal(false);
        const pending = new EventTarget();
        const calls: RequestInit[] = [];
        window.fetch = async (input, init) => {
            if (String(input) !== '/frontend/api/desktop-auth/approve' || !init) return realFetch(input, init);
            calls.push(init);
            if (calls.length === 1) {
                await new Promise<void>(resolve => pending.addEventListener('release', () => resolve(), { once: true }));
                return Response.json({ detail: 'Access denied' }, { status: 403 });
            }
            if (calls.length === 2) throw new TypeError('Offline');
            return Response.json({ redirect_url: '#desktop-callback' });
        };
        ctaButton(root).click();
        await waitUntil(() => ctaButton(root).disabled && calls.length === 1, 'desktop auth busy', { timeout: 3000 });
        expect(calls[0]?.method).to.equal('POST');
        expect(calls[0]?.credentials).to.equal('include');
        expect(JSON.parse(String(calls[0]?.body))).to.deep.equal({
            code_challenge: 'chal-1', handoff_state: 'st-1', callback_port: 9, device_name: 'Linnex Agent · box',
        });
        expect(ctaButton(root).getAttribute('aria-label')).to.equal(frontendEn.desktop_auth.busy);
        expect(ctaButton(root).getAttribute('aria-busy')).to.equal('true');
        expect(ctaButton(root).offsetWidth).to.equal(initialWidth);
        expect(getComputedStyle(ctaButton(root)).opacity).to.equal('1');
        ctaButton(root).click();
        expect(calls).to.have.length(1);
        const spinner = shadow(ctaHost(root)).querySelector('platform-spinner');
        if (!spinner) throw new Error('desktop auth spinner required');
        await Promise.all(spinner.getAnimations().map(animation => animation.finished));
        expect(getComputedStyle(spinner).opacity).to.equal('1');
        await shoot(cardOf(root), BUSY_SHOT);

        pending.dispatchEvent(new Event('release'));
        await waitUntil(() => !ctaButton(root).disabled, 'desktop auth rejected', { timeout: 3000 });
        expect(textOf(root, 'p.error')).to.equal(
            frontendEn.desktop_auth.approval_failed.replace('{{detail}}', 'Access denied'),
        );
        expect(ctaHost(root).textContent?.trim()).to.equal(frontendEn.desktop_auth.approve);
        expect(ctaButton(root).hasAttribute('aria-busy')).to.be.false;
        expect(ctaButton(root).hasAttribute('aria-label')).to.be.false;
        expect(ctaButton(root).offsetWidth).to.equal(initialWidth);
        await shoot(cardOf(root), ERROR_SHOT);
        expect(calls).to.have.length(1);
        ctaButton(root).click();
        await waitUntil(() => calls.length === 2 && !ctaButton(root).disabled && shadow(root).querySelector('p.error') !== null,
            'network failure allows retry');
        ctaButton(root).click();
        await waitUntil(() => location.hash === '#desktop-callback', 'redirect only after successful HTTP approval');
        expect(calls).to.have.length(3);
    });
});
