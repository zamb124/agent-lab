/**
 * sync-channel-picker — главный экран Sync (когда канал не выбран): сетка
 * крупных карточек каналов и горизонтальная панель действий.
 *
 * Источники:
 *   useResource('sync/channels') as ControllerFor<'sync/channels'> — все каналы компании (membership).
 *
 * Действия:
 *   - клик по карточке канала → navigate('channel', { channelId })
 * Создание канала / встречи — в сайдбаре (`sync-sidebar`).
 *
 * Namespace switcher отсутствует: показываются все non-direct каналы
 * без фильтра по `state.ui.namespace`.
 *
 * Стили: только токены платформы (--accent-gradient, --glass-tint-*,
 * --border-*, --text-*, --radius-*); никаких хардкод-цветов.
 */

import type { ControllerFor } from '@platform/lib/base/use-resource.js';
import { html, css } from 'lit';
import type {CSSResultGroup, PropertyDeclarations, TemplateResult} from 'lit';
import { PlatformElement } from '@platform/lib/platform-element/index.js';
import '@platform/lib/components/glass-card.js';
import { renderChannelListState } from './_helpers/sync-channel-display.js';
import '@platform/lib/components/layout/page-header.js';
import { resolveAvatarImageSrc } from '@platform/lib/utils/placeholder-avatar.js';
import { resolveChannelTitle } from '../_helpers/sync-id-resolvers.js';
import { syncChannelPlaceholderCollection } from '../_helpers/sync-channel-placeholder-collection.js';
import { initialsFromName, syncAvatarHueVar } from '../_helpers/sync-hue.js';

export class SyncChannelPicker extends PlatformElement {
    static i18nNamespace = 'sync';

    static override properties: PropertyDeclarations = {
        _tileAvatarFailed: { state: true },
    };
    declare _tileAvatarFailed: Readonly<Record<string, boolean>>;

    static override styles: CSSResultGroup = css`
        :host {
            display: flex;
            flex-direction: column;
            min-width: 0;
        }
        .grid {
            display: grid;
            grid-template-columns: repeat(auto-fill, minmax(min(240px, 100%), 1fr));
            gap: var(--page-card-gap);
        }
        .tile {
            cursor: pointer;
            min-width: 0;
            display: flex;
            flex-direction: column;
            gap: var(--space-2);
            position: relative;
        }
        .tile-action {
            position: absolute;
            inset: 0;
            border: none;
            border-radius: inherit;
            background: transparent;
            cursor: pointer;
        }
        .tile-action:focus-visible {
            outline: 2px solid var(--accent);
            outline-offset: 2px;
        }
        .tile-head {
            display: flex;
            align-items: center;
            gap: var(--space-3);
        }
        .tile-avatar {
            width: 40px;
            height: 40px;
            border-radius: var(--radius-md);
            display: inline-flex;
            align-items: center;
            justify-content: center;
            font-weight: var(--font-semibold);
            font-size: var(--text-sm);
            flex-shrink: 0;
            overflow: hidden;
            background: var(--accent-subtle);
        }
        .tile-avatar.pastel-initials {
            --sync-avatar-h: 0;
            background: hsl(var(--sync-avatar-h), var(--sync-pastel-avatar-s-bg), var(--sync-pastel-avatar-l-bg));
            color: hsl(var(--sync-avatar-h), var(--sync-pastel-avatar-s-fg), var(--sync-pastel-avatar-l-fg));
        }
        .tile-title {
            margin: 0;
            font-size: var(--text-base);
            font-weight: var(--font-semibold);
            color: var(--text-primary);
            white-space: nowrap;
            overflow: hidden;
            text-overflow: ellipsis;
            flex: 1;
            min-width: 0;
        }
        .tile-preview {
            margin: 0;
            color: var(--text-secondary);
            font-size: var(--text-sm);
            display: -webkit-box;
            -webkit-line-clamp: 2;
            -webkit-box-orient: vertical;
            overflow: hidden;
            overflow-wrap: anywhere;
        }
    `;
    private readonly _connecting = this.select(s => s.network.ws.status === 'connecting');
    private _channels: ControllerFor<'sync/channels'>;

    constructor() {
        super();
        const failed: Record<string, boolean> = {};
        this._tileAvatarFailed = Object.freeze(failed);
        this._channels = this.useResource('sync/channels', { autoload: true });
    }

    _groupChannels() {
        return this._channels.items.filter((c: Record<string, unknown>) => c.type !== 'direct');
    }

    _onTileAvatarError(channelId: unknown) {
        if (typeof channelId !== 'string' || channelId === '') return;
        const failed: Record<string, boolean> = { ...this._tileAvatarFailed, [channelId]: true };
        this._tileAvatarFailed = Object.freeze(failed);
    }

    _renderTileAvatar(channel: Record<string, unknown>) {
        const seed = typeof channel.channel_id === 'string' && channel.channel_id !== '' ? channel.channel_id : 'sync';
        const hueVar = syncAvatarHueVar(seed);
        const name = typeof channel.name === 'string' && channel.name !== '' ? channel.name : '#';
        const cid = typeof channel.channel_id === 'string' ? channel.channel_id : '';
        if (cid !== '' && this._tileAvatarFailed[cid] === true) {
            return html`<span class="tile-avatar pastel-initials" style=${hueVar}>${initialsFromName(name)}</span>`;
        }
        const chUrl = typeof channel.avatar_url === 'string' && channel.avatar_url !== ''
            ? channel.avatar_url
            : null;
        const resolved = resolveAvatarImageSrc({
            avatarUrl: chUrl,
            seed,
            collection: syncChannelPlaceholderCollection(channel),
        });
        return html`<span class="tile-avatar">
            <img
                src=${resolved.src}
                alt=""
                style="width:100%;height:100%;border-radius:inherit;object-fit:cover;"
                @error=${() => this._onTileAvatarError(cid)}
            />
        </span>`;
    }

    override render(): TemplateResult {
        const channels = this._groupChannels();
        return html`
            <page-header
                title=${this.t('channel_picker.title')}
                subtitle=${this.t('channel_picker.subtitle_all_chats')}
            ></page-header>
            ${channels.length === 0 ? renderChannelListState(
                this._channels, null, this._connecting.value, this.t('channel_picker.empty'), key => this.t(key),
            ) : html`
                <div class="grid">
                    ${channels.map((c) => html`
                        <glass-card class="tile" interactive compact>
                            <div class="tile-head">
                                ${this._renderTileAvatar(c)}
                                <h3 class="tile-title">${resolveChannelTitle(c)}</h3>
                            </div>
                            ${c.last_message_preview ? html`<p class="tile-preview">${c.last_message_preview}</p>` : null}
                            <button class="tile-action" type="button" aria-label=${resolveChannelTitle(c)}
                                @click=${() => this.navigate('channel', { channelId: c.channel_id })}></button>
                        </glass-card>
                    `)}
                </div>
            `}
        `;
    }
}

customElements.define('sync-channel-picker', SyncChannelPicker);
