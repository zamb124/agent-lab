/**
 * Вход на терминал склада: камера бейджа в простое на общей непрозрачности.
 * При проверке бейджа поле и камера остаются на месте. Отказ допускает повторный ввод.
 */

import { fixture, fixtureCleanup, html, expect, elementUpdated, waitUntil } from '../helpers/render.js';
import { resetPlatformState, bootstrapTestBus } from '../helpers/reset.js';
import { CoreEvents, getPlatformBus } from '@platform/lib/events/index.js';
import { setDefaultI18nNamespace } from '@platform/lib/utils/i18n-namespace.js';
import { executeServerCommand, setViewport } from '@web/test-runner-commands';
import { ensureTokensLoaded, shadow, type TestEl } from '../helpers/dom.js';
import stockTsdRu from '../../../../core/i18n/translations/ru/stock_tsd.json' with { type: 'json' };
import { stockOperatorLoginOp } from '../../../../apps/stock/ui/events/resources/stock-tsd.resource.js';
import '../../../../apps/stock/ui/pages/tsd/stock-tsd-login-page.js';

const READY_SHOT = '/tmp/tsd-login-ready.png';
const DISABLED_SHOT = '/tmp/tsd-login-disabled.png';
const BUSY_SHOT = '/tmp/tsd-login-busy.png';
const ERROR_SHOT = '/tmp/tsd-login-error.png';
const TSD_STYLE_ID = 'tsd-login-opacity-tokens';

type LoginPage = HTMLElement & {
    updateComplete: Promise<boolean>;
};

function isLogin(el: Element): el is LoginPage {
    return el instanceof HTMLElement
        && 'updateComplete' in el
        && el.updateComplete instanceof Promise;
}

function page(): LoginPage {
    const el = document.querySelector('stock-tsd-login-page');
    if (el === null || !isLogin(el)) throw new Error('tsd login required');
    return el;
}

function cameraButton(root: LoginPage): HTMLButtonElement {
    const button = shadow(root).querySelector('button.manual-btn');
    if (!(button instanceof HTMLButtonElement)) throw new Error('tsd camera button required');
    return button;
}

function badgeInput(root: LoginPage): HTMLInputElement {
    const input = shadow(root).querySelector('input.manual-input');
    if (!(input instanceof HTMLInputElement)) throw new Error('badge input required');
    return input;
}

function seedTsd(): void {
    const bus = getPlatformBus();
    const previous = bus.getState().i18n.translations.ru;
    bus.dispatch(
        CoreEvents.I18N_LOCALE_LOADED,
        { locale: 'ru', bundle: { ...previous, stock_tsd: stockTsdRu } },
        { source: 'system' },
    );
    bus.dispatch(
        CoreEvents.I18N_LOCALE_CHANGED,
        { locale: 'ru', default_namespace: 'stock_tsd' },
        { source: 'system' },
    );
}

function mountTsdTokens(): void {
    const previous = document.getElementById(TSD_STYLE_ID);
    if (previous !== null) previous.remove();
    const style = document.createElement('style');
    style.id = TSD_STYLE_ID;
    style.textContent = `
        :root {
            --tsd-touch-min: 56px;
            --tsd-text-body: var(--text-lg);
            --tsd-text-hero: var(--text-3xl);
            --tsd-error: #dc2626;
            --tsd-error-subtle: #fee2e2;
        }
    `;
    document.head.appendChild(style);
}

async function shoot(el: HTMLElement, path: string): Promise<void> {
    const box = el.getBoundingClientRect();
    if (box.width < 280 || box.height < 200 || box.top < 0 || box.bottom > window.innerHeight) {
        throw new Error(`tsd login clip ${path} ${box.x},${box.y} ${box.width}x${box.height}`);
    }
    await executeServerCommand('review-screenshot', {
        path,
        x: box.x,
        y: box.y,
        width: box.width,
        height: box.height,
    });
}

describe('tsd login opacity', function () {
    this.timeout(20_000);
    let restoreFetch = (): void => {};

    beforeEach(async () => {
        resetPlatformState();
        bootstrapTestBus({ factories: [stockOperatorLoginOp] });
        setDefaultI18nNamespace('stock_tsd');
        seedTsd();
        await ensureTokensLoaded();
        mountTsdTokens();
        const media = navigator.mediaDevices;
        const realGetUserMedia = media !== undefined && typeof media.getUserMedia === 'function'
            ? media.getUserMedia.bind(media)
            : null;
        if (media === undefined) {
            Object.defineProperty(navigator, 'mediaDevices', {
                configurable: true,
                value: { getUserMedia: () => Promise.reject(new Error('camera denied')) },
            });
        } else {
            media.getUserMedia = () => Promise.reject(new Error('camera denied'));
        }
        restoreFetch = () => {
            if (realGetUserMedia !== null && navigator.mediaDevices !== undefined) {
                navigator.mediaDevices.getUserMedia = realGetUserMedia;
            }
        };
        await setViewport({ width: 900, height: 860 });
        document.documentElement.setAttribute('data-theme', 'light');
        document.body.style.margin = '0';
        document.body.style.background = 'var(--bg-primary)';
    });

    afterEach(() => {
        restoreFetch();
        const style = document.getElementById(TSD_STYLE_ID);
        if (style !== null) style.remove();
        fixtureCleanup();
    });

    it('оставляет поле бейджа и камеру над нижней навигацией в альбомной ориентации', async () => {
        await setViewport({ width: 740, height: 360 });
        const root = await fixture<TestEl>(html`
            <stock-tsd-login-page style="height:calc(100dvh - var(--app-content-bottom-padding-mobile))"></stock-tsd-login-page>
        `);
        await elementUpdated(root);
        const bottom = root.getBoundingClientRect().bottom;
        for (const control of [badgeInput(page()), cameraButton(page())]) {
            expect(control.getBoundingClientRect().bottom).to.be.at.most(bottom);
        }
    });

    it('камера бейджа в простое берёт общую непрозрачность', async () => {
        const bodies: string[] = [];
        const resolvers: Array<(response: Response) => void> = [];
        const realFetch = window.fetch.bind(window);
        window.fetch = (input: RequestInfo | URL, init?: RequestInit) => {
            const url = String(input);
            if (!url.includes('/stock/api/auth/login/badge')) return realFetch(input, init);
            if (init && typeof init.body === 'string') bodies.push(init.body);
            if (resolvers.length === 0) {
                return new Promise((resolve) => {
                    resolvers.push(resolve);
                });
            }
            return Promise.resolve(new Response(JSON.stringify({ detail: 'rejected' }), {
                status: 401,
                headers: { 'Content-Type': 'application/json' },
            }));
        };
        const previousRestore = restoreFetch;
        restoreFetch = () => {
            previousRestore();
            window.fetch = realFetch;
        };

        const root = await fixture<TestEl>(html`
            <span id="muted" style="display:none;opacity:var(--opacity-disabled);"></span>
            <div style="height:760px;">
                <stock-tsd-login-page style="display:block;height:100%;"></stock-tsd-login-page>
            </div>
        `);
        const muted = document.querySelector('#muted');
        if (!(muted instanceof HTMLElement)) throw new Error('tsd opacity probe required');
        const mutedOpacity = getComputedStyle(muted).opacity;
        const login = page();
        await elementUpdated(login);
        seedTsd();
        await waitUntil(() => {
            const title = shadow(login).querySelector('h1');
            return title instanceof HTMLElement && title.textContent !== null && title.textContent.includes('Вход на терминал');
        }, 'tsd title', { timeout: 3000 });

        const wrap = shadow(login).querySelector('.wrap');
        if (!(wrap instanceof HTMLElement)) throw new Error('tsd login wrap required');
        expect(getComputedStyle(wrap).paddingTop).to.equal('16px');
        const title = shadow(login).querySelector('h1');
        if (!(title instanceof HTMLElement)) throw new Error('tsd title required');
        expect(getComputedStyle(title).fontSize).to.equal('32px');
        expect(getComputedStyle(title).fontWeight).to.equal('700');
        const hint = shadow(login).querySelector('.sub');
        if (!(hint instanceof HTMLElement) || hint.textContent === null) throw new Error('tsd hint required');
        expect(hint.textContent.trim()).to.contain('Отсканируйте бейдж');
        const hero = shadow(login).querySelector('.badge-hero');
        if (!(hero instanceof HTMLElement)) throw new Error('badge hero required');
        expect(getComputedStyle(hero).width).to.equal('120px');
        expect(getComputedStyle(hero).height).to.equal('120px');
        const input = badgeInput(login);
        expect(input.placeholder).to.equal('Код бейджа');
        const camera = cameraButton(login);
        expect(camera.disabled).to.equal(false);
        expect(getComputedStyle(camera).opacity).to.equal('1');
        expect(getComputedStyle(camera).width).to.equal('56px');
        expect(getComputedStyle(camera).borderRadius).to.equal('20px');
        await shoot(wrap, READY_SHOT);

        camera.disabled = true;
        await waitUntil(() => getComputedStyle(cameraButton(login)).opacity === mutedOpacity, 'camera fade', { timeout: 3000 });
        cameraButton(login).click();
        const scanner = shadow(login).querySelector('stock-tsd-camera-scanner');
        if (!(scanner instanceof HTMLElement) || !('active' in scanner)) throw new Error('camera scanner required');
        expect(scanner.active).to.equal(false);
        await shoot(wrap, DISABLED_SHOT);
        cameraButton(login).disabled = false;
        await waitUntil(() => getComputedStyle(cameraButton(login)).opacity === '1', 'camera restored', { timeout: 3000 });

        const initialTop = input.getBoundingClientRect().top;
        input.value = '  B-14  ';
        input.dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter', bubbles: true }));
        await waitUntil(() => shadow(login).querySelector('platform-spinner') instanceof HTMLElement, 'badge busy', { timeout: 3000 });
        expect(cameraButton(login).disabled).to.equal(true);
        expect(badgeInput(login)).to.equal(input);
        expect(input.readOnly).to.equal(true);
        expect(input.getBoundingClientRect().top).to.equal(initialTop);
        input.dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter', bubbles: true }));
        expect(bodies).to.have.length(1);
        const busyWrap = shadow(login).querySelector('.wrap');
        if (!(busyWrap instanceof HTMLElement)) throw new Error('tsd login wrap required');
        await shoot(busyWrap, BUSY_SHOT);

        const first = resolvers[0];
        if (first === undefined) throw new Error('badge request required');
        first(new Response(JSON.stringify({ detail: 'rejected' }), {
            status: 401,
            headers: { 'Content-Type': 'application/json' },
        }));
        await waitUntil(() => {
            const error = shadow(login).querySelector('.error');
            return error instanceof HTMLElement && error.textContent !== null && error.textContent.includes('Бейдж не распознан');
        }, 'badge rejected', { timeout: 3000 });
        expect(badgeInput(login).value).to.equal('');
        expect(cameraButton(login).disabled).to.equal(false);
        expect(getComputedStyle(cameraButton(login)).opacity).to.equal('1');
        const sentRaw = bodies[0];
        if (sentRaw === undefined) throw new Error('badge body required');
        const sent: unknown = JSON.parse(sentRaw);
        if (typeof sent !== 'object' || sent === null || !('code' in sent) || typeof sent.code !== 'string') {
            throw new Error('badge code required');
        }
        expect(sent.code).to.equal('B-14');
        const errorWrap = shadow(login).querySelector('.wrap');
        if (!(errorWrap instanceof HTMLElement)) throw new Error('tsd login wrap required');
        await shoot(errorWrap, ERROR_SHOT);

        expect(bodies).to.have.length(1);
        expect(input.readOnly).to.equal(false);
        input.dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter', bubbles: true }));
        expect(bodies).to.have.length(1);
        input.value = 'B-15';
        input.dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter', bubbles: true }));
        await waitUntil(() => bodies.length === 2, 'retry with another badge');
        await waitUntil(() => !input.readOnly, 'field restored after retry');
        expect(bodies).to.have.length(2);
        expect(shadow(login).querySelector('.error')).to.exist;
    });
});
