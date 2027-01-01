/**
 * Меню «Поделиться»: кнопки выдачи и отзыва на общей непрозрачности.
 * Ошибка сервера и пустой грант не оставляют меню в вечной загрузке без причины.
 */

import { fixture, fixtureCleanup, html, expect, elementUpdated, waitUntil } from '../helpers/render.js';
import { resetPlatformState, bootstrapTestBus } from '../helpers/reset.js';
import { executeServerCommand, setViewport } from '@web/test-runner-commands';
import { ensureTokensLoaded, shadow, type TestEl } from '../helpers/dom.js';
import '@platform/lib/flow-ui/components/flow-ui-share-menu.js';

const READY_SHOT = '/tmp/share-menu-ready.png';
const BUSY_SHOT = '/tmp/share-menu-busy.png';
const LINK_SHOT = '/tmp/share-menu-link.png';
const REVOKE_SHOT = '/tmp/share-menu-revoke.png';
const ERROR_SHOT = '/tmp/share-menu-error.png';

interface ShareGrant {
    grant_id: string;
}

interface ShareResult {
    share_url: string;
    grant: ShareGrant;
}

interface ShareRequest {
    permission: string;
    redactedPaths: string[];
}

type ShareMenu = HTMLElement & {
    host: {
        platformUiOrigin: string;
        createShare: (req: ShareRequest) => Promise<ShareResult>;
        revokeShare: (grantId: string) => Promise<void>;
    } | null;
    locale: string;
    canShare: boolean;
    embedPageUrl: string;
    contextId: string;
    updateComplete: Promise<boolean>;
};

function isShareMenu(el: Element): el is ShareMenu {
    return el instanceof HTMLElement
        && 'host' in el
        && 'canShare' in el
        && 'updateComplete' in el
        && el.updateComplete instanceof Promise;
}

function menu(): ShareMenu {
    const el = document.querySelector('flow-ui-share-menu');
    if (el === null || !isShareMenu(el)) throw new Error('share menu required');
    return el;
}

function shareCard(root: ShareMenu): HTMLElement {
    const card = shadow(root).querySelector('.share-card');
    if (!(card instanceof HTMLElement)) throw new Error('share card required');
    return card;
}

function byText(root: ShareMenu, label: string): HTMLButtonElement {
    const found = [...shadow(root).querySelectorAll('button.share-btn')].find((node) => {
        return node instanceof HTMLButtonElement
            && node.textContent !== null
            && node.textContent.trim() === label;
    });
    if (!(found instanceof HTMLButtonElement)) throw new Error(`share button ${label} required`);
    return found;
}

async function shoot(el: HTMLElement, path: string): Promise<void> {
    const box = el.getBoundingClientRect();
    if (box.width < 240 || box.height < 80 || box.top < 0 || box.bottom > window.innerHeight || box.left < 0) {
        throw new Error(`share clip ${path} ${box.x},${box.y} ${box.width}x${box.height}`);
    }
    await executeServerCommand('review-screenshot', {
        path,
        x: box.x,
        y: box.y,
        width: box.width,
        height: box.height,
    });
}

describe('share menu opacity', function () {
    this.timeout(20_000);

    beforeEach(async () => {
        resetPlatformState();
        bootstrapTestBus();
        await ensureTokensLoaded();
        await setViewport({ width: 1100, height: 860 });
        document.body.style.margin = '0';
        document.body.style.background = 'var(--bg-primary)';
    });

    afterEach(() => {
        fixtureCleanup();
    });

    it('не переносит ссылку, права и поздний ответ в другой диалог', async () => {
        await fixture(html`<flow-ui-share-menu locale="ru" can-share></flow-ui-share-menu>`);
        const share = menu();
        const creates: ((result: ShareResult) => void)[] = [];
        const issued: Event[] = [];
        share.addEventListener('flow-ui-share-created', event => issued.push(event));
        share.host = {
            platformUiOrigin: '',
            createShare: () => new Promise(resolve => creates.push(resolve)),
            revokeShare: async () => {},
        };
        share.contextId = 'a';
        await elementUpdated(share);
        const result = { share_url: 'https://yard.example/s/a', grant: { grant_id: 'a' } };
        for (const change of ['session', 'rights', 'none']) {
            const panel = shadow(share).querySelector('details.share');
            const trigger = panel?.querySelector('summary');
            if (!(panel instanceof HTMLDetailsElement) || !trigger) throw new Error('share trigger required');
            trigger.click();
            byText(share, 'Может писать').click();
            await elementUpdated(share);
            byText(share, 'Создать ссылку').click();
            const done = creates.shift();
            if (!done) throw new Error('expected share creation');
            if (change === 'session') share.contextId = 'b';
            if (change === 'rights') share.canShare = false;
            await elementUpdated(share);
            done(result);
            await elementUpdated(share);
            if (change === 'none') break;
            expect(issued).to.have.length(0);
            expect(shadow(share).querySelector('.share-result')).to.equal(null);
            expect(panel.open).to.equal(false);
            if (!share.canShare) {
                share.canShare = true;
                await elementUpdated(share);
            }
            expect(byText(share, 'Только просмотр').getAttribute('aria-pressed')).to.equal('true');
        }
        expect(issued).to.have.length(1);
        expect(shadow(share).querySelector('.share-result')).to.be.ok;
        share.contextId = 'c';
        await elementUpdated(share);
        expect(shadow(share).querySelector('.share-result')).to.equal(null);
    });

    it('показывает ручное копирование при отказе и возвращает фокус по Escape', async () => {
        await fixture(html`<flow-ui-share-menu locale="ru" embed-page-url="https://yard.example/embed/a"></flow-ui-share-menu>`);
        const share = menu();
        share.host = {
            platformUiOrigin: '',
            createShare: async () => { throw new Error('unexpected grant'); },
            revokeShare: async () => {},
        };
        await elementUpdated(share);
        const root = shadow(share);
        const details = root.querySelector('details');
        const trigger = root.querySelector('summary');
        const input = root.querySelector('input');
        if (!details || !trigger || !input) throw new Error('embed controls required');
        const original = Object.getOwnPropertyDescriptor(navigator, 'clipboard');
        try {
            Object.defineProperty(navigator, 'clipboard', {
                configurable: true, value: { writeText: async () => { throw new Error('denied'); } },
            });
            trigger.click();
            byText(share, 'Копировать').click();
            await waitUntil(() => !!root.querySelector('[role=alert]'), 'manual copy');
            expect(input.selectionStart).to.equal(0);
            expect(input.selectionEnd).to.equal(input.value.length);
            const escape = new KeyboardEvent('keydown', { key: 'Escape', bubbles: true, cancelable: true });
            input.dispatchEvent(escape);
            expect(escape.defaultPrevented).to.equal(true);
            expect(details.open).to.equal(false);
            expect(root.activeElement).to.equal(trigger);
            trigger.click();
            await elementUpdated(share);
            document.body.dispatchEvent(new PointerEvent('pointerdown', { bubbles: true }));
            expect(details.open).to.equal(false);
        } finally {
            if (original) Object.defineProperty(navigator, 'clipboard', original);
            else Reflect.deleteProperty(navigator, 'clipboard');
        }
    });

    it('создание и отзыв ссылки гасят кнопки общей непрозрачностью', async () => {
        const creates: ShareRequest[] = [];
        const createResolvers: Array<(value: ShareResult) => void> = [];
        const createRejecters: Array<(error: Error) => void> = [];
        const revokeResolvers: Array<() => void> = [];
        const revoked: string[] = [];
        const root = await fixture<TestEl>(html`
            <span id="muted" style="display:none;opacity:var(--opacity-disabled);"></span>
            <div style="display:flex;justify-content:flex-end;width:min(760px,100%);height:520px;padding:24px;box-sizing:border-box;">
                <flow-ui-share-menu locale="ru" can-share embed-page-url="https://yard.example/embed/hull"></flow-ui-share-menu>
            </div>
        `);
        const muted = document.querySelector('#muted');
        if (!(muted instanceof HTMLElement)) throw new Error('share opacity probe required');
        const mutedOpacity = getComputedStyle(muted).opacity;
        const share = menu();
        share.host = {
            platformUiOrigin: '',
            createShare: (req) => {
                creates.push(req);
                return new Promise((resolve, reject) => {
                    createResolvers.push(resolve);
                    createRejecters.push(reject);
                });
            },
            revokeShare: (grantId) => {
                revoked.push(grantId);
                return new Promise((resolve) => {
                    revokeResolvers.push(resolve);
                });
            },
        };
        await elementUpdated(share);
        const details = shadow(share).querySelector('details.share');
        if (!(details instanceof HTMLDetailsElement)) throw new Error('share details required');
        details.open = true;
        await elementUpdated(share);
        const card = shareCard(share);
        expect(getComputedStyle(card).paddingTop).to.equal('16px');
        expect(getComputedStyle(card).paddingLeft).to.equal('16px');
        expect(getComputedStyle(card).borderRadius).to.equal('16px');
        const title = shadow(share).querySelector('.share-card .title');
        if (!(title instanceof HTMLElement) || title.textContent === null) throw new Error('share title required');
        expect(title.textContent.trim()).to.equal('Поделиться сессией');
        expect(getComputedStyle(title).fontFamily).to.contain('Inter');
        const view = byText(share, 'Только просмотр');
        const edit = byText(share, 'Может писать');
        expect(view.disabled).to.equal(false);
        expect(edit.disabled).to.equal(false);
        expect(getComputedStyle(view).opacity).to.equal('1');
        expect(getComputedStyle(edit).opacity).to.equal('1');
        for (const button of [view, edit]) {
            expect(getComputedStyle(button).borderRadius).to.equal('9999px');
        }
        await shoot(card, READY_SHOT);

        await setViewport({ width: 320, height: 640 });
        const embedMenu = shadow(share).querySelector('details.embed');
        if (!(embedMenu instanceof HTMLDetailsElement)) throw new Error('embed required');
        for (const panel of [embedMenu, details]) {
            panel.open = true;
            await elementUpdated(share);
            expect(shadow(share).querySelectorAll('details[open]').length).to.equal(1);
            const popup = panel.querySelector('.card');
            if (!(popup instanceof HTMLElement)) throw new Error('menu card required');
            expect(getComputedStyle(popup).borderRadius).to.equal('24px');
            expect(popup.getBoundingClientRect().right).to.be.at.most(window.innerWidth);
            expect(popup.scrollWidth).to.be.at.most(popup.clientWidth);
            for (const control of popup.querySelectorAll('button, input')) {
                expect(control.getBoundingClientRect().height).to.be.at.least(44);
            }
            await shoot(popup, `/tmp/share-menu-${panel.className}-320.png`);
        }
        await setViewport({ width: 1100, height: 860 });

        expect(view.getAttribute('aria-pressed')).to.equal('true');
        expect(card.textContent).to.contain('24 часов');
        edit.click();
        await elementUpdated(share);
        expect(edit.getAttribute('aria-pressed')).to.equal('true');
        expect(card.textContent).to.contain('писать в этот диалог');
        expect(creates.length).to.equal(0);
        view.click();
        await elementUpdated(share);
        const confirm = byText(share, 'Создать ссылку');
        confirm.click();
        confirm.click();
        await waitUntil(() => byText(share, 'Только просмотр').disabled === true, 'share creating', { timeout: 3000 });
        await waitUntil(() => getComputedStyle(byText(share, 'Только просмотр')).opacity === mutedOpacity, 'share fade', { timeout: 3000 });
        expect(creates.length).to.equal(1);
        const created = creates[0];
        if (created === undefined) throw new Error('share request required');
        expect(created.permission).to.equal('viewer');
        expect(created.redactedPaths.length).to.equal(0);
        expect(byText(share, 'Может писать').disabled).to.equal(true);
        expect(getComputedStyle(byText(share, 'Может писать')).opacity).to.equal(mutedOpacity);
        expect(getComputedStyle(byText(share, 'Только просмотр')).cursor).to.equal('wait');
        byText(share, 'Может писать').click();
        expect(creates.length).to.equal(1);
        expect(byText(share, 'Создаём отзывную ссылку…').disabled).to.equal(true);
        await shoot(shareCard(share), BUSY_SHOT);

        const resolveCreate = createResolvers[0];
        if (resolveCreate === undefined) throw new Error('share resolver required');
        resolveCreate({
            share_url: 'https://yard.example/s/hull-7',
            grant: { grant_id: 'grant-7' },
        });
        await waitUntil(() => {
            const input = shadow(share).querySelector('.share-result input');
            return input instanceof HTMLInputElement && input.value === 'https://yard.example/s/hull-7';
        }, 'share link', { timeout: 3000 });
        expect(card.querySelector('.options')).to.equal(null);
        expect(getComputedStyle(byText(share, 'Копировать')).opacity).to.equal('1');
        expect(byText(share, 'Отозвать ссылку').disabled).to.equal(false);
        await shoot(shareCard(share), LINK_SHOT);

        byText(share, 'Отозвать ссылку').click();
        await waitUntil(() => byText(share, 'Отозвать ссылку').disabled === true, 'share revoking', { timeout: 3000 });
        await waitUntil(() => getComputedStyle(byText(share, 'Отозвать ссылку')).opacity === mutedOpacity, 'revoke fade', { timeout: 3000 });
        expect(revoked).to.deep.equal(['grant-7']);
        expect(byText(share, 'Копировать').disabled).to.equal(false);
        expect(getComputedStyle(byText(share, 'Копировать')).opacity).to.equal('1');
        const creatingWhileRevoke = [...shadow(share).querySelectorAll('.share-card .copy')].some((node) => {
            return node.textContent !== null && node.textContent.includes('Создаём отзывную ссылку');
        });
        expect(creatingWhileRevoke).to.equal(false);
        byText(share, 'Отозвать ссылку').click();
        expect(revoked.length).to.equal(1);
        await shoot(shareCard(share), REVOKE_SHOT);

        const resolveRevoke = revokeResolvers[0];
        if (resolveRevoke === undefined) throw new Error('revoke resolver required');
        resolveRevoke();
        await waitUntil(() => shadow(share).querySelector('.share-result') === null, 'share cleared', { timeout: 3000 });
        expect(byText(share, 'Может писать').disabled).to.equal(false);

        byText(share, 'Может писать').click();
        await elementUpdated(share);
        byText(share, 'Создать ссылку').click();
        await waitUntil(() => creates.length === 2, 'editor share', { timeout: 3000 });
        const editorRequest = creates[1];
        if (editorRequest === undefined || editorRequest.permission !== 'editor') {
            throw new Error('editor share required');
        }
        const rejectCreate = createRejecters[1];
        if (rejectCreate === undefined) throw new Error('share rejecter required');
        const errors: unknown[] = [];
        share.addEventListener('flow-ui-error', event => { if (event instanceof CustomEvent) errors.push(event.detail); });
        const issue = new Error('Сервер не выдал ссылку');
        rejectCreate(issue);
        await waitUntil(() => {
            const alert = shadow(share).querySelector('.error');
            return alert instanceof HTMLElement && alert.textContent !== null && alert.textContent.includes('Не удалось создать ссылку');
        }, 'share error', { timeout: 3000 });
        expect(byText(share, 'Может писать').disabled).to.equal(false);
        await waitUntil(() => getComputedStyle(byText(share, 'Только просмотр')).opacity === '1', 'share restored', { timeout: 3000 });
        expect(errors).to.deep.equal([{ error: issue, operation: 'share' }]);
        await shoot(shareCard(share), ERROR_SHOT);

        byText(share, 'Создать ссылку').click();
        const malformed = createResolvers[2];
        if (!malformed) throw new Error('missing grant case required');
        malformed({ share_url: 'https://yard.example/s/empty', grant: { grant_id: '' } });
        await elementUpdated(share);
        expect(card.querySelector('.share-result')).to.equal(null);
        expect(byText(share, 'Создать ссылку').disabled).to.equal(false);

        share.canShare = false;
        await elementUpdated(share);
        expect(shadow(share).querySelector('details.share')).to.equal(null);
        const embed = shadow(share).querySelector('details.embed');
        if (!(embed instanceof HTMLDetailsElement)) throw new Error('embed menu required');
        embed.open = true;
        await elementUpdated(share);
        const embedCopy = byText(share, 'Копировать');
        expect(embedCopy.disabled).to.equal(false);

        share.host = null;
        await elementUpdated(share);
        expect(shadow(share).querySelector('details')).to.equal(null);
        expect(root).to.be.ok;
    });
});
