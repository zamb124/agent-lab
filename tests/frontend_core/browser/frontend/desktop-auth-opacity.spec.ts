/**
 * Вход Linnex Agent через браузер: ссылка клиента без параметра — ошибка ссылки,
 * без сессии — приглашение войти, сотрудник подтверждает вход командой с device_name;
 * кнопка в работе гаснет общей непрозрачностью, отказ сервера показывает причину на месте.
 */

import { fixture, fixtureCleanup, html, expect, elementUpdated, waitUntil } from '../helpers/render.js';
import { resetPlatformState, bootstrapTestBus } from '../helpers/reset.js';
import { executeServerCommand, setViewport } from '@web/test-runner-commands';
import { ensureTokensLoaded, shadow, type TestEl } from '../helpers/dom.js';
import { CoreEvents, getPlatformBus } from '@platform/lib/events/index.js';
import type { PlatformEvent } from '@platform/lib/events/contract.js';
import { _resetPlatformWsForTests } from '@platform/lib/events/effects/ws.effect.js';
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
        <span id="muted" style="display:none;opacity:var(--opacity-disabled);"></span>
        <desktop-auth-page></desktop-auth-page>
    `);
    const root = page();
    await elementUpdated(root);
    return root;
}

describe('desktop auth page', function () {
    this.timeout(20_000);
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
        _resetPlatformWsForTests();
        history.replaceState(null, '', startUrl);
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
        const opened: PlatformEvent[] = [];
        const unsubscribe = getPlatformBus().subscribeType(CoreEvents.UI_MODAL_OPEN, (event) => opened.push(event));
        ctaButton(root).click();
        unsubscribe();

        expect(opened.map((event) => event.payload)).to.deep.equal([
            { kind: 'auth.login', props: { returnPath: `/desktop-auth${LINK}` } },
        ]);
        await shoot(cardOf(root), LOGIN_SHOT);
    });

    it('подтверждение шлёт payload ссылки с device_name, кнопка в работе гаснет, отказ показывает причину', async () => {
        openLink(LINK);
        getPlatformBus().dispatch(CoreEvents.AUTH_VALIDATED, { user: { user_id: 'u-1' } }, { source: 'system' });
        const root = await mountPage();
        const muted = document.querySelector('#muted');
        if (!(muted instanceof HTMLElement)) throw new Error('desktop auth opacity probe required');
        const mutedOpacity = getComputedStyle(muted).opacity;
        expect(textOf(root, 'p')).to.equal(shown(frontendEn.desktop_auth.description));
        expect(ctaHost(root).textContent?.trim()).to.equal(frontendEn.desktop_auth.approve);
        expect(getComputedStyle(ctaButton(root)).opacity).to.equal('1');
        await shoot(cardOf(root), READY_SHOT);

        const requested: PlatformEvent[] = [];
        const unsubscribe = getPlatformBus().subscribeType(
            desktopAuthApproveOp.events.REQUESTED,
            (event) => requested.push(event),
        );
        ctaButton(root).click();
        unsubscribe();
        await waitUntil(() => ctaButton(root).disabled, 'desktop auth busy', { timeout: 3000 });
        expect(requested.map((event) => event.payload)).to.deep.equal([
            { code_challenge: 'chal-1', handoff_state: 'st-1', callback_port: 9, device_name: 'Linnex Agent · box' },
        ]);
        expect(ctaHost(root).textContent?.trim()).to.equal(frontendEn.desktop_auth.busy);
        // platform-button анимирует opacity: ждём конец перехода, а не промежуточный кадр.
        await waitUntil(
            () => getComputedStyle(ctaButton(root)).opacity === mutedOpacity,
            'desktop auth busy opacity',
            { timeout: 3000 },
        );
        await shoot(cardOf(root), BUSY_SHOT);

        const [approveRequest] = requested;
        if (approveRequest === undefined) throw new Error('desktop auth request required');
        getPlatformBus().dispatch(
            desktopAuthApproveOp.events.FAILED,
            { message: 'Access denied', code: 'forbidden' },
            { causation_id: approveRequest.id, source: 'ws' },
        );
        await waitUntil(() => !ctaButton(root).disabled, 'desktop auth rejected', { timeout: 3000 });
        expect(textOf(root, 'p.error')).to.equal(
            frontendEn.desktop_auth.approval_failed.replace('{{detail}}', 'Access denied'),
        );
        expect(ctaHost(root).textContent?.trim()).to.equal(frontendEn.desktop_auth.approve);
        await waitUntil(
            () => getComputedStyle(ctaButton(root)).opacity === '1',
            'desktop auth rejected opacity',
            { timeout: 3000 },
        );
        await shoot(cardOf(root), ERROR_SHOT);
    });
});
