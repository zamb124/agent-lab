import { mockApiFetch } from '../helpers/fake-fetch.js';
/**
 * Поле сообщения: отправка и значки на общей непрозрачности.
 * Пустой черновик оставляет микрофон, длиннее лимита гасит отправку.
 */

import { fixture, fixtureCleanup, html, expect, elementUpdated, waitUntil } from '../helpers/render.js';
import { resetPlatformState, bootstrapTestBus } from '../helpers/reset.js';
import { CoreEvents, getPlatformBus } from '@platform/lib/events/index.js';
import { setDefaultI18nNamespace } from '@platform/lib/utils/i18n-namespace.js';
import { platformWs } from '@platform/lib/events/effects/ws.effect.js';
import { executeServerCommand, setViewport } from '@web/test-runner-commands';
import { ensureTokensLoaded, shadow, type TestEl } from '../helpers/dom.js';
import syncRu from '../../../../core/i18n/translations/ru/sync.json' with { type: 'json' };
import { messagesSendOp, messagesEditOp, messagesStoreSlice } from '../../../../apps/sync/ui/events/resources/messages.resource.js';
import { channelTypingOp, channelsResource } from '../../../../apps/sync/ui/events/resources/channels.resource.js';
import { companyMembersResource } from '../../../../apps/sync/ui/events/resources/members.resource.js';
import { platformFileCreateOp } from '@platform/lib/events/factories/platform-file-create.js';
import { SYNC_MESSAGE_TEXT_MAX_CHARS } from '../../../../apps/sync/ui/components/_helpers/sync-limits.js';
import '../../../../apps/sync/ui/components/sync-message-composer.js';

const EMPTY_SHOT = '/tmp/composer-empty.png';
const READY_SHOT = '/tmp/composer-ready.png';
const LIMIT_SHOT = '/tmp/composer-limit.png';
const realRequest = platformWs.request;

type Composer = HTMLElement & {
    channelId: string;
    _draft: string;
    updateComplete: Promise<boolean>;
};

function isComposer(el: Element): el is Composer {
    return el instanceof HTMLElement
        && 'channelId' in el
        && '_draft' in el
        && typeof el._draft === 'string'
        && 'updateComplete' in el
        && el.updateComplete instanceof Promise;
}

function composer(): Composer {
    const el = document.querySelector('sync-message-composer');
    if (el === null || !isComposer(el)) throw new Error('composer required');
    return el;
}

function sendButton(root: Composer): HTMLButtonElement {
    const button = shadow(root).querySelector('button.send');
    if (!(button instanceof HTMLButtonElement)) throw new Error('send button required');
    return button;
}

function iconButton(root: Composer, title: string): HTMLButtonElement {
    const found = [...shadow(root).querySelectorAll('button.icon')].find((node) => {
        return node instanceof HTMLButtonElement && node.getAttribute('title') === title;
    });
    if (!(found instanceof HTMLButtonElement)) throw new Error(`composer icon ${title} required`);
    return found;
}

function seedSync(): void {
    const bus = getPlatformBus();
    const previous = bus.getState().i18n.translations.ru;
    bus.dispatch(
        CoreEvents.I18N_LOCALE_LOADED,
        { locale: 'ru', bundle: { ...previous, sync: syncRu } },
        { source: 'system' },
    );
    bus.dispatch(
        CoreEvents.I18N_LOCALE_CHANGED,
        { locale: 'ru', default_namespace: 'sync' },
        { source: 'system' },
    );
}

async function shoot(el: HTMLElement, path: string): Promise<void> {
    await waitUntil(() => {
        const icons = shadow(el).querySelectorAll('platform-icon');
        return icons.length > 0 && Array.from(icons).every((icon) => icon.shadowRoot?.querySelector('svg'));
    }, 'composer SVG icons');
    const box = el.getBoundingClientRect();
    if (box.width < 280 || box.height < 48 || box.top < 0 || box.bottom > window.innerHeight) {
        throw new Error(`composer clip ${path} ${box.x},${box.y} ${box.width}x${box.height}`);
    }
    await executeServerCommand('review-screenshot', {
        path,
        x: box.x,
        y: box.y,
        width: box.width,
        height: box.height,
    });
}

describe('composer opacity', function () {
    this.timeout(20_000);

    let restoreFetch = (): void => {};

    beforeEach(async () => {
        resetPlatformState();
        setDefaultI18nNamespace('sync');
        platformWs.request = () => Promise.resolve({ items: [], total: 0 });
        restoreFetch = mockApiFetch(async () => Response.json({ items: [], total: 0 }));
        bootstrapTestBus({
            factories: [
                messagesSendOp,
                messagesEditOp,
                messagesStoreSlice,
                channelTypingOp,
                channelsResource,
                companyMembersResource,
                platformFileCreateOp,
            ],
        });
        seedSync();
        await ensureTokensLoaded();
        await setViewport({ width: 1100, height: 720 });
        document.body.style.margin = '0';
        document.body.style.background = 'var(--bg-primary)';
    });

    afterEach(() => {
        restoreFetch();
        platformWs.request = realRequest;
        fixtureCleanup();
    });

    it('ширина строки отправки не зависит от положения ассистента', async () => {
        await setViewport({ width: 320, height: 720 });
        await fixture(html`
            <sync-message-composer channel-id="ch-yard" style="--platform-launcher-inline-end-inset:80px"></sync-message-composer>
        `);
        const root = composer();
        const field = shadow(root).querySelector('textarea');
        if (!field) throw new Error('composer textarea required');
        const tools = shadow(root).querySelector<HTMLButtonElement>('.tools')!;
        const send = sendButton(root).getBoundingClientRect();
        expect(field.getBoundingClientRect().bottom).to.be.at.most(send.bottom);
        expect(field.getBoundingClientRect().left).to.be.at.least(tools.getBoundingClientRect().right);
        expect(field.getBoundingClientRect().right).to.be.at.most(send.left);
        expect(field.clientWidth).to.be.at.least(160);
        expect(send.right).to.be.greaterThan(innerWidth - 30);
        expect(tools.getAttribute('aria-expanded')).to.equal('false');
        tools.click();
        await elementUpdated(root);
        expect(tools.getAttribute('aria-expanded')).to.equal('true');
        expect(field.scrollHeight).to.be.at.most(field.clientHeight);
        const toggle = shadow(root).querySelector<HTMLButtonElement>('.emoji-anchor button');
        if (!toggle) throw new Error('emoji toggle required');
        toggle.click();
        await elementUpdated(root);
        const popup = shadow(root).querySelector('.emoji-popup');
        if (!popup) throw new Error('emoji popup required');
        const emoji = popup.querySelector('button');
        if (!emoji) throw new Error('emoji button required');
        expect(emoji.offsetWidth).to.equal(emoji.offsetHeight);
        expect(getComputedStyle(emoji).borderRadius).to.equal(getComputedStyle(root).getPropertyValue('--radius-full').trim());
        expect(popup.getBoundingClientRect().left).to.be.at.least(0);
        expect(popup.scrollWidth).to.be.at.most(popup.clientWidth);
        toggle.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true }));
        await elementUpdated(root);
        expect(tools.getAttribute('aria-expanded')).to.equal('false');
        expect(toggle.offsetWidth).to.equal(0);
        expect(shadow(root).activeElement).to.equal(tools);
        await setViewport({ width: 390, height: 720 });
        expect(field.clientWidth).to.be.at.least(240);
        const size = matchMedia('(pointer: coarse), (hover: none)').matches ? 48 : 44;
        for (const button of [tools, sendButton(root)]) {
            expect(button.offsetHeight).to.equal(size);
            expect(button.offsetWidth).to.equal(size);
        }
    });

    it('слишком длинный текст гасит отправку общей непрозрачностью', async () => {
        let sends = 0;
        platformWs.request = (opts) => {
            if (opts.type === 'sync/messages/send_requested') {
                sends += 1;
                return new Promise(() => {});
            }
            return Promise.resolve({ items: [], total: 0 });
        };
        await fixture<TestEl>(html`
            <span id="muted" style="display:none;opacity:var(--opacity-disabled);"></span>
            <div style="width:720px;">
                <sync-message-composer channel-id="ch-yard"></sync-message-composer>
            </div>
        `);
        const muted = document.querySelector('#muted');
        if (!(muted instanceof HTMLElement)) throw new Error('composer opacity probe required');
        const mutedOpacity = getComputedStyle(muted).opacity;
        const root = composer();
        await elementUpdated(root);
        seedSync();
        await waitUntil(() => sendButton(root).getAttribute('aria-label') === 'Голосовое сообщение', 'voice label', { timeout: 3000 });

        expect(getComputedStyle(root).paddingTop).to.equal('16px');
        expect(getComputedStyle(root).paddingLeft).to.equal('24px');
        const voice = sendButton(root);
        expect(voice.disabled).to.equal(false);
        expect(getComputedStyle(voice).opacity).to.equal('1');
        const field = shadow(root).querySelector('textarea');
        if (!(field instanceof HTMLTextAreaElement)) throw new Error('composer field required');
        expect(field.placeholder).to.equal('Сообщение…');
        root._draft = '   ';
        await elementUpdated(root);
        expect(sendButton(root).getAttribute('aria-label')).to.equal('Голосовое сообщение');
        root._draft = '';
        await elementUpdated(root);
        await shoot(root, EMPTY_SHOT);

        root._draft = 'Привет, верфь';
        await elementUpdated(root);
        const send = sendButton(root);
        expect(send.disabled).to.equal(false);
        expect(send.getAttribute('aria-label')).to.equal('Отправить');
        expect(getComputedStyle(send).opacity).to.equal('1');
        expect(iconButton(root, 'Файл').disabled).to.equal(false);
        expect(iconButton(root, 'Фото или видео').disabled).to.equal(false);
        expect(iconButton(root, 'Эмодзи').disabled).to.equal(false);
        for (const action of [send, ...['Файл', 'Фото или видео', 'Эмодзи'].map(label => iconButton(root, label))]) {
            const rect = action.getBoundingClientRect();
            expect(rect.width).to.equal(rect.height);
            expect(rect.height).to.equal(send.getBoundingClientRect().height);
            expect(action.querySelector('platform-icon')?.getAttribute('size')).to.equal('22');
        }
        await shoot(root, READY_SHOT);

        const file = iconButton(root, 'Файл');
        file.disabled = true;
        expect(getComputedStyle(file).opacity).to.equal(mutedOpacity);
        expect(getComputedStyle(file).cursor).to.equal('not-allowed');
        expect(getComputedStyle(iconButton(root, 'Фото или видео')).opacity).to.equal('1');
        file.disabled = false;

        root._draft = 'я'.repeat(SYNC_MESSAGE_TEXT_MAX_CHARS);
        await elementUpdated(root);
        expect(sendButton(root).disabled).to.equal(false);
        root._draft = 'я'.repeat(SYNC_MESSAGE_TEXT_MAX_CHARS + 1);
        await elementUpdated(root);
        const blocked = sendButton(root);
        expect(blocked.disabled).to.equal(true);
        expect(blocked.getAttribute('aria-label')).to.equal('Отправить');
        expect(getComputedStyle(blocked).opacity).to.equal(mutedOpacity);
        expect(getComputedStyle(blocked).cursor).to.equal('not-allowed');
        await waitUntil(() => getComputedStyle(sendButton(root)).boxShadow === 'none', 'send shadow gone', { timeout: 3000 });
        blocked.click();
        expect(sends).to.equal(0);
        const warn = shadow(root).querySelector('.warn');
        if (!(warn instanceof HTMLElement) || warn.textContent === null) throw new Error('limit warning required');
        expect(warn.textContent).to.contain('Слишком длинное сообщение');
        expect(warn.textContent).to.contain(String(SYNC_MESSAGE_TEXT_MAX_CHARS));
        await shoot(root, LIMIT_SHOT);
    });
});
