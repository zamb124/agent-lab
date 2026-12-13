import { mockApiFetch } from '../helpers/fake-fetch.js';
/**
 * Поле сообщения: отмена правки на общей непрозрачности, пока сохранение идёт.
 * Пустой черновик правки не оставляет полосу. Ответ на сообщение отмену не гасит.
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
import { channelTypingOp } from '../../../../apps/sync/ui/events/resources/channels.resource.js';
import { companyMembersResource } from '../../../../apps/sync/ui/events/resources/members.resource.js';
import { platformFileCreateOp } from '@platform/lib/events/factories/platform-file-create.js';
import '../../../../apps/sync/ui/components/sync-message-composer.js';

const READY_SHOT = '/tmp/composer-edit-ready.png';
const BUSY_SHOT = '/tmp/composer-edit-busy.png';
const realRequest = platformWs.request;

type Composer = HTMLElement & {
    channelId: string;
    _draft: string;
    updateComplete: Promise<boolean>;
};

function isComposer(el: Element): el is Composer {
    return el instanceof HTMLElement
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

function cancelButton(root: Composer): HTMLButtonElement {
    const button = shadow(root).querySelector('button.cancel');
    if (!(button instanceof HTMLButtonElement)) throw new Error('edit cancel required');
    return button;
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
    if (box.width < 280 || box.height < 64 || box.top < 0 || box.bottom > window.innerHeight) {
        throw new Error(`edit clip ${path} ${box.x},${box.y} ${box.width}x${box.height}`);
    }
    await executeServerCommand('review-screenshot', {
        path,
        x: box.x,
        y: box.y,
        width: box.width,
        height: box.height,
    });
}

describe('composer edit cancel opacity', function () {
    this.timeout(20_000);

    let restoreFetch = (): void => {};

    beforeEach(async () => {
        resetPlatformState();
        setDefaultI18nNamespace('sync');
        platformWs.request = () => new Promise(() => {});
        restoreFetch = mockApiFetch(async () => Response.json({ items: [], total: 0 }));
        bootstrapTestBus({
            factories: [
                messagesSendOp,
                messagesEditOp,
                messagesStoreSlice,
                channelTypingOp,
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

    it('сохранение правки гасит отмену общей непрозрачностью', async () => {
        const root = await fixture<TestEl>(html`
            <span id="muted" style="display:none;opacity:var(--opacity-disabled);"></span>
            <div style="width:720px;">
                <sync-message-composer .channelId=${'ch-yard'}></sync-message-composer>
            </div>
        `);
        const muted = document.querySelector('#muted');
        if (!(muted instanceof HTMLElement)) throw new Error('edit opacity probe required');
        const mutedOpacity = getComputedStyle(muted).opacity;
        const composerEl = composer();
        await elementUpdated(composerEl);
        seedSync();
        getPlatformBus().dispatch('sync/messages_store/history_older_loaded', {
            channelId: 'ch-yard',
            items: [{
                message_id: 'msg-hull',
                channel_id: 'ch-yard',
                contents: [{ type: 'text/plain', data: { body: 'Срок поставки корпуса' } }],
                sender: { display_name: 'Мария Соколова', user_id: 'user-2' },
            }],
            hasOlder: false,
        }, { source: 'local' });
        await elementUpdated(composerEl);
        getPlatformBus().dispatch('sync/messages_store/edit_mode_set', {
            messageId: 'msg-hull',
        }, { source: 'local' });
        await elementUpdated(composerEl);
        getPlatformBus().dispatch('sync/messages_store/edit_mode_set', {
            messageId: 'msg-hull',
        }, { source: 'local' });
        await elementUpdated(composerEl);
        await waitUntil(() => {
            const bar = shadow(composerEl).querySelector('.mode-bar');
            return bar instanceof HTMLElement && bar.textContent !== null && bar.textContent.includes('Редактирование');
        }, 'edit bar', { timeout: 3000 });
        const field = shadow(composerEl).querySelector('textarea');
        if (!(field instanceof HTMLTextAreaElement)) throw new Error('edit field required');
        expect(field.value).to.equal('Срок поставки корпуса');
        const sample = document.createElement('span');
        sample.style.color = 'var(--text-primary)';
        sample.style.fontFamily = 'var(--font-sans)';
        document.body.append(sample);
        try {
            expect(getComputedStyle(field).color).to.equal(getComputedStyle(sample).color);
            expect(getComputedStyle(field).fontFamily).to.equal(getComputedStyle(sample).fontFamily);
            expect(field.clientHeight).to.be.at.least(40);
        } finally {
            sample.remove();
        }
        const cancel = cancelButton(composerEl);
        expect(cancel.disabled).to.equal(false);
        expect(cancel.getAttribute('title')).to.equal('Отмена');
        expect(getComputedStyle(cancel).opacity).to.equal('1');
        expect(getComputedStyle(composerEl).paddingTop).to.equal('16px');
        expect(getComputedStyle(composerEl).paddingLeft).to.equal('24px');
        await shoot(composerEl, READY_SHOT);

        getPlatformBus().dispatch('sync/messages_edit/requested', {
            channel_id: 'ch-yard',
            message_id: 'msg-hull',
        }, { source: 'local' });
        await waitUntil(() => cancelButton(composerEl).disabled === true, 'edit saving', { timeout: 3000 });
        await waitUntil(() => getComputedStyle(cancelButton(composerEl)).opacity === mutedOpacity, 'cancel fade', { timeout: 3000 });
        expect(getComputedStyle(cancelButton(composerEl)).cursor).to.equal('not-allowed');
        const bar = shadow(composerEl).querySelector('.mode-bar');
        if (!(bar instanceof HTMLElement) || bar.textContent === null) throw new Error('saving bar required');
        expect(bar.textContent).to.contain('Сохраняем…');
        const send = shadow(composerEl).querySelector('button.send');
        if (!(send instanceof HTMLButtonElement)) throw new Error('edit send required');
        expect(send.disabled).to.equal(true);
        expect(send.getAttribute('aria-label')).to.equal('Сохраняем…');
        expect(getComputedStyle(send).opacity).to.equal(mutedOpacity);
        cancelButton(composerEl).click();
        expect(shadow(composerEl).querySelector('.mode-bar')).to.equal(bar);
        await shoot(composerEl, BUSY_SHOT);

        getPlatformBus().dispatch('sync/messages_store/edit_mode_set', { messageId: null }, { source: 'local' });
        getPlatformBus().dispatch('sync/messages_store/reply_mode_set', { messageId: 'msg-hull' }, { source: 'local' });
        await elementUpdated(composerEl);
        await waitUntil(() => {
            const reply = shadow(composerEl).querySelector('.mode-bar');
            return reply instanceof HTMLElement && reply.textContent !== null && reply.textContent.includes('Ответ');
        }, 'reply bar', { timeout: 3000 });
        const replyCancel = cancelButton(composerEl);
        expect(replyCancel.disabled).to.equal(false);
        expect(getComputedStyle(replyCancel).opacity).to.equal('1');
        replyCancel.click();
        await elementUpdated(composerEl);
        expect(shadow(composerEl).querySelector('.mode-bar')).to.equal(null);
    });
});
