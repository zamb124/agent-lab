/**
 * sync-channel-edit-modal — настройки канала: имя, аватар, флаги
 * (notifications mute, transcribe voice, speech-to-chat), список участников
 * + кнопка добавления.
 * Второе действие на превью: удалить загруженный аватар или сменить вариант
 * сгенерированного плейсхолдера (alohe).
 */

import { renderFileInput } from '@platform/lib/components/file-input.js';
import type { OpController, ResourceController, ControllerFor } from '@platform/lib/base/use-resource.js';
import { html, css } from 'lit';
import { live } from 'lit/directives/live.js';
import type {CSSResultGroup, PropertyDeclarations, PropertyValues} from 'lit';
import { PlatformFormModal } from '@platform/lib/components/glass-form-modal.js';
import { registerModalKind } from '@platform/lib/utils/modal-registry.js';
import { resolveAvatarImageSrc } from '@platform/lib/utils/placeholder-avatar.js';
import '@platform/lib/components/platform-button.js';
import '@platform/lib/components/platform-icon.js';
import '@platform/lib/components/platform-switch.js';
import '@platform/lib/components/platform-user-chip.js';
import '@platform/lib/components/fields/platform-field.js';
import '@platform/lib/components/platform-spinner.js';
import { buildSyncChannelAssetFileCreateSpecJson } from '@platform/lib/utils/file-create-spec.js';
import { isPlainRecord } from '@platform/lib/events/payload.js';
import { buildPlatformFileDownloadUrl } from '@platform/lib/utils/platform-files-url.js';

function memberRows(result: unknown): Record<string, unknown>[] {
    let list: unknown = result;
    if (isPlainRecord(result)) {
        list = result.items;
        if (list === undefined) return [];
    }
    if (!Array.isArray(list)) {
        throw new Error('sync-channel-edit-modal: members must be an array');
    }
    const rows: Record<string, unknown>[] = [];
    for (const row of list) {
        if (!isPlainRecord(row)) {
            throw new Error('sync-channel-edit-modal: member must be an object');
        }
        rows.push(row);
    }
    return rows;
}

function memberUserId(member: Record<string, unknown>): string {
    const userId = member.user_id;
    if (typeof userId !== 'string' || userId === '') {
        throw new Error('sync-channel-edit-modal: member user_id required');
    }
    return userId;
}

function uploadedFileId(result: unknown): string {
    if (!isPlainRecord(result)) {
        throw new Error('sync channel avatar: platform/file_create must return result.file_id');
    }
    const fileId = result.file_id;
    if (typeof fileId !== 'string' || fileId === '') {
        throw new Error('sync channel avatar: platform/file_create must return result.file_id');
    }
    return fileId;
}
import { syncChannelPlaceholderCollection } from '../_helpers/sync-channel-placeholder-collection.js';
import { resolveChannelTitle } from '../_helpers/sync-id-resolvers.js';

export class SyncChannelEditModal extends PlatformFormModal {
    static modalKind = 'sync.channel_edit';
    static i18nNamespace = 'sync';

    static override properties: PropertyDeclarations = {
        ...PlatformFormModal.properties,
        channelId: { type: String },
        _name: { state: true },
        _avatarDraftUrl: { state: true },
        /** @type {'unchanged' | 'removed' | 'replaced'} */
        _avatarIntent: { state: true },
        _muted: { state: true },
        _transcribe: { state: true },
        _speechToChat: { state: true },
        _hydrated: { state: true },
        _inviteEnabled: { state: true },
        _inviteUrl: { state: true },
        _inviteSubdomains: { state: true },
        _members: { state: true },
        /** Смена PNG из коллекции alohe при «обновить» для сгенерированного аватара. */
        _placeholderVariantNonce: { state: true },
    };
    declare channelId: string;
    declare _name: string;
    declare _avatarDraftUrl: string;
    declare _avatarIntent: string;
    declare _muted: boolean;
    declare _transcribe: boolean;
    declare _speechToChat: boolean;
    declare _hydrated: boolean;
    declare _inviteEnabled: boolean | null;
    declare _inviteUrl: string;
    declare _inviteSubdomains: string;
    declare _members: Record<string, unknown>[];
    declare _placeholderVariantNonce: number;

    static override styles: CSSResultGroup = [
        ...(PlatformFormModal.styles ? [PlatformFormModal.styles] : []),
        css`
            .members-list {
                max-height: 200px;
                overflow-y: auto;
                border: 1px solid var(--border-subtle);
                border-radius: var(--radius-md);
                padding: var(--space-2);
                background: var(--glass-tint-subtle);
            }
            .member-row {
                display: flex;
                align-items: center;
                gap: var(--space-2);
                padding: var(--space-1) 0;
            }
            .add-members-icon-btn {
                margin-top: var(--space-2);
                display: inline-flex;
                align-items: center;
                justify-content: center;
                width: 40px;
                height: 40px;
                padding: 0;
                border-radius: var(--radius-full);
                border: 1px solid var(--border-subtle);
                background: var(--glass-tint-subtle);
                color: var(--text-secondary);
                cursor: pointer;
                transition: background var(--motion-duration-micro), color var(--motion-duration-micro), border-color var(--motion-duration-micro);
            }
            .add-members-icon-btn:hover {
                background: var(--glass-tint-medium);
                color: var(--accent);
                border-color: color-mix(in srgb, var(--accent) 35%, transparent);
            }
            .add-members-icon-btn:focus-visible {
                outline: 2px solid var(--accent);
                outline-offset: 2px;
            }
            .toggle-row {
                display: flex;
                align-items: flex-start;
                justify-content: space-between;
                gap: var(--space-3);
                padding: var(--space-3) 0;
                border-bottom: 1px solid var(--glass-border-medium);
            }
            .toggle-row:last-of-type {
                border-bottom: none;
                padding-bottom: 0;
            }
            .toggle-label {
                display: flex;
                flex-direction: column;
                gap: var(--space-1);
                flex: 1;
                min-width: 0;
            }
            .toggle-title {
                font-size: var(--text-sm);
                font-weight: var(--font-medium);
                color: var(--text-primary);
                line-height: 1.35;
            }
            .notifications-toggles {
                display: flex;
                flex-direction: column;
                margin-top: var(--space-1);
            }
            .notifications-toggles platform-switch {
                flex-shrink: 0;
                margin-top: 2px;
            }
            .avatar-name-row {
                display: flex;
                flex-direction: row;
                align-items: flex-start;
                gap: var(--space-4);
                flex-wrap: wrap;
            }
            .avatar-name-row__avatar {
                flex-shrink: 0;
                display: flex;
                flex-direction: column;
                gap: var(--space-2);
                min-width: 0;
            }
            .avatar-name-row__name {
                flex: 1;
                min-width: 180px;
                display: flex;
                flex-direction: column;
                gap: var(--space-2);
            }
            .avatar-editor {
                margin-top: 0;
            }
            .avatar-preview-wrap {
                position: relative;
                width: 96px;
                height: 96px;
                border-radius: var(--radius-md);
                overflow: hidden;
                flex-shrink: 0;
                background: var(--glass-tint-subtle);
                border: 1px solid var(--glass-border-medium);
            }
            .avatar-preview-img {
                width: 100%;
                height: 100%;
                object-fit: cover;
                display: block;
            }
            .avatar-overlay-actions {
                position: absolute;
                right: 2px;
                bottom: 2px;
                display: flex;
                flex-direction: row;
                gap: 2px;
                z-index: 1;
            }
            .avatar-overlay-btn {
                display: inline-flex;
                align-items: center;
                justify-content: center;
                width: 20px;
                height: 20px;
                padding: 0;
                border: none;
                border-radius: 4px;
                background: color-mix(in srgb, var(--text-primary) 55%, transparent);
                color: var(--text-primary);
                cursor: pointer;
                box-shadow: 0 1px 2px var(--glass-shadow-medium);
                transition: background var(--motion-duration-micro), transform var(--motion-duration-micro);
            }
            .avatar-overlay-btn:hover:not(:disabled) {
                background: color-mix(in srgb, var(--text-primary) 78%, transparent);
            }
            .avatar-overlay-btn:focus-visible {
                outline: 2px solid var(--accent);
                outline-offset: 1px;
            }
            .avatar-overlay-btn:disabled {
                opacity: var(--opacity-disabled);
                cursor: not-allowed;
            }
        `,
    ];
    private _channels: ControllerFor<'sync/channels'>;
    private _channelUpdate: OpController;
    private _membersOp: OpController;
    private _notificationsOp: OpController;
    private _fileUpload: OpController;
    private _initialAvatarUrl: string;

    constructor() {
        super();
        this.channelId = '';
        this._name = '';
        this._avatarDraftUrl = '';
        this._avatarIntent = 'unchanged';
        /** @type {string} */
        this._initialAvatarUrl = '';
        this._muted = false;
        this._transcribe = false;
        this._speechToChat = false;
        this._hydrated = false;
        this._inviteEnabled = null;
        this._inviteUrl = '';
        this._inviteSubdomains = '';
        this._members = [];
        this._placeholderVariantNonce = 0;
        this._channels = this.useResource('sync/channels');
        this._channelUpdate = this.useOp('sync/channel_update');
        this._membersOp = this.useOp('sync/channel_members_list');
        this._notificationsOp = this.useOp('sync/channel_notifications_update');
        this._fileUpload = this.useOp('platform/file_create');
        this._inviteGetOp = this.useOp('sync/channel_invites_get');
        this._inviteUpdateOp = this.useOp('sync/channel_invites_update');
    }

    private _savedInviteSubdomains = '';
    private get _inviteDomainsDirty(): boolean {
        return this._inviteEnabled === true && this._inviteSubdomains !== this._savedInviteSubdomains;
    }

    private _inviteGetOp: OpController;
    private _inviteUpdateOp: OpController;

    async _loadInviteSettings() {
        if (!this.channelId) return;
        const channelId = this.channelId;
        const data = await this._inviteGetOp.run({ channel_id: channelId });
        if (this.channelId === channelId) this._applyInviteSettings(data);
    }

    async _saveInviteSettings(rotate: boolean, enabled = this._inviteEnabled === true) {
        if (!this.channelId) return;
        const subdomains = this._inviteSubdomains
            .split(',')
            .map((s) => s.trim().toLowerCase())
            .filter((s) => s !== '');
        const channelId = this.channelId;
        const data = await this._inviteUpdateOp.run({
            channel_id: channelId,
            body: {
                invite_enabled: enabled,
                allowed_subdomains: subdomains,
                rotate,
            },
        });
        if (this.channelId === channelId) this._applyInviteSettings(data);
        return isPlainRecord(data);
    }

    private _applyInviteSettings(data: unknown) {
        if (!isPlainRecord(data)) return;
        this._inviteEnabled = data.invite_enabled === true;
        this._inviteUrl = typeof data.join_url === 'string' ? data.join_url : '';
        const subs = data.allowed_company_subdomains;
        this._savedInviteSubdomains = Array.isArray(subs) ? subs.filter((s) => typeof s === 'string').join(', ') : '';
        this._inviteSubdomains = this._savedInviteSubdomains;
    }

    _copyInviteUrl() {
        if (this._inviteUrl === '') return;
        this.copyToClipboard(this._inviteUrl, {
            success_i18n_key: 'sync:channel_settings.invite_copy_success',
            error_i18n_key: 'sync:channel_settings.invite_copy_failed',
        });
    }

    _currentChannel() {
        for (const item of this._channels.items) {
            if (item.channel_id === this.channelId) return item;
        }
        return undefined;
    }

    override async updated(changed: PropertyValues<this>) {
        super.updated?.(changed);
        if (changed.has('channelId')) {
            this._hydrated = false;
            this._inviteEnabled = null;
            this._inviteUrl = '';
            this._inviteSubdomains = '';
            this._savedInviteSubdomains = '';
            this._initialAvatarUrl = '';
            this._avatarDraftUrl = '';
            this._avatarIntent = 'unchanged';
            this._members = [];
            this._placeholderVariantNonce = 0;
        }
        if (!this._hydrated && this.channelId) {
            const item = this._currentChannel();
            if (item) {
                this._name = typeof item.name === 'string' ? item.name : '';
                if (typeof item.avatar_url === 'string' && item.avatar_url !== '') {
                    this._initialAvatarUrl = item.avatar_url;
                    this._avatarDraftUrl = item.avatar_url;
                } else {
                    this._initialAvatarUrl = '';
                    this._avatarDraftUrl = '';
                }
                this._avatarIntent = 'unchanged';
                this._muted = item.notifications_muted === true;
                this._transcribe = item.transcribe_voice_messages === true;
                this._speechToChat = item.speech_to_chat_enabled === true;
                this._hydrated = true;
                const channelId = this.channelId;
                if (item.type !== 'direct' && item.type !== 'support') {
                    void this._loadInviteSettings();
                }
                const members = await this._membersOp.run({ channel_id: channelId });
                if (this.channelId === channelId && members !== null) this._members = memberRows(members);
            }
        }
    }

    /**
     * @param {{ channel_id: string, type: string }} item
     * @returns {{ kind: 'remote' | 'placeholder', src: string }}
     */
    _avatarPreviewResolve(item: { channel_id?: unknown; type?: unknown }) {
        const coll = syncChannelPlaceholderCollection(item);
        const hasDraft =
            this._avatarIntent !== 'removed'
            && typeof this._avatarDraftUrl === 'string'
            && this._avatarDraftUrl !== '';
        const avatarUrl = hasDraft ? this._avatarDraftUrl : null;
        const seed = `${item.channel_id}:${this._placeholderVariantNonce}`;
        return resolveAvatarImageSrc({ avatarUrl, seed, collection: coll });
    }

    /**
     * @param {{ channel_id: string, type: string }} item
     * @returns {string}
     */
    _avatarPreviewSrc(item: { channel_id?: unknown; type?: unknown }) {
        return this._avatarPreviewResolve(item).src;
    }

    _pickAvatarFile() {
        const input = this.renderRoot.querySelector('#sync-channel-avatar-file');
        if (input instanceof HTMLInputElement) input.click();
    }

    /**
     * @param {Event} e
     */
    async _onAvatarFileChange(e: Event) {
        const target = e.target;
        if (!(target instanceof HTMLInputElement)) return;
        const files = target.files;
        target.value = '';
        if (!files || files.length === 0) return;
        const file = files[0];
        const item = this._currentChannel();
        if (!item || item.type === 'direct') return;
        // Оригинал загружаем как есть: аватарные размеры даёт платформенный
        // вариант ?v=sm!sq на стороне Files API (ленивая материализация).
        const spec = buildSyncChannelAssetFileCreateSpecJson({
            channelId: this.channelId,
            purpose: 'channel_avatar',
        });
        const result = await this._fileUpload.run({
            file,
            spec,
        });
        if (this._fileUpload.error !== null) {
            throw new Error(`sync channel avatar upload failed: ${this._fileUpload.error}`);
        }
        const url = buildPlatformFileDownloadUrl(uploadedFileId(result));
        this._avatarDraftUrl = url;
        this._avatarIntent = 'replaced';
        this.isDirty = true;
    }

    _clearAvatar() {
        const item = this._currentChannel();
        if (!item || item.type === 'direct') return;
        this._avatarDraftUrl = '';
        this._avatarIntent = 'removed';
        this._placeholderVariantNonce = 0;
        this.isDirty = true;
    }

    /**
     * Другой PNG из той же коллекции (только превью; на сервере по-прежнему нет своего файла).
     */
    _refreshPlaceholderAvatar(e: Event) {
        e.stopPropagation();
        const item = this._currentChannel();
        if (!item || item.type === 'direct') return;
        if (this._avatarPreviewResolve(item).kind !== 'placeholder') return;
        this._placeholderVariantNonce += 1;
    }

    override renderHeader() {
        return this.t('channel_settings.header_edit');
    }

    override renderBody() {
        const item = this._currentChannel();
        const showAvatar = item !== undefined && item.type !== 'direct';
        const inviteBusy = this.loading || this._inviteGetOp.busy || this._inviteUpdateOp.busy;
        const inviteError = this._inviteGetOp.error ?? this._inviteUpdateOp.error;
        const busyAvatar = this._fileUpload.busy;
        const showRemoveAvatar = item !== undefined && this._avatarPreviewResolve(item).kind === 'remote';
        return html`
            ${showAvatar
                ? html`
                      <div class="form-group avatar-name-row">
                          <div class="avatar-name-row__avatar">
                              <label class="form-label">${this.t('channel_settings.field_avatar')}</label>
                              <div class="avatar-editor">
                                  <div class="avatar-preview-wrap">
                                      <img
                                          class="avatar-preview-img"
                                          src=${this._avatarPreviewSrc(item)}
                                          alt=""
                                      />
                                      ${renderFileInput({
                                          id: 'sync-channel-avatar-file',
                                          accept: 'image/*',
                                          onChange: this._onAvatarFileChange,
                                      })}
                                      <div class="avatar-overlay-actions">
                                          <button
                                              type="button"
                                              class="avatar-overlay-btn"
                                              ?disabled=${busyAvatar}
                                              title=${this.t('channel_settings.avatar_change')}
                                              aria-label=${this.t('channel_settings.avatar_change')}
                                              @click=${(e: Event) => {
                                                  e.stopPropagation();
                                                  this._pickAvatarFile();
                                              }}
                                          >
                                              <platform-icon name="edit" size="10"></platform-icon>
                                          </button>
                                          ${showRemoveAvatar
                                              ? html`
                                          <button
                                              type="button"
                                              class="avatar-overlay-btn"
                                              ?disabled=${busyAvatar}
                                              title=${this.t('channel_settings.avatar_remove')}
                                              aria-label=${this.t('channel_settings.avatar_remove')}
                                              @click=${(e: Event) => {
                                                  e.stopPropagation();
                                                  this._clearAvatar();
                                              }}
                                          >
                                              <platform-icon name="trash" size="10"></platform-icon>
                                          </button>
                                              `
                                              : html`
                                          <button
                                              type="button"
                                              class="avatar-overlay-btn"
                                              ?disabled=${busyAvatar}
                                              title=${this.t('channel_settings.avatar_refresh_placeholder')}
                                              aria-label=${this.t('channel_settings.avatar_refresh_placeholder')}
                                              @click=${(e: Event) => this._refreshPlaceholderAvatar(e)}
                                          >
                                              <platform-icon name="refresh" size="10"></platform-icon>
                                          </button>
                                              `}
                                      </div>
                                  </div>
                              </div>
                          </div>
                          <div class="avatar-name-row__name">
                              <platform-field
                                  type="string"
                                  mode="edit"
                                  pill-embed
                                  label=${this.t('channel_settings.field_name')}
                                  placeholder=${this.t('channel_settings.placeholder_name')}
                                  .value=${this._name}
                                  @change=${(e: CustomEvent<{ value?: unknown }>) => {
                                      if (!e.detail || typeof e.detail.value !== 'string') {
                                          throw new Error('sync channel edit: name expects detail.value string');
                                      }
                                      this._name = e.detail.value;
                                      this.isDirty = true;
                                  }}
                              ></platform-field>
                          </div>
                      </div>
                  `
                : html`
                      <div class="form-group">
                          <label class="form-label">${this.t('channel_settings.field_direct_chat')}</label>
                          <div class="form-hint">${resolveChannelTitle(item)}</div>
                      </div>
                  `}

            <div class="form-group">
                <label class="form-label">${this.t('channel_settings.notifications')}</label>
                <div class="notifications-toggles">
                    <div class="toggle-row">
                        <div class="toggle-label">
                            <span class="toggle-title">${this.t('channel_settings.mute_label')}</span>
                        </div>
                        <platform-switch aria-label=${this.t('channel_settings.mute_label')}
                            .checked=${this._muted}
                            @change=${(e: CustomEvent<{ value?: unknown }>) => {
                                this._muted = !!e.detail.value;
                                this.isDirty = true;
                            }}
                        ></platform-switch>
                    </div>
                    <div class="toggle-row">
                        <div class="toggle-label">
                            <span class="toggle-title">${this.t('channel_settings.transcribe_voice_label')}</span>
                        </div>
                        <platform-switch aria-label=${this.t('channel_settings.transcribe_voice_label')}
                            .checked=${this._transcribe}
                            @change=${(e: CustomEvent<{ value?: unknown }>) => {
                                this._transcribe = !!e.detail.value;
                                this.isDirty = true;
                            }}
                        ></platform-switch>
                    </div>
                    <div class="toggle-row">
                        <div class="toggle-label">
                            <span class="toggle-title">${this.t('channel_settings.speech_to_chat_label')}</span>
                        </div>
                        <platform-switch aria-label=${this.t('channel_settings.speech_to_chat_label')}
                            .checked=${this._speechToChat}
                            @change=${(e: CustomEvent<{ value?: unknown }>) => {
                                this._speechToChat = !!e.detail.value;
                                this.isDirty = true;
                            }}
                        ></platform-switch>
                    </div>
                </div>
            </div>

            ${item !== undefined && item.type !== 'direct' && item.type !== 'support' ? html`
            <div class="form-group">
                <label class="form-label">${this.t('channel_settings.invite_section')}</label>
                <div class="toggle-row">
                    <div class="toggle-label">
                        <span class="toggle-title">${this.t('channel_settings.invite_enable_label')}</span>
                    </div>
                    <platform-switch aria-label=${this.t('channel_settings.invite_enable_label')}
                        .checked=${live(this._inviteEnabled === true)}
                        ?disabled=${inviteBusy || this._inviteEnabled === null}
                        @change=${(e: CustomEvent<{ value?: unknown }>) => {
                            void this._saveInviteSettings(false, !!e.detail.value);
                        }}
                    ></platform-switch>
                </div>
                ${inviteError && !inviteBusy ? html`
                    <div class="form-error" role="alert">${this.t('action_failed', { detail: inviteError }, 'common')}</div>
                ` : ''}
                ${this._inviteEnabled && this._inviteUrl !== '' ? html`
                    <div class="toggle-row">
                        <div class="toggle-label invite-url-row">
                            <span class="form-hint invite-url-text">${this._inviteUrl}</span>
                        </div>
                        <button
                            type="button"
                            class="add-members-icon-btn"
                            ?disabled=${inviteBusy || this._inviteDomainsDirty}
                            title=${this.t('channel_settings.invite_copy')}
                            aria-label=${this.t('channel_settings.invite_copy')}
                            @click=${() => this._copyInviteUrl()}
                        >
                            <platform-icon name="copy" size="16"></platform-icon>
                        </button>
                        <button
                            type="button"
                            class="add-members-icon-btn"
                            ?disabled=${inviteBusy}
                            title=${this.t('channel_settings.invite_rotate')}
                            aria-label=${this.t('channel_settings.invite_rotate')}
                            @click=${() => void this._saveInviteSettings(true)}
                        >
                            <platform-icon name="refresh" size="16"></platform-icon>
                        </button>
                    </div>
                ` : ''}
                ${this._inviteEnabled ? html`
                    <platform-field
                        type="string"
                        mode="edit"
                        pill-embed
                        label=${this.t('channel_settings.invite_whitelist_label')}
                        placeholder=${this.t('channel_settings.invite_whitelist_placeholder')}
                        ?disabled=${inviteBusy}
                        .value=${this._inviteSubdomains}
                        @change=${(e: CustomEvent<{ value?: unknown }>) => {
                            if (!e.detail || typeof e.detail.value !== 'string') return;
                            this._inviteSubdomains = e.detail.value;
                            this.isDirty = true;
                        }}
                    ></platform-field>
                    <div class="form-hint">${this.t('channel_settings.invite_whitelist_hint')}</div>
                ` : ''}
            </div>
            ` : ''}

            <div class="form-group">
                <label class="form-label">${this.t('channel_settings.section_members')}</label>
                ${this._membersOp.busy
                    ? html`<div class="form-hint"><platform-spinner></platform-spinner></div>`
                    : html`<div class="members-list">
                          ${this._members.map(
                              (member) => html`
                                  <div class="member-row">
                                      <platform-user-chip user-id=${memberUserId(member)} size="sm"></platform-user-chip>
                                  </div>
                              `,
                          )}
                      </div>`}
                <button
                    type="button"
                    class="add-members-icon-btn"
                    @click=${this._onAddMembers}
                    title=${this.t('channel_settings.toggle_add_members')}
                    aria-label=${this.t('channel_settings.toggle_add_members')}
                >
                    <platform-icon name="plus" size="20"></platform-icon>
                </button>
            </div>
        `;
    }

    override renderFooter() {
        const saveBusy =
            this.loading
            || this._inviteUpdateOp.busy
            || this._channelUpdate.busy
            || this._notificationsOp.busy
            || this._fileUpload.busy;
        return html`
            <div class="form-actions">
                <platform-button variant="secondary" ?disabled=${saveBusy} @click=${() => this.close()}>
                    ${this.t('channel_modal.action_cancel')}
                </platform-button>
                <platform-button variant="primary" ?disabled=${saveBusy} @click=${this._onSubmit}>
                    ${this.t('channel_settings.save')}
                </platform-button>
            </div>
        `;
    }

    _onAddMembers() {
        if (!this.channelId) return;
        this.openModal('sync.channel_members_add', { channelId: this.channelId });
    }

    override async handleSubmit() {
        await this._onSubmit();
    }

    override async _onSubmit() {
        if (!this.channelId) return;
        const item = this._currentChannel();
        if (!item) {
            this.toast('sync:channel_settings.err_no_channel', { type: 'error' });
            return;
        }
        const trimmed = this._name.trim();
        if (item.type !== 'direct' && trimmed === '') {
            this.toast('sync:channel_settings.err_name_required', { type: 'error' });
            return;
        }
        const body: Record<string, unknown> = {
            transcribe_voice_messages: this._transcribe,
            speech_to_chat_enabled: this._speechToChat,
        };
        if (item.type !== 'direct') {
            body.name = trimmed;
        }
        if (item.type !== 'direct') {
            if (this._avatarIntent === 'removed') {
                body.avatar_url = null;
            } else if (this._avatarIntent === 'replaced') {
                body.avatar_url = this._avatarDraftUrl;
            }
        }
        this.loading = true;
        try {
            if (this._inviteDomainsDirty && !await this._saveInviteSettings(false)) return;
            const ch = await this._channelUpdate.run({
                channel_id: this.channelId,
                body,
            });
            if (ch === null) return;
            const n = await this._notificationsOp.run({
                channel_id: this.channelId,
                notifications_muted: this._muted,
            });
            if (n === null) return;
            this.closeAfterSave();
        } finally {
            this.loading = false;
        }
    }
}

customElements.define('sync-channel-edit-modal', SyncChannelEditModal);
registerModalKind(SyncChannelEditModal.modalKind, 'sync-channel-edit-modal');
