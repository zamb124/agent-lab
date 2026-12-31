/**
 * Вход покупателя: продолжение и способ входа на общей непрозрачности.
 * Пустой код и неверный номер оставляют лист на месте и объясняют причину.
 */

import { contrast } from '../helpers/contrast.js';
import { fixture, fixtureCleanup, html, expect, elementUpdated, waitUntil } from '../helpers/render.js';
import { resetPlatformState, bootstrapTestBus } from '../helpers/reset.js';
import { executeServerCommand, setViewport } from '@web/test-runner-commands';
import { ensureTokensLoaded, shadow, type TestEl } from '../helpers/dom.js';
import '@platform/lib/components/platform-customer-auth.js';

const PHONE_READY = '/tmp/customer-auth-phone-ready.png';
const PHONE_BUSY = '/tmp/customer-auth-phone-busy.png';
const METHODS_READY = '/tmp/customer-auth-methods-ready.png';
const METHODS_BUSY = '/tmp/customer-auth-methods-busy.png';
const CODE_EMPTY = '/tmp/customer-auth-code-empty.png';
const PHONE_ERROR = '/tmp/customer-auth-phone-error.png';

type AuthEl = HTMLElement & {
    open: () => Promise<void>;
    _phone: string;
    _code: string;
    _step: string;
    _busy: boolean;
    _resendIn: number;
    updateComplete: Promise<boolean>;
};

function isAuth(el: Element): el is AuthEl {
    return el instanceof HTMLElement
        && 'open' in el
        && typeof el.open === 'function'
        && '_phone' in el
        && '_step' in el
        && '_busy' in el
        && 'updateComplete' in el
        && el.updateComplete instanceof Promise;
}

function auth(): AuthEl {
    const el = document.querySelector('platform-customer-auth');
    if (el === null || !isAuth(el)) throw new Error('customer auth required');
    return el;
}

function sheetOf(root: AuthEl): HTMLElement {
    const sheet = shadow(root).querySelector('.sheet');
    if (!(sheet instanceof HTMLElement)) throw new Error('customer auth sheet required');
    return sheet;
}

function primary(root: AuthEl): HTMLButtonElement {
    const button = shadow(root).querySelector('button.primary');
    if (!(button instanceof HTMLButtonElement)) throw new Error('customer auth primary required');
    return button;
}

function methodButtons(root: AuthEl): HTMLButtonElement[] {
    return [...shadow(root).querySelectorAll('button.method')].filter(
        (node): node is HTMLButtonElement => node instanceof HTMLButtonElement,
    );
}

function byLabel(root: AuthEl, label: string): HTMLButtonElement {
    const found = methodButtons(root).find((button) => {
        const text = button.textContent;
        return text !== null && text.includes(label);
    });
    if (found === undefined) throw new Error(`method ${label} required`);
    return found;
}

function isRecord(value: unknown): value is Record<string, unknown> {
    return typeof value === 'object' && value !== null;
}

function bodyOf(init: RequestInit | undefined): Record<string, unknown> {
    if (!init || typeof init.body !== 'string') throw new Error('customer auth body required');
    const parsed: unknown = JSON.parse(init.body);
    if (!isRecord(parsed)) throw new Error('customer auth body required');
    return parsed;
}

async function shoot(el: HTMLElement, path: string): Promise<void> {
    const box = el.getBoundingClientRect();
    if (box.width < 280 || box.height < 180 || box.top < 0 || box.bottom > window.innerHeight) {
        throw new Error(`customer auth clip ${path} ${box.x},${box.y} ${box.width}x${box.height}`);
    }
    await executeServerCommand('review-screenshot', {
        path,
        x: box.x,
        y: box.y,
        width: box.width,
        height: box.height,
    });
}

describe('customer auth opacity', function () {
    this.timeout(20_000);
    let restoreFetch = (): void => {};

    beforeEach(async () => {
        resetPlatformState();
        bootstrapTestBus();
        await ensureTokensLoaded();
        await setViewport({ width: 1100, height: 900 });
        document.body.style.margin = '0';
        document.body.style.background = 'var(--bg-primary)';
    });

    afterEach(() => {
        restoreFetch();
        fixtureCleanup();
    });

    it('продолжение и способ входа гаснут общей непрозрачностью', async () => {
        const startResolvers: Array<(response: Response) => void> = [];
        const methodResolvers: Array<(response: Response) => void> = [];
        const verifyResolvers: Array<(response: Response) => void> = [];
        let starts = 0;
        let methods = 0;
        const realFetch = window.fetch.bind(window);
        window.fetch = (input: RequestInfo | URL, init?: RequestInit) => {
            const url = String(input);
            if (url.endsWith('/me')) {
                return Promise.resolve(new Response('{}', { status: 401 }));
            }
            if (url.endsWith('/start')) {
                starts += 1;
                const sent = bodyOf(init);
                if (starts === 1 && sent.phone !== '+7 999 123-45-67') {
                    throw new Error('customer auth phone required');
                }
                if (sent.company_id !== 'cmp_yard') throw new Error('customer auth company required');
                return new Promise((resolve) => {
                    startResolvers.push(resolve);
                });
            }
            if (url.endsWith('/method')) {
                methods += 1;
                const sent = bodyOf(init);
                if (sent.method !== 'sms_code') throw new Error('customer auth method required');
                return new Promise((resolve) => {
                    methodResolvers.push(resolve);
                });
            }
            if (url.endsWith('/verify')) {
                const sent = bodyOf(init);
                if (sent.code !== '4821') throw new Error('customer auth code required');
                return new Promise((resolve) => {
                    verifyResolvers.push(resolve);
                });
            }
            throw new Error(`customer auth unexpected ${url}`);
        };
        restoreFetch = () => {
            window.fetch = realFetch;
        };

        await fixture<TestEl>(html`
            <span id="muted" style="display:none;opacity:var(--opacity-disabled);"></span>
            <platform-customer-auth
                api-base="/shop/api/v1/public/customer-auth"
                company-id="cmp_yard"
                locale="ru"
                theme="light"
            ></platform-customer-auth>
        `);
        const muted = document.querySelector('#muted');
        if (!(muted instanceof HTMLElement)) throw new Error('customer auth opacity probe required');
        const mutedOpacity = getComputedStyle(muted).opacity;
        const root = auth();
        await root.open();
        await waitUntil(() => shadow(root).querySelector('input') instanceof HTMLInputElement, 'phone step', { timeout: 3000 });
        const sheet = sheetOf(root);
        await waitUntil(() => getComputedStyle(sheet).opacity === '1', 'sheet shown', { timeout: 3000 });

        expect(getComputedStyle(sheet).paddingTop).to.equal('12px');
        expect(getComputedStyle(sheet).paddingLeft).to.equal('24px');
        const sheetStyle = getComputedStyle(sheet);
        expect(sheetStyle.borderRadius).to.equal(sheetStyle.getPropertyValue('--radius-xl').trim());
        const title = shadow(root).querySelector('h2');
        if (!(title instanceof HTMLElement) || title.textContent === null) throw new Error('customer auth title required');
        expect(title.textContent.trim()).to.equal('Вход по номеру телефона');
        expect(getComputedStyle(title).fontSize).to.equal('20px');

        root._phone = '+7 999 123-45-67';
        await elementUpdated(root);
        const phone = shadow(root).querySelector('input');
        if (!(phone instanceof HTMLInputElement)) throw new Error('phone input required');
        expect(phone.value).to.equal('+7 999 123-45-67');
        expect(primary(root).disabled).to.equal(false);
        expect(primary(root).textContent?.trim()).to.equal('Продолжить');
        expect(getComputedStyle(primary(root)).opacity).to.equal('1');
        const face = getComputedStyle(primary(root));
        expect(contrast(face.color, face.backgroundColor)).to.be.at.least(4.5);
        expect(contrast(getComputedStyle(phone).borderTopColor, getComputedStyle(sheet).backgroundColor)).to.be.at.least(3);
        await shoot(sheet, PHONE_READY);

        primary(root).click();
        await waitUntil(() => primary(root).disabled === true, 'phone busy', { timeout: 3000 });
        expect(starts).to.equal(1);
        expect(getComputedStyle(primary(root)).opacity).to.equal(mutedOpacity);
        expect(getComputedStyle(primary(root)).cursor).to.equal('default');
        await waitUntil(() => getComputedStyle(primary(root)).boxShadow === 'none', 'phone shadow gone', { timeout: 3000 });
        primary(root).click();
        expect(starts).to.equal(1);
        await shoot(sheet, PHONE_BUSY);

        const startResolve = startResolvers[0];
        if (startResolve === undefined) throw new Error('start request required');
        startResolve(new Response(JSON.stringify({
            challenge_id: 'ch-1',
            methods: [
                { kind: 'sms_code', ui: 'code_input', priority: 1 },
                { kind: 'telegram_contact', ui: 'deep_link', priority: 2 },
            ],
        }), { status: 200, headers: { 'Content-Type': 'application/json' } }));
        await waitUntil(() => methodButtons(root).length === 2, 'methods', { timeout: 3000 });
        const telegram = byLabel(root, 'Telegram');
        const sms = byLabel(root, 'Код по SMS');
        expect(telegram.disabled).to.equal(false);
        expect(sms.disabled).to.equal(false);
        expect(getComputedStyle(telegram).opacity).to.equal('1');
        expect(getComputedStyle(sms).opacity).to.equal('1');
        await shoot(sheetOf(root), METHODS_READY);

        sms.click();
        await waitUntil(() => byLabel(root, 'Код по SMS').disabled === true, 'method busy', { timeout: 3000 });
        expect(methods).to.equal(1);
        expect(getComputedStyle(byLabel(root, 'Telegram')).opacity).to.equal(mutedOpacity);
        expect(getComputedStyle(byLabel(root, 'Код по SMS')).opacity).to.equal(mutedOpacity);
        expect(getComputedStyle(byLabel(root, 'Код по SMS')).cursor).to.equal('default');
        byLabel(root, 'Telegram').click();
        expect(methods).to.equal(1);
        const back = [...shadow(root).querySelectorAll('button.ghost')].find(
            (node) => node instanceof HTMLButtonElement && node.textContent !== null && node.textContent.includes('Назад'),
        );
        if (!(back instanceof HTMLButtonElement)) throw new Error('back required');
        expect(back.disabled).to.equal(false);
        await shoot(sheetOf(root), METHODS_BUSY);

        const methodResolve = methodResolvers[0];
        if (methodResolve === undefined) throw new Error('method request required');
        methodResolve(new Response(JSON.stringify({
            status: 'challenge_sent',
            challenge_id: 'ch-1',
            method: 'sms_code',
            expires_in: 60,
            resend_after: 0,
        }), { status: 200, headers: { 'Content-Type': 'application/json' } }));
        await waitUntil(() => root._step === 'code', 'code step', { timeout: 3000 });
        expect(primary(root).disabled).to.equal(true);
        expect(primary(root).textContent?.trim()).to.equal('Подтвердить');
        expect(getComputedStyle(primary(root)).opacity).to.equal(mutedOpacity);
        root._code = '   ';
        await elementUpdated(root);
        expect(primary(root).disabled).to.equal(true);
        await shoot(sheetOf(root), CODE_EMPTY);

        root._code = '4821';
        await elementUpdated(root);
        expect(primary(root).disabled).to.equal(false);
        expect(getComputedStyle(primary(root)).opacity).to.equal('1');
        primary(root).click();
        await waitUntil(() => primary(root).disabled === true, 'verify busy', { timeout: 3000 });
        const verifyResolve = verifyResolvers[0];
        if (verifyResolve === undefined) throw new Error('verify request required');
        verifyResolve(new Response(JSON.stringify({ detail: 'code_invalid' }), {
            status: 400,
            headers: { 'Content-Type': 'application/json' },
        }));
        await waitUntil(() => primary(root).disabled === false, 'code rejected', { timeout: 3000 });
        const error = shadow(root).querySelector('.err');
        if (!(error instanceof HTMLElement) || error.textContent === null) throw new Error('code error required');
        expect(error.textContent.trim()).to.equal('Неверный код');

        const backs = [...shadow(root).querySelectorAll('button.ghost')];
        const codeBack = backs.find(
            (node) => node instanceof HTMLButtonElement && node.textContent !== null && node.textContent.includes('Назад'),
        );
        if (!(codeBack instanceof HTMLButtonElement)) throw new Error('code back required');
        codeBack.click();
        await waitUntil(() => root._step === 'methods', 'back to methods', { timeout: 3000 });
        const methodsBack = [...shadow(root).querySelectorAll('button.ghost')].find(
            (node) => node instanceof HTMLButtonElement && node.textContent !== null && node.textContent.includes('Назад'),
        );
        if (!(methodsBack instanceof HTMLButtonElement)) throw new Error('methods back required');
        methodsBack.click();
        await waitUntil(() => root._step === 'phone', 'back to phone', { timeout: 3000 });
        root._phone = '';
        await elementUpdated(root);
        primary(root).click();
        await waitUntil(() => starts === 2, 'empty phone start', { timeout: 3000 });
        const emptyResolve = startResolvers[1];
        if (emptyResolve === undefined) throw new Error('empty phone request required');
        emptyResolve(new Response(JSON.stringify({ detail: 'invalid_phone' }), {
            status: 400,
            headers: { 'Content-Type': 'application/json' },
        }));
        await waitUntil(() => {
            const line = shadow(root).querySelector('.err');
            return line instanceof HTMLElement && line.textContent !== null && line.textContent.includes('Проверьте номер');
        }, 'invalid phone', { timeout: 3000 });
        expect(primary(root).disabled).to.equal(false);
        expect(getComputedStyle(primary(root)).opacity).to.equal('1');
        await shoot(sheetOf(root), PHONE_ERROR);
        await setViewport({ width: 390, height: 844 });
        try {
            const mobile = getComputedStyle(sheetOf(root));
            const radius = mobile.getPropertyValue('--radius-3xl').trim();
            expect(mobile.borderTopLeftRadius).to.equal(radius);
            expect(mobile.borderTopRightRadius).to.equal(radius);
            expect(mobile.borderBottomLeftRadius).to.equal('0px');
            expect(mobile.borderBottomRightRadius).to.equal('0px');
        } finally {
            await setViewport({ width: 1100, height: 900 });
        }
    });
});
