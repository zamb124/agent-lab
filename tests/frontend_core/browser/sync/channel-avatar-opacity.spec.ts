import { mockApiFetch } from '../helpers/fake-fetch.js';
/**
 * Настройки канала: кнопки на аватаре в загрузке на общей непрозрачности,
 * удаление своего аватара, смена заглушки и личный чат.
 */

import { fixture, fixtureCleanup, html, expect, elementUpdated, waitUntil } from '../helpers/render.js';
import { resetPlatformState, bootstrapTestBus } from '../helpers/reset.js';
import { CoreEvents, getPlatformBus } from '@platform/lib/events/index.js';
import { setDefaultI18nNamespace } from '@platform/lib/utils/i18n-namespace.js';
import { platformWs, WsTransportError } from '@platform/lib/events/effects/ws.effect.js';
import { executeServerCommand, setViewport } from '@web/test-runner-commands';
import { ensureTokensLoaded, shadow, type TestEl } from '../helpers/dom.js';
import syncRu from '../../../../core/i18n/translations/ru/sync.json' with { type: 'json' };
import { channelsResource, channelUpdateOp, channelMembersListOp, channelNotificationsUpdateOp, channelInvitesGetOp, channelInvitesUpdateOp } from '../../../../apps/sync/ui/events/resources/channels.resource.js';
import { platformFileCreateOp } from '@platform/lib/events/factories/platform-file-create.js';
import '@platform/lib/components/platform-modal-stack.js';
import '../../../../apps/sync/ui/modals/sync-channel-edit-modal.js';

const READY_SHOT = '/tmp/channel-avatar-ready.png';
const BUSY_SHOT = '/tmp/channel-avatar-busy.png';
const realRequest = platformWs.request;

const AVATAR = `data:image/svg+xml,${encodeURIComponent(
    '<svg xmlns="http://www.w3.org/2000/svg" width="96" height="96"><rect width="96" height="96" fill="#99A6F9"/><circle cx="48" cy="38" r="16" fill="#ffffff"/><rect x="22" y="60" width="52" height="24" rx="12" fill="#ffffff"/></svg>',
)}`;

const GROUP = {
    channel_id: 'ch-yard',
    namespace: 'main',
    type: 'group',
    is_private: false,
    created_at: '2026-11-28T10:00:00.000Z',
    created_by_user_id: 'user-1',
    name: 'Верфь',
    avatar_url: AVATAR,
};

const DIRECT = {
    channel_id: 'ch-dm',
    namespace: 'main',
    type: 'direct',
    is_private: true,
    created_at: '2026-11-28T10:00:00.000Z',
    created_by_user_id: 'user-1',
    name: '',
    peer: { display_name: 'Мария Соколова', user_id: 'user-2' },
};

type ChannelModal = HTMLElement & {
    channelId: string;
    updateComplete: Promise<boolean>;
};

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

function isChannelModal(el: Element): el is ChannelModal {
    return el instanceof HTMLElement
        && el.shadowRoot !== null
        && 'channelId' in el
        && typeof el.channelId === 'string'
        && 'updateComplete' in el
        && el.updateComplete instanceof Promise;
}

function channelModal(): ChannelModal {
    const el = document.querySelector('sync-channel-edit-modal');
    if (el === null || !isChannelModal(el)) throw new Error('channel modal required');
    return el;
}

function overlayButtons(root: ChannelModal): HTMLButtonElement[] {
    return [...shadow(root).querySelectorAll('button.avatar-overlay-btn')].filter(
        (node): node is HTMLButtonElement => node instanceof HTMLButtonElement,
    );
}

function byLabel(root: ChannelModal, label: string): HTMLButtonElement {
    const found = overlayButtons(root).find((button) => button.getAttribute('aria-label') === label);
    if (found === undefined) throw new Error(`avatar button ${label} required`);
    return found;
}

async function shoot(root: ChannelModal, path: string): Promise<void> {
    const row = shadow(root).querySelector('.avatar-name-row');
    if (!(row instanceof HTMLElement)) throw new Error('avatar row required');
    const box = row.getBoundingClientRect();
    if (box.width < 200 || box.height < 80 || box.top < 0 || box.bottom > window.innerHeight) {
        throw new Error(`avatar clip ${path} ${box.x},${box.y} ${box.width}x${box.height}`);
    }
    await executeServerCommand('review-screenshot', {
        path,
        x: box.x,
        y: box.y,
        width: box.width,
        height: box.height,
    });
}

describe('channel avatar overlay opacity', function () {
    this.timeout(20_000);
    let restoreFetch = (): void => {};

    beforeEach(async () => {
        resetPlatformState();
        setDefaultI18nNamespace('sync');
        platformWs.request = (opts) => {
            if (opts.type === 'sync/channels/list_members_requested') {
                return Promise.resolve({ items: [] });
            }
            return Promise.resolve({});
        };
        restoreFetch = mockApiFetch(() => new Promise(() => {}));
        bootstrapTestBus({
            factories: [
                channelsResource,
                channelUpdateOp,
                channelMembersListOp,
                channelNotificationsUpdateOp,
                channelInvitesGetOp,
                channelInvitesUpdateOp,
                platformFileCreateOp,
            ],
        });
        seedSync();
        await ensureTokensLoaded();
        await setViewport({ width: 1100, height: 980 });
        document.body.style.margin = '0';
        document.body.style.background = 'var(--bg-primary)';
    });

    afterEach(() => {
        restoreFetch();
        platformWs.request = realRequest;
        document.querySelectorAll('sync-channel-edit-modal, platform-modal-stack').forEach((node) => node.remove());
        fixtureCleanup();
    });

    it('показывает ошибку и возвращает состояние переключателя при отказе сохранения', async () => {
        platformWs.request = (opts) => {
            if (opts.type === 'sync/channel_invites/update_requested') return Promise.reject(new WsTransportError('invite update failed', 'unavailable'));
            if (opts.type === 'sync/channels/list_members_requested') return Promise.resolve({ items: [] });
            return Promise.resolve({ invite_enabled: false });
        };
        getPlatformBus().dispatch(channelsResource.events.LIST_LOADED, { items: [GROUP] }, { source: 'local' });
        const stack = await fixture<TestEl>(html`<platform-modal-stack></platform-modal-stack>`);
        getPlatformBus().dispatch(CoreEvents.UI_MODAL_OPEN, {
            kind: 'sync.channel_edit',
            props: { channelId: GROUP.channel_id, skipEnterMotion: true },
        });
        await elementUpdated(stack);
        const root = shadow(channelModal());
        seedSync();
        const toggle = () => root.querySelector('platform-switch[aria-label="Ссылка-приглашение активна"]')
            ?.shadowRoot?.querySelector<HTMLButtonElement>('button');
        await waitUntil(() => toggle()?.disabled === false, 'переключатель приглашений');
        toggle()?.click();
        await waitUntil(() => root.querySelector('.form-error[role=alert]') !== null, 'ошибка приглашения');
        expect(toggle()?.getAttribute('aria-checked')).to.equal('false');
        expect(root.querySelector('.invite-url-text')).to.equal(null);
    });

    it('кнопки аватара в загрузке берут общую непрозрачность', async () => {
        getPlatformBus().dispatch(channelsResource.events.LIST_LOADED, { items: [GROUP, DIRECT] }, { source: 'local' });
        const stack = await fixture<TestEl>(html`<platform-modal-stack></platform-modal-stack>`);
        getPlatformBus().dispatch(CoreEvents.UI_MODAL_OPEN, {
            kind: 'sync.channel_edit',
            props: { channelId: 'ch-yard', skipEnterMotion: true },
        });
        await elementUpdated(stack);
        const modal = channelModal();
        await waitUntil(() => {
            const button = shadow(modal).querySelector('button.avatar-overlay-btn');
            if (!(button instanceof HTMLButtonElement)) return false;
            const label = button.getAttribute('aria-label');
            return label === 'Изменить' || label === 'Change' || label === 'channel_settings.avatar_change';
        }, 'avatar buttons', { timeout: 5000 });
        seedSync();
        await waitUntil(() => {
            const button = shadow(modal).querySelector('button.avatar-overlay-btn');
            return button instanceof HTMLButtonElement && button.getAttribute('aria-label') === 'Изменить';
        }, 'avatar ru', { timeout: 3000 });

        const muted = document.createElement('span');
        muted.style.display = 'none';
        muted.style.opacity = 'var(--opacity-disabled)';
        document.body.appendChild(muted);
        const mutedOpacity = getComputedStyle(muted).opacity;

        const content = shadow(modal).querySelector('.modal-content');
        if (!(content instanceof HTMLElement)) throw new Error('channel modal content required');
        expect(getComputedStyle(content).paddingTop).to.equal('16px');
        expect(getComputedStyle(content).paddingLeft).to.equal('16px');

        const change = byLabel(modal, 'Изменить');
        const remove = byLabel(modal, 'Убрать');
        expect(change.disabled).to.equal(false);
        expect(remove.disabled).to.equal(false);
        expect(getComputedStyle(change).opacity).to.equal('1');
        expect(getComputedStyle(remove).opacity).to.equal('1');
        expect(getComputedStyle(change).width).to.equal('20px');
        expect(getComputedStyle(change).height).to.equal('20px');
        const image = shadow(modal).querySelector('img.avatar-preview-img');
        if (!(image instanceof HTMLImageElement)) throw new Error('avatar image required');
        expect(image.getAttribute('src')).to.equal(AVATAR);
        const name = shadow(modal).querySelector('platform-field');
        if (!(name instanceof HTMLElement) || !('value' in name)) throw new Error('channel name required');
        expect(name.value).to.equal('Верфь');
        await shoot(modal, READY_SHOT);

        const avatarFile = new File([new Uint8Array([137, 80, 78, 71])], 'avatar.png', { type: 'image/png' });
        getPlatformBus().dispatch('platform/file_create/requested', { file: avatarFile, spec: '{}' }, { source: 'local' });
        await waitUntil(() => byLabel(modal, 'Изменить').disabled === true, 'avatar busy', { timeout: 3000 });
        expect(getComputedStyle(byLabel(modal, 'Изменить')).opacity).to.equal(mutedOpacity);
        expect(getComputedStyle(byLabel(modal, 'Убрать')).opacity).to.equal(mutedOpacity);
        expect(getComputedStyle(byLabel(modal, 'Изменить')).cursor).to.equal('not-allowed');
        byLabel(modal, 'Убрать').click();
        expect(image.getAttribute('src')).to.equal(AVATAR);
        await shoot(modal, BUSY_SHOT);

        getPlatformBus().dispatch('platform/file_create/succeeded', { result: { file_id: 'file-1' } }, { source: 'local' });
        await waitUntil(() => byLabel(modal, 'Изменить').disabled === false, 'avatar idle', { timeout: 3000 });
        byLabel(modal, 'Убрать').click();
        await elementUpdated(modal);
        const refresh = byLabel(modal, 'Другой вариант иконки');
        expect(refresh.disabled).to.equal(false);
        const placeholderSrc = shadow(modal).querySelector('img.avatar-preview-img');
        if (!(placeholderSrc instanceof HTMLImageElement)) throw new Error('placeholder avatar required');
        const beforeRefresh = placeholderSrc.getAttribute('src');
        if (beforeRefresh === null || beforeRefresh.length === 0) throw new Error('placeholder src required');
        expect(beforeRefresh).to.not.equal(AVATAR);
        refresh.click();
        await elementUpdated(modal);
        const afterRefresh = shadow(modal).querySelector('img.avatar-preview-img');
        if (!(afterRefresh instanceof HTMLImageElement)) throw new Error('refreshed avatar required');
        expect(afterRefresh.getAttribute('src')).to.not.equal(beforeRefresh);

        modal.channelId = 'ch-dm';
        await elementUpdated(modal);
        await waitUntil(() => shadow(modal).querySelector('button.avatar-overlay-btn') === null, 'direct chat', { timeout: 3000 });
        const hint = shadow(modal).querySelector('.form-hint');
        if (!(hint instanceof HTMLElement) || hint.textContent === null) throw new Error('direct hint required');
        expect(hint.textContent.trim()).to.equal('Мария Соколова');
        const directLabel = shadow(modal).querySelector('.form-label');
        if (!(directLabel instanceof HTMLElement) || directLabel.textContent === null) throw new Error('direct label required');
        expect(directLabel.textContent.trim()).to.equal('Личные сообщения');
    });
});
