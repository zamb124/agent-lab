/**
 * Вход в desktop: кнопка подтверждения в работе на общей непрозрачности.
 * Отказ входа и пустой код оставляют карточку на месте и объясняют причину.
 */

import { fixture, fixtureCleanup, html, expect, elementUpdated, waitUntil } from '../helpers/render.js';
import { resetPlatformState, bootstrapTestBus } from '../helpers/reset.js';
import { executeServerCommand, setViewport } from '@web/test-runner-commands';
import { ensureTokensLoaded, shadow, type TestEl } from '../helpers/dom.js';
import '../../../../apps/frontend/ui/pages/desktop-auth-page.js';

const READY_SHOT = '/tmp/desktop-auth-ready.png';
const BUSY_SHOT = '/tmp/desktop-auth-busy.png';
const ERROR_SHOT = '/tmp/desktop-auth-error.png';
const CODE_SHOT = '/tmp/desktop-auth-code.png';

type DesktopPage = HTMLElement & {
    _status: string;
    _code: string;
    _error: string;
    updateComplete: Promise<boolean>;
};

function isDesktopPage(el: Element): el is DesktopPage {
    return el instanceof HTMLElement
        && '_status' in el
        && typeof el._status === 'string'
        && '_code' in el
        && '_error' in el
        && 'updateComplete' in el
        && el.updateComplete instanceof Promise;
}

function approveFields(raw: string): { code_challenge: string; handoff_state: string; callback_port: number } {
    const parsed: unknown = JSON.parse(raw);
    if (typeof parsed !== 'object' || parsed === null) {
        throw new Error('desktop auth approve body required');
    }
    if (!('code_challenge' in parsed) || !('handoff_state' in parsed) || !('callback_port' in parsed)) {
        throw new Error('desktop auth approve fields required');
    }
    const codeChallenge = parsed.code_challenge;
    const handoffState = parsed.handoff_state;
    const callbackPort = parsed.callback_port;
    if (typeof codeChallenge !== 'string' || typeof handoffState !== 'string' || typeof callbackPort !== 'number') {
        throw new Error('desktop auth approve fields required');
    }
    return { code_challenge: codeChallenge, handoff_state: handoffState, callback_port: callbackPort };
}

function page(): DesktopPage {
    const el = document.querySelector('desktop-auth-page');
    if (el === null || !isDesktopPage(el)) throw new Error('desktop auth page required');
    return el;
}

function cardOf(root: DesktopPage): HTMLElement {
    const card = shadow(root).querySelector('.card');
    if (!(card instanceof HTMLElement)) throw new Error('desktop auth card required');
    return card;
}

function cta(root: DesktopPage): HTMLButtonElement {
    const button = shadow(root).querySelector('button.cta');
    if (!(button instanceof HTMLButtonElement)) throw new Error('desktop auth button required');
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

describe('desktop auth opacity', function () {
    this.timeout(20_000);
    let restoreFetch = (): void => {};
    const startUrl = window.location.pathname + window.location.search;

    beforeEach(async () => {
        resetPlatformState();
        bootstrapTestBus();
        await ensureTokensLoaded();
        await setViewport({ width: 1100, height: 900 });
        document.body.style.margin = '0';
        document.body.style.background = 'var(--bg-primary)';
        history.replaceState(null, '', '/desktop-auth?challenge=chal-1&state=st-1&callback_port=9');
    });

    afterEach(() => {
        restoreFetch();
        history.replaceState(null, '', startUrl);
        fixtureCleanup();
    });

    it('создание ключа гасит подтверждение общей непрозрачностью', async () => {
        let fetches = 0;
        let lastBody = '';
        const resolvers: Array<(response: Response) => void> = [];
        const realFetch = window.fetch.bind(window);
        window.fetch = async (_input: RequestInfo | URL, init?: RequestInit) => {
            fetches += 1;
            if (!init || typeof init.body !== 'string') {
                throw new Error('desktop auth approve body required');
            }
            lastBody = init.body;
            return new Promise((resolve) => {
                resolvers.push(resolve);
            });
        };
        restoreFetch = () => {
            window.fetch = realFetch;
        };

        await fixture<TestEl>(html`
            <span id="muted" style="display:none;opacity:var(--opacity-disabled);"></span>
            <desktop-auth-page></desktop-auth-page>
        `);
        const muted = document.querySelector('#muted');
        if (!(muted instanceof HTMLElement)) throw new Error('desktop auth opacity probe required');
        const mutedOpacity = getComputedStyle(muted).opacity;
        const root = page();
        await elementUpdated(root);

        const wrap = shadow(root).querySelector('.wrap');
        if (!(wrap instanceof HTMLElement)) throw new Error('desktop auth wrap required');
        expect(getComputedStyle(wrap).paddingTop).to.equal('24px');
        const card = cardOf(root);
        expect(getComputedStyle(card).paddingTop).to.equal('36px');
        expect(getComputedStyle(card).paddingLeft).to.equal('32px');
        expect(getComputedStyle(card).borderRadius).to.equal('24px');
        const title = shadow(root).querySelector('h1');
        if (!(title instanceof HTMLElement) || title.textContent === null) throw new Error('desktop auth title required');
        expect(title.textContent.trim()).to.equal('Вход в Linnex Desktop');
        expect(getComputedStyle(title).fontSize).to.equal('20px');
        const button = cta(root);
        expect(button.disabled).to.equal(false);
        expect(button.textContent?.trim()).to.equal('Разрешить вход');
        expect(getComputedStyle(button).opacity).to.equal('1');
        expect(shadow(root).querySelector('.code')).to.equal(null);
        await shoot(card, READY_SHOT);

        button.click();
        await waitUntil(() => cta(root).disabled === true, 'desktop auth busy', { timeout: 3000 });
        expect(fetches).to.equal(1);
        const sent = approveFields(lastBody);
        expect(sent.code_challenge).to.equal('chal-1');
        expect(sent.handoff_state).to.equal('st-1');
        expect(sent.callback_port).to.equal(9);
        expect(cta(root).textContent?.trim()).to.equal('Создаём ключ…');
        expect(getComputedStyle(cta(root)).opacity).to.equal(mutedOpacity);
        expect(getComputedStyle(cta(root)).cursor).to.equal('default');
        cta(root).click();
        expect(fetches).to.equal(1);
        await shoot(card, BUSY_SHOT);

        const busyResolve = resolvers[0];
        if (busyResolve === undefined) throw new Error('desktop auth request required');
        busyResolve(new Response(JSON.stringify({ detail: 'login required' }), {
            status: 401,
            headers: { 'Content-Type': 'application/json' },
        }));
        await waitUntil(() => cta(root).disabled === false, 'desktop auth rejected', { timeout: 3000 });
        const error = shadow(root).querySelector('.error');
        if (!(error instanceof HTMLElement) || error.textContent === null) throw new Error('desktop auth error required');
        expect(error.textContent.trim()).to.equal('Сначала войдите в аккаунт — после входа вернитесь на эту страницу.');
        expect(getComputedStyle(cta(root)).opacity).to.equal('1');
        expect(cta(root).textContent?.trim()).to.equal('Разрешить вход');
        await shoot(card, ERROR_SHOT);

        cta(root).click();
        await waitUntil(() => fetches === 2, 'desktop auth retry', { timeout: 3000 });
        const retryResolve = resolvers[1];
        if (retryResolve === undefined) throw new Error('desktop auth retry required');
        retryResolve(new Response(JSON.stringify({ handoff_code: '' }), {
            status: 200,
            headers: { 'Content-Type': 'application/json' },
        }));
        await waitUntil(() => root._status === 'error', 'empty handoff', { timeout: 3000 });
        const emptyError = shadow(root).querySelector('.error');
        if (!(emptyError instanceof HTMLElement) || emptyError.textContent === null) throw new Error('empty code error required');
        expect(emptyError.textContent).to.contain('empty handoff code');
        expect(cta(root).disabled).to.equal(false);

        root._status = 'redirecting';
        root._code = 'handoff-7f3a';
        root._error = '';
        await elementUpdated(root);
        expect(shadow(root).querySelector('button.cta')).to.equal(null);
        const code = shadow(root).querySelector('.code');
        if (!(code instanceof HTMLElement) || code.textContent === null) throw new Error('handoff code required');
        expect(code.textContent.trim()).to.equal('handoff-7f3a');
        const hint = shadow(root).querySelector('.hint');
        if (!(hint instanceof HTMLElement) || hint.textContent === null) throw new Error('handoff hint required');
        expect(hint.textContent.trim()).to.equal('Код одноразовый и живёт 60 секунд.');
        await shoot(cardOf(root), CODE_SHOT);
    });
});
