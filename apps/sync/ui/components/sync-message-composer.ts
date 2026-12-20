/**
 * sync-message-composer — поле ввода с поддержкой:
 *   - reply mode (subscribe 'sync/messages_store/reply_mode_set')
 *   - edit mode (subscribe 'sync/messages_store/edit_mode_set')
 *   - file upload (drag-and-drop, paste, кнопка)
 *   - voice recording (MediaRecorder)
 *   - mention autocomplete (popup при '@')
 *   - typing notify (debounce 1500ms)
 *   - length limit SYNC_MESSAGE_TEXT_MAX_CHARS
 *
 * Отправка/редактирование — отдельные `createAsyncOp` фабрики:
 * `useOp('sync/messages_send')`, `useOp('sync/messages_edit')`.
 * Локальный optimistic-state — slice `sync/messages_store`
 * (`useSlice('sync/messages_store').addOptimistic / setReplyMode / setEditMode`).
 * Отказ отправки пишет `messagesSendOp`: `run()` резолвится и при ошибке транспорта.
 * Загрузка файла — `useOp('platform/file_create')` с FileCreateSpec.
 */

import { utcNow } from '@platform/lib/utils/instant.js';
import { composerFieldStyles, installComposerSizing } from '@platform/lib/components/composer-field.js';
import { renderFileInput } from '@platform/lib/components/file-input.js';
import type { SyncChannelsSlice, SyncMessagesStoreSlice } from '../events/sync.types.js';
import type { SelectController } from '@platform/lib/events/select-controller.js';
import type { PlatformEvent } from '@platform/lib/events/contract.js';
import type { AuthUser } from '@platform/lib/events/reducers/auth.js';
import type { OpController, ResourceController, ControllerFor } from '@platform/lib/base/use-resource.js';
import { isPlainRecord } from '@platform/lib/events/payload.js';
import { html, css } from 'lit';
import type {CSSResultGroup, PropertyDeclarations, TemplateResult} from 'lit';
import { PlatformElement } from '@platform/lib/platform-element/index.js';
import { buildSyncMessageFileCreateSpecJson } from '@platform/lib/utils/file-create-spec.js';
import '@platform/lib/components/platform-icon.js';
import { SYNC_MESSAGE_TEXT_MAX_CHARS } from './_helpers/sync-limits.js';
import { resolveDisplayName } from '../_helpers/sync-id-resolvers.js';
import { hasGetUserMediaApi, pickVoiceMimeType } from '@platform/lib/utils/voice-recording.js';
import { formatDurationMs } from '@platform/lib/utils/format-duration.js';

const TYPING_DEBOUNCE_MS = 1500;

const VOICE_DRAFT_WAVE_HEIGHTS_PX = Object.freeze([
    12, 20, 14, 24, 16, 22, 10, 26, 18, 14, 20, 16, 22, 12, 24, 18,
]);

const formatVoiceDurationMs = formatDurationMs;

function isSyncMessagesStore(value: unknown): value is SyncMessagesStoreSlice {
    return isPlainRecord(value) && isPlainRecord(value.byChannelId);
}

function isSyncChannelsState(value: unknown): value is SyncChannelsSlice {
    return isPlainRecord(value) && isPlainRecord(value.membersByChannel);
}

function eventRecord(event: PlatformEvent): Record<string, unknown> | null {
    return isPlainRecord(event.payload) ? event.payload : null;
}

function composerTextarea(root: ParentNode): HTMLTextAreaElement | null {
    const node = root.querySelector('textarea');
    if (node === null) {
        return null;
    }
    if (!(node instanceof HTMLTextAreaElement)) {
        throw new Error('sync-message-composer: textarea required');
    }
    return node;
}

export class SyncMessageComposer extends PlatformElement {
    static override properties: PropertyDeclarations = {
        channelId: { type: String },
        threadId: { type: String, attribute: 'thread-id' },
        _draft: { state: true },
        _attachments: { state: true },
        _recording: { state: true },
        _mentionQuery: { state: true },
        _emojiOpen: { state: true },
        _toolsOpen: { state: true },
        _mentionIndex: { state: true },
    };
    declare channelId: string;
    declare threadId: string;
    declare _draft: string;
    declare _attachments: Record<string, unknown>[];
    declare _recording: boolean;
    declare _mentionQuery: { query: string; atPos: number } | null;
    declare _emojiOpen: boolean;
    declare _toolsOpen: boolean;
    declare _mentionIndex: number;

    static override styles: CSSResultGroup = [PlatformElement.styles, composerFieldStyles, css`
        :host {
            display: flex;
            flex-direction: column;
            container: message-composer / inline-size;
            padding: var(--space-4) var(--island-page-inset);
            gap: var(--space-2);
        }
        @media (max-width: 767px) {
            :host { padding: var(--space-2); }
        }
        .mode-bar {
            display: flex;
            align-items: center;
            gap: var(--space-2);
            font-size: var(--text-xs);
            color: var(--text-secondary);
            padding: var(--space-2) var(--space-3);
            background: var(--glass-tint-subtle);
            border-left: 3px solid var(--accent);
            border-radius: var(--radius-md);
        }
        .mode-bar .cancel {
            background: transparent;
            border: none;
            color: var(--text-secondary);
            cursor: pointer;
            margin-left: auto;
            padding: 4px;
            border-radius: var(--radius-sm);
            display: inline-flex;
            align-items: center;
            justify-content: center;
        }
        .mode-bar .cancel:hover { background: var(--glass-tint-medium); color: var(--text-primary); }
        .mode-bar .cancel:disabled { opacity: var(--opacity-disabled); cursor: not-allowed; }
        .pill {
            position: relative;
            display: flex;
            align-items: center;
            gap: var(--space-1);
            padding: 6px 8px;
            background: var(--island-composer-bg);
            border: 1px solid var(--island-border);
            border-radius: var(--radius-2xl);
            box-shadow: var(--glass-shadow-medium);
            transition: border-color var(--motion-duration-micro), box-shadow var(--motion-duration-micro);
        }
        .pill:focus-within {
            border-color: var(--accent);
            box-shadow: var(--focus-ring), var(--glass-shadow-medium);
        }
        :host textarea {
            flex: 1;
            min-width: 0;
            min-height: 40px;
            max-height: 88px;
            padding: 8px var(--space-2);
            margin: 0;
            border: none;
            background: transparent;
            color: var(--text-primary);
            font: inherit;
            font-size: var(--text-base);
            line-height: 1.4;
            outline: none;
        }
        textarea::placeholder { color: var(--text-tertiary); }
        button.icon {
            display: inline-flex;
            align-items: center;
            justify-content: center;
            padding: 10px;
            border-radius: var(--radius-full);
            background: transparent;
            color: var(--text-tertiary);
            border: none;
            cursor: pointer;
            transition: background var(--motion-duration-micro), color var(--motion-duration-micro);
            flex-shrink: 0;
        }
        button.icon:hover { background: var(--glass-tint-medium); color: var(--accent); }
        button.icon.recording { color: var(--error); }
        button.send {
            display: inline-flex;
            align-items: center;
            justify-content: center;
            padding: 12px;
            background: var(--accent);
            color: var(--text-on-accent);
            border: none;
            border-radius: var(--radius-full);
            cursor: pointer;
            box-shadow: 0 2px 8px var(--accent-subtle);
            transition: transform var(--motion-duration-micro), box-shadow var(--motion-duration-micro);
            flex-shrink: 0;
        }
        button.send:hover { transform: translateY(-1px); background: var(--accent-hover); }
        button.send:active { transform: translateY(0); }
        button.send:disabled, button.icon:disabled { opacity: var(--opacity-disabled); cursor: not-allowed; transform: none; box-shadow: none; }
        button.send.recording {
            background: var(--error);
            box-shadow: 0 0 0 0 color-mix(in srgb, var(--error) 60%, transparent);
            animation: rec-pulse 1.4s ease-in-out infinite;
        }
        @keyframes rec-pulse {
            0%   { box-shadow: 0 0 0 0 color-mix(in srgb, var(--error) 55%, transparent); }
            70%  { box-shadow: 0 0 0 10px color-mix(in srgb, var(--error) 0%, transparent); }
            100% { box-shadow: 0 0 0 0 color-mix(in srgb, var(--error) 0%, transparent); }
        }
        .attachments {
            display: flex;
            flex-wrap: wrap;
            gap: var(--space-1);
        }
        .att {
            display: inline-flex;
            align-items: center;
            gap: 4px;
            background: var(--glass-tint-subtle);
            padding: 4px 10px;
            border-radius: var(--radius-full);
            font-size: var(--text-xs);
            color: var(--text-secondary);
            cursor: pointer;
        }
        .voice-draft {
            display: flex;
            align-items: center;
            gap: var(--space-2);
            width: 100%;
            flex-basis: 100%;
            min-width: 0;
            padding: var(--space-2) var(--space-3);
            border-radius: var(--radius-lg);
            border: 1px solid var(--glass-border-subtle);
            background: var(--glass-tint-subtle);
            box-sizing: border-box;
        }
        .voice-draft-mic {
            display: inline-flex;
            align-items: center;
            justify-content: center;
            flex-shrink: 0;
            width: 36px;
            height: 36px;
            border-radius: var(--radius-full);
            background: var(--accent-subtle);
            color: var(--accent);
        }
        .voice-draft-waves {
            display: flex;
            align-items: center;
            justify-content: center;
            gap: 3px;
            flex: 1;
            min-width: 0;
            height: 32px;
        }
        .voice-draft-waves span {
            display: block;
            width: 3px;
            border-radius: 2px;
            background: var(--accent);
            opacity: 0.8;
            flex-shrink: 0;
        }
        .voice-draft-meta {
            display: flex;
            flex-direction: column;
            align-items: flex-end;
            gap: 2px;
            flex-shrink: 0;
        }
        .voice-draft-time {
            font-size: var(--text-xs);
            font-variant-numeric: tabular-nums;
            color: var(--text-secondary);
        }
        .voice-draft-remove {
            display: inline-flex;
            align-items: center;
            justify-content: center;
            padding: 6px;
            margin: -4px -4px -4px 0;
            border: none;
            border-radius: var(--radius-full);
            background: transparent;
            color: var(--text-tertiary);
            cursor: pointer;
        }
        .voice-draft-remove:hover {
            background: var(--glass-tint-medium);
            color: var(--text-primary);
        }
        .mention-popup {
            position: absolute;
            bottom: 100%;
            left: 0;
            background: var(--glass-solid-medium);
            border: 1px solid var(--glass-border-medium);
            border-radius: var(--radius-lg);
            min-width: min(220px, 100%);
            max-width: 100%;
            overflow-wrap: anywhere;
            max-height: 240px;
            overflow-y: auto;
            box-shadow: var(--glass-shadow-medium);
            z-index: 10;
        }
        .mention-popup .item {
            padding: var(--space-2) var(--space-3);
            cursor: pointer;
        }
        .mention-popup .item:hover, .mention-popup .item.active { background: var(--glass-tint-medium); }
        .emoji-anchor {
            position: relative;
            display: inline-flex;
            align-items: center;
            flex-shrink: 0;
        }
        .emoji-popup {
            position: absolute;
            right: 0;
            bottom: 100%;
            margin-bottom: 8px;
            background: var(--glass-solid-strong);
            border: 1px solid var(--glass-border-medium);
            border-radius: var(--radius-lg);
            width: min(240px, 100cqi);
            padding: var(--space-2);
            display: grid;
            grid-template-columns: repeat(auto-fit, minmax(32px, 1fr));
            gap: 4px;
            box-shadow: var(--glass-shadow-medium);
            z-index: 10;
            box-sizing: border-box;
        }
        button.tools { display: none; }
        button.send, button.icon {
            width: var(--control-height);
            height: var(--control-height);
        }
        @container message-composer (max-width: 430px) {
            .pill {
                display: grid;
                grid-template-columns: auto minmax(0, 1fr) auto;
                gap: 0;
                padding: var(--space-1);
            }
            button.tools { display: inline-flex; grid-area: 1 / 1; }
            button.tools[aria-expanded="true"] { background: var(--selection-bg); color: var(--selection-text); }
            .pill textarea { grid-area: 1 / 2; font-size: 1rem; width: 100%; padding-inline: var(--space-1); }
            .pill textarea::placeholder { white-space: nowrap; text-overflow: ellipsis; }
            button.send { grid-area: 1 / 3; }
            .pill > button.icon:not(.tools), .emoji-anchor { grid-row: 2; justify-self: center; }
            .emoji-anchor { position: static; }
            .tools[aria-expanded="false"] ~ :is(button.icon, .emoji-anchor) { display: none; }
        }
        .warn { color: var(--error); font-size: var(--text-xs); padding: 0 var(--space-3); }
        .edit-error {
            color: var(--error);
            font-size: var(--text-xs);
            line-height: 1.35;
            margin-top: 4px;
            padding: 0 var(--space-3);
            border-left: 3px solid transparent;
        }
    `];
    private _sendOp: OpController;
    private _editOp: OpController;
    private _upload: OpController;
    private _typing: OpController;
    private _members: ResourceController;
    private _store: ControllerFor<'sync/messages_store'>;
    private _messagesStoreSel: SelectController<SyncMessagesStoreSlice | undefined>;
    private _channelsSel: SelectController<SyncChannelsSlice | undefined>;
    private _authSel: SelectController<AuthUser | null>;
    private _mediaRecorder: MediaRecorder | null;
    private _recordedChunks: Blob[];
    private _recordStartedAt: number | null;
    private _typingTimer: ReturnType<typeof setTimeout> | null;

    constructor() {
        super();
        installComposerSizing(this);
        this.channelId = '';
        this.threadId = '';
        this._draft = '';
        this._attachments = [];
        this._toolsOpen = false;
        this._emojiOpen = false;
        this._recording = false;
        this._mentionQuery = null;
        this._mediaRecorder = null;
        this._recordedChunks = [];
        this._recordStartedAt = null;
        this._typingTimer = null;
        this._mentionIndex = 0;
        this._sendOp = this.useOp('sync/messages_send');
        this._editOp = this.useOp('sync/messages_edit');
        this._upload = this.useOp('platform/file_create');
        this._typing = this.useOp('sync/channel_typing');
        this._members = this.useResource('sync/company_members');
        this._store = this.useSlice('sync/messages_store');
        this._messagesStoreSel = this.select((s) => {
            const store = s.syncMessagesStore;
            return isSyncMessagesStore(store) ? store : undefined;
        });
        this._channelsSel = this.select((s) => {
            const channels = s.syncChannels;
            return isSyncChannelsState(channels) ? channels : undefined;
        });
        this._authSel = this.select((s) => s.auth.user);
        this.useEvent('sync/messages_store/reply_mode_set', (event) => this._onReplyMode(event));
        this.useEvent('sync/messages_store/edit_mode_set', (event) => this._onEditMode(event));
        this.useEvent('sync/messages_store/optimistic_resend_requested', (event) => this._onResendRequested(event));
    }

    async _onResendRequested(event: PlatformEvent) {
        const p = eventRecord(event);
        if (p === null || typeof p.channelId !== 'string' || typeof p.localId !== 'string') return;
        if (p.channelId !== this.channelId) return;
        const slice = this._messagesStoreSel.value;
        const channelData = slice && slice.byChannelId && slice.byChannelId[p.channelId];
        if (!channelData || typeof channelData.pendingByLocalId !== 'object') return;
        const pending = channelData.pendingByLocalId[p.localId];
        if (!pending || !Array.isArray(pending.contents)) return;
        const body: Record<string, unknown> = { contents: pending.contents, local_id: p.localId };
        if (typeof pending.thread_id === 'string') body.thread_id = pending.thread_id;
        if (typeof pending.parent_message_id === 'string') body.parent_message_id = pending.parent_message_id;
        await this._sendOp.run({ channel_id: p.channelId, body });
    }

    _onReplyMode(event: PlatformEvent) {
        const p = eventRecord(event);
        const messageId = p === null ? undefined : p.messageId;
        this.requestUpdate();
        if (typeof messageId === 'string' && messageId !== '') {
            this._focusTextarea({ selectAll: false });
        }
    }

    _onEditMode(event: PlatformEvent) {
        const p = eventRecord(event);
        const messageId = p === null ? undefined : p.messageId;
        if (typeof messageId !== 'string' || messageId === '') {
            this.requestUpdate();
            return;
        }
        const slice = this._messagesStoreSel.value;
        const channelData = slice && slice.byChannelId && slice.byChannelId[this.channelId];
        if (!channelData || !Array.isArray(channelData.items)) return;
        const message = channelData.items.find((m: Record<string, unknown>) => m.message_id === messageId);
        if (!message || !Array.isArray(message.contents)) return;
        const contents = message.contents;
        if (!Array.isArray(contents)) return;
        const textBlock = contents.find((block) => isPlainRecord(block) && block.type === 'text/plain');
        const data = textBlock !== undefined && isPlainRecord(textBlock.data) ? textBlock.data : null;
        const draft = data && typeof data.body === 'string'
            ? data.body
            : (data && typeof data.text === 'string' ? data.text : '');
        this._draft = draft;
        this.requestUpdate();
        this._focusTextarea({ selectAll: true });
    }

    _clickPicker(id: string): void {
        const node = this.renderRoot.querySelector(`#${id}`);
        if (!(node instanceof HTMLElement)) {
            throw new Error(`sync-message-composer: ${id} control required`);
        }
        this._toolsOpen = false;
        this._emojiOpen = false;
        node.click();
    }

    _focusTextarea({ selectAll }: { selectAll: boolean }) {
        this.updateComplete.then(() => {
            const ta = composerTextarea(this.renderRoot);
            if (!ta) return;
            ta.focus();
            if (selectAll) {
                const len = typeof ta.value === 'string' ? ta.value.length : 0;
                if (len > 0) ta.setSelectionRange(len, len);
            } else {
                const len = typeof ta.value === 'string' ? ta.value.length : 0;
                ta.setSelectionRange(len, len);
            }
        });
    }

    _onInput(e: Event) {
        this._toolsOpen = false;
        this._emojiOpen = false;
        const target = e.target;
        if (!(target instanceof HTMLTextAreaElement)) {
            throw new Error('sync-message-composer: textarea required');
        }
        const text = target.value;
        this._draft = text;
        this._maybeNotifyTyping();
        this._maybeMentionPopup(text, target);
    }

    _maybeNotifyTyping() {
        if (this._typingTimer) return;
        if (!this.channelId) return;
        this._typing.run({ channel_id: this.channelId, typing: true });
        this._typingTimer = setTimeout(() => { this._typingTimer = null; }, TYPING_DEBOUNCE_MS);
    }

    _maybeMentionPopup(text: string, textarea: HTMLTextAreaElement) {
        const cursor = textarea.selectionStart;
        const before = text.slice(0, cursor);
        const lastAt = before.lastIndexOf('@');
        if (lastAt < 0) {
            this._mentionQuery = null;
            return;
        }
        const query = before.slice(lastAt + 1);
        if (query.includes(' ') || query.includes('\n')) {
            this._mentionQuery = null;
            return;
        }
        this._mentionQuery = { query, atPos: lastAt };
    }

    _filteredMembers() {
        if (!this._mentionQuery) return [];
        const q = this._mentionQuery.query.toLowerCase();
        const channelMemberIds = this._channelMemberIdSet();
        return this._members.items
            .filter((m: Record<string, unknown>) => {
                const name = resolveDisplayName(m).toLowerCase();
                const userId = m && typeof m.user_id === 'string' ? m.user_id.toLowerCase() : '';
                return name.includes(q) || userId.includes(q);
            })
            .sort((a: Record<string, unknown>, b: Record<string, unknown>) => {
                const aId = a && typeof a.user_id === 'string' ? a.user_id : '';
                const bId = b && typeof b.user_id === 'string' ? b.user_id : '';
                const aInChannel = channelMemberIds.has(aId) ? 0 : 1;
                const bInChannel = channelMemberIds.has(bId) ? 0 : 1;
                if (aInChannel !== bInChannel) return aInChannel - bInChannel;
                return resolveDisplayName(a).localeCompare(resolveDisplayName(b));
            })
            .slice(0, 8);
    }

    _channelMemberIdSet() {
        const slice = this._channelsSel.value;
        const byChannel = slice && slice.membersByChannel;
        const raw = byChannel && this.channelId ? byChannel[this.channelId] : null;
        if (!Array.isArray(raw)) return new Set();
        const ids = raw
            .map((m: Record<string, unknown>) => (m && typeof m.user_id === 'string' ? m.user_id : ''))
            .filter((id: string) => id !== '');
        return new Set<string>(ids);
    }

    private _onToolsKeyDown(e: KeyboardEvent) {
        if (e.key !== 'Escape' || !this._toolsOpen) return;
        this._toolsOpen = false;
        this._emojiOpen = false;
        this.renderRoot.querySelector<HTMLButtonElement>('.tools')?.focus();
    }

    _onKeyDown(e: KeyboardEvent) {
        const suggestions = this._filteredMembers();
        if (suggestions.length > 0) {
            if (e.key === 'ArrowDown') { e.preventDefault(); this._mentionIndex = (this._mentionIndex + 1) % suggestions.length; return; }
            if (e.key === 'ArrowUp')   { e.preventDefault(); this._mentionIndex = (this._mentionIndex - 1 + suggestions.length) % suggestions.length; return; }
            if (e.key === 'Enter' && !e.shiftKey) {
                e.preventDefault();
                const idx = Math.max(0, Math.min(this._mentionIndex, suggestions.length - 1));
                const member = suggestions[idx];
                if (member === undefined) {
                    throw new Error('sync-message-composer: mention missing');
                }
                this._insertMention(member);
                return;
            }
            if (e.key === 'Escape') { this._mentionQuery = null; return; }
        }
        if (e.key === 'Escape') {
            if (this._toolsOpen) return;
            if (this._emojiOpen) { this._emojiOpen = false; return; }
            this._cancelMode();
            return;
        }
        if (e.key === 'Enter' && !e.shiftKey) {
            e.preventDefault();
            this._send();
        }
    }

    _onInsertEmoji(emoji: string) {
        this._draft = this._draft + emoji;
        this._toolsOpen = false;
        this._emojiOpen = false;
    }

    _insertMention(member: { user_id?: unknown }) {
        if (!this._mentionQuery) return;
        if (typeof member.user_id !== 'string' || member.user_id.length === 0) {
            throw new Error('sync-message-composer: mention user_id required');
        }
        const before = this._draft.slice(0, this._mentionQuery.atPos);
        const after = this._draft.slice(this._mentionQuery.atPos + 1 + this._mentionQuery.query.length);
        const insert = `@${member.user_id} `;
        this._draft = `${before}${insert}${after}`;
        this._mentionQuery = null;
    }

    async _onPickFiles(e: Event) {
        const target = e.target;
        if (!(target instanceof HTMLInputElement)) {
            throw new Error('sync-message-composer: file input required');
        }
        const fileList = target.files;
        const files = fileList ? Array.from(fileList) : [];
        for (const file of files) {
            await this._uploadFile(file);
        }
        target.value = '';
    }

    async _onPaste(e: ClipboardEvent) {
        const itemList = e.clipboardData ? e.clipboardData.items : null;
        const items = itemList ? Array.from(itemList) : [];
        for (const item of items) {
            if (item.kind === 'file') {
                const file = item.getAsFile();
                if (file) await this._uploadFile(file);
            }
        }
    }

    async _onDrop(e: DragEvent) {
        e.preventDefault();
        const fileList = e.dataTransfer ? e.dataTransfer.files : null;
        const files = fileList ? Array.from(fileList) : [];
        for (const file of files) {
            await this._uploadFile(file);
        }
    }

    async _uploadFile(file: File, opts?: { voiceMessage?: boolean; durationMsApprox?: number }) {
        if (typeof this.channelId !== 'string' || this.channelId.length === 0) {
            throw new Error('sync-message-composer: channelId required for file upload');
        }
        const spec = buildSyncMessageFileCreateSpecJson({ channelId: this.channelId });
        await this._upload.run({ file, spec });
        const uploaded = this._upload.lastResult;
        if (!isPlainRecord(uploaded) || typeof uploaded.file_id !== 'string' || uploaded.file_id === '') {
            throw new Error('sync-message-composer: upload file_id required');
        }
        const result = uploaded;
        const meta = typeof opts === 'object' && opts !== null ? opts : null;
        const voiceMessage = meta !== null && meta.voiceMessage === true;
        let recordDurationMs = null;
        if (meta !== null && typeof meta.durationMsApprox === 'number' && meta.durationMsApprox > 0) {
            recordDurationMs = meta.durationMsApprox;
        }
        const contentType = (typeof result.content_type === 'string' && result.content_type !== '')
            ? result.content_type
            : file.type;
        const originalName = (typeof result.original_name === 'string' && result.original_name !== '')
            ? result.original_name
            : file.name;
        const fileSize = typeof result.file_size === 'number' ? result.file_size : file.size;
        const entry: Record<string, unknown> = { file_id: result.file_id, original_name: originalName, content_type: contentType, file_size: fileSize };
        if (typeof result.duration_ms === 'number') {
            entry.duration_ms = result.duration_ms;
        } else if (recordDurationMs !== null) {
            entry.duration_ms = recordDurationMs;
        }
        if (typeof result.url === 'string' && result.url !== '') entry.url = result.url;
        if (voiceMessage) entry.voiceMessage = true;
        this._attachments = [...this._attachments, entry];
    }

    _removeAttachment(idx: number) {
        this._attachments = this._attachments.filter((_, i) => i !== idx);
    }

    async _toggleRecording() {
        if (this._recording) {
            if (this._mediaRecorder) this._mediaRecorder.stop();
            return;
        }
        if (!hasGetUserMediaApi()) {
            this.toast('composer.voice_insecure_context', { type: 'error' });
            return;
        }
        if (typeof window.MediaRecorder === 'undefined') {
            this.toast('composer.voice_unsupported', { type: 'error' });
            return;
        }
        let stream: MediaStream;
        try {
            stream = await navigator.mediaDevices.getUserMedia({ audio: true });
        } catch (err) {
            const code = isPlainRecord(err) && typeof err.name === 'string' ? err.name : '';
            const i18nKey = code === 'NotAllowedError' || code === 'SecurityError'
                ? 'composer.voice_permission_denied'
                : (code === 'NotFoundError' ? 'composer.voice_no_microphone' : 'composer.voice_failed');
            this.toast(i18nKey, { type: 'error' });
            return;
        }
        const chosen = pickVoiceMimeType() || 'audio/webm';
        const recorder = chosen ? new MediaRecorder(stream, { mimeType: chosen }) : new MediaRecorder(stream);
        this._recordedChunks = [];
        this._mediaRecorder = recorder;
        recorder.ondataavailable = (ev: BlobEvent) => { if (ev.data.size > 0) this._recordedChunks.push(ev.data); };
        recorder.onstop = async () => {
            const endedAt = Date.now();
            const startedAt = typeof this._recordStartedAt === 'number' ? this._recordStartedAt : endedAt;
            this._recordStartedAt = null;
            const durationMsApprox = Math.max(0, endedAt - startedAt);
            stream.getTracks().forEach((t) => t.stop());
            this._recording = false;
            const blob = new Blob(this._recordedChunks, { type: chosen });
            const ext = chosen.includes('mp4') ? 'm4a' : 'webm';
            const file = new File([blob], `voice-${Date.now()}.${ext}`, { type: blob.type });
            await this._uploadFile(file, { voiceMessage: true, durationMsApprox });
        };
        this._recordStartedAt = Date.now();
        recorder.start();
        this._recording = true;
    }

    _replyMessage() {
        const slice = this._messagesStoreSel.value;
        const replyId = slice && slice.replyToMessageId;
        if (typeof replyId !== 'string' || replyId === '') return null;
        const channelData = slice && slice.byChannelId && slice.byChannelId[this.channelId];
        if (!channelData || !Array.isArray(channelData.items)) return null;
        const found = channelData.items.find((m: Record<string, unknown>) => m.message_id === replyId);
        return found ? found : null;
    }

    _editMessageId() {
        const slice = this._messagesStoreSel.value;
        if (!slice || typeof slice.editMessageId !== 'string') return null;
        return slice.editMessageId;
    }

    _editFailure(): string | null {
        const editId = this._editMessageId();
        if (editId === null) return null;
        const error = this._editOp.error;
        if (error === null || error === '') return null;
        const request = this._editOp.state.lastRequest;
        const payload = request !== null && isPlainRecord(request.payload) ? request.payload : null;
        const messageId = payload !== null && typeof payload.message_id === 'string' ? payload.message_id : '';
        if (messageId !== editId) return null;
        return error;
    }

    _cancelMode() {
        this._store.setReplyMode({ messageId: null });
        this._store.setEditMode({ messageId: null });
        this._draft = '';
    }

    async _send() {
        const text = this._draft.trim();
        if (text.length === 0 && this._attachments.length === 0) return;
        if (text.length > SYNC_MESSAGE_TEXT_MAX_CHARS) return;
        if (!this.channelId) return;

        const editId = this._editMessageId();
        if (editId) {
            const saved = await this._editOp.run({
                channel_id: this.channelId,
                message_id: editId,
                body: { contents: [{ type: 'text/plain', data: { body: text }, order: 0 }] },
            });
            if (saved === null) return;
            this._cancelMode();
            return;
        }

        const contents: Record<string, unknown>[] = [];
        if (text.length > 0) {
            contents.push({ type: 'text/plain', data: { body: text }, order: 0 });
        }
        for (const att of this._attachments) {
            const contentType = typeof att.content_type === 'string' ? att.content_type : '';
            const isAudio = contentType.startsWith('audio/');
            const isVideo = contentType.startsWith('video/');
            const isImage = contentType.startsWith('image/');
            const blockType = isAudio ? 'file/audio'
                : isVideo ? 'file/video'
                : isImage ? 'file/image'
                : 'file/document';
            const data: Record<string, unknown> = {
                file_id: att.file_id,
                original_name: att.original_name,
                content_type: contentType,
                file_size: att.file_size,
            };
            if (isAudio) {
                data.duration_ms = typeof att.duration_ms === 'number' ? att.duration_ms : 0;
            }
            if (isVideo && typeof att.duration_ms === 'number') {
                data.duration_ms = att.duration_ms;
            }
            contents.push({ type: blockType, data, order: contents.length });
        }

        const reply = this._replyMessage();
        const localId = `local_${Date.now().toString(36)}_${Math.floor(Math.random() * 0xffffff).toString(36)}`;
        const body: Record<string, unknown> = { contents, local_id: localId };
        if (this.threadId) body.thread_id = this.threadId;
        if (reply) body.parent_message_id = reply.message_id;

        const me = this._authSel.value;
        const optimisticItem: Record<string, unknown> = {
            local_id: localId,
            message_id: localId,
            channel_id: this.channelId,
            contents,
            sender: me ? { user_id: me.user_id, display_name: me.name } : null,
            sent_at: utcNow(),
            status: 'sending',
        };
        if (this.threadId) optimisticItem.thread_id = this.threadId;
        if (reply) optimisticItem.parent_message_id = reply.message_id;
        this._store.addOptimistic({
            channelId: this.channelId,
            item: optimisticItem,
        });
        this._draft = '';
        this._attachments = [];
        this._toolsOpen = false;
        this._emojiOpen = false;
        if (reply) this._store.setReplyMode({ messageId: null });
        await this._sendOp.run({ channel_id: this.channelId, body });
    }

    override render(): TemplateResult {
        const reply = this._replyMessage();
        const editing = this._editMessageId();
        const overLimit = this._draft.length > SYNC_MESSAGE_TEXT_MAX_CHARS;
        const memberSuggestions = this._filteredMembers();
        const emojis = ['👍', '❤️', '😂', '🎉', '🔥', '👏', '😮', '😢', '🙏', '🤔', '💯', '🚀', '✨', '🌟', '💡', '✅', '⚡', '🎯'];
        return html`
            ${reply ? html`
                <div class="mode-bar">
                    <span>${this.t('composer.reply_to', { name: resolveDisplayName(reply.sender) })}</span>
                    <button class="cancel" @click=${this._cancelMode} title=${this.t('composer.cancel')}>
                        <platform-icon name="close" size="14"></platform-icon>
                    </button>
                </div>
            ` : ''}
            ${editing ? html`
                <div class="mode-bar" aria-busy=${this._editOp.busy ? 'true' : 'false'}>
                    <span>${this._editOp.busy ? this.t('composer.edit_pending') : this.t('composer.editing')}</span>
                    <button class="cancel" @click=${this._cancelMode} title=${this.t('composer.cancel')} ?disabled=${this._editOp.busy}>
                        <platform-icon name="close" size="14"></platform-icon>
                    </button>
                </div>
                ${(() => {
                    const failure = this._editFailure();
                    if (failure === null) return '';
                    return html`<div class="edit-error" role="alert">${this.t('composer.edit_failed', { error: failure })}</div>`;
                })()}
            ` : ''}
            ${this._attachments.length > 0 ? html`
                <div class="attachments">
                    ${this._attachments.map((att: Record<string, unknown>, i: number) => {
                        const contentType = typeof att.content_type === 'string' ? att.content_type : '';
                        const isVoiceDraft = att.voiceMessage === true && contentType.startsWith('audio/');
                        if (isVoiceDraft) {
                            const dur = typeof att.duration_ms === 'number' ? att.duration_ms : 0;
                            return html`
                                <div class="voice-draft" role="group" aria-label=${this.t('composer.voice_draft_label')}>
                                    <span class="voice-draft-mic" aria-hidden="true">
                                        <platform-icon name="mic" size="18"></platform-icon>
                                    </span>
                                    <div class="voice-draft-waves" aria-hidden="true">
                                        ${VOICE_DRAFT_WAVE_HEIGHTS_PX.map((h) => html`<span style="height:${h}px"></span>`)}
                                    </div>
                                    <div class="voice-draft-meta">
                                        <span class="voice-draft-time">${formatVoiceDurationMs(dur)}</span>
                                        <button
                                            type="button"
                                            class="voice-draft-remove"
                                            title=${this.t('composer.remove_attachment')}
                                            aria-label=${this.t('composer.remove_attachment')}
                                            @click=${() => this._removeAttachment(i)}
                                        >
                                            <platform-icon name="close" size="14"></platform-icon>
                                        </button>
                                    </div>
                                </div>
                            `;
                        }
                        return html`
                            <span class="att" @click=${() => this._removeAttachment(i)}>
                                ${typeof att.original_name === 'string' ? att.original_name : ''}
                                <platform-icon name="close" size="12"></platform-icon>
                            </span>
                        `;
                    })}
                </div>
            ` : ''}
            <div class="pill" @keydown=${this._onToolsKeyDown} @drop=${this._onDrop} @dragover=${(e: Event) => e.preventDefault()}>
                ${memberSuggestions.length > 0 ? html`
                    <div class="mention-popup">
                        ${memberSuggestions.map((m: Record<string, unknown>, i: number) => html`
                            <div
                                class="item ${i === Math.max(0, Math.min(this._mentionIndex, memberSuggestions.length - 1)) ? 'active' : ''}"
                                data-user-id=${m.user_id}
                                @click=${() => this._insertMention(m)}
                            >${resolveDisplayName(m)}</div>
                        `)}
                    </div>
                ` : ''}
                ${renderFileInput({
                    id: 'photopick',
                    accept: 'image/*,video/*',
                    multiple: true,
                    onChange: this._onPickFiles,
                })}
                ${renderFileInput({
                    id: 'filepick',
                    multiple: true,
                    onChange: this._onPickFiles,
                })}
                <button class="icon tools" type="button" aria-expanded=${String(this._toolsOpen)}
                    aria-label=${this.t('chat_view.more_aria')}
                    @click=${() => { this._emojiOpen = false; this._toolsOpen = !this._toolsOpen; }}>
                    <platform-icon name=${this._toolsOpen ? 'close' : 'plus'} size="22"></platform-icon>
                </button>
                <button class="icon" title=${this.t('composer.attach_photo_video')} @click=${() => this._clickPicker('photopick')}>
                    <platform-icon name="image" size="22"></platform-icon>
                </button>
                <button class="icon" title=${this.t('composer.attach_file')} @click=${() => this._clickPicker('filepick')}>
                    <platform-icon name="paperclip" size="22"></platform-icon>
                </button>
                <textarea
                    data-canon="composer"
                    rows="1"
                    .value=${this._draft}
                    @input=${this._onInput}
                    @keydown=${this._onKeyDown}
                    @paste=${this._onPaste}
                    aria-label=${this.t('composer.placeholder')}
                    placeholder=${this.t('composer.placeholder')}
                ></textarea>
                <span class="emoji-anchor">
                    ${this._emojiOpen ? html`
                        <div class="emoji-popup">
                            ${emojis.map((e) => html`
                                <span style="cursor: pointer; font-size: 18px; padding: 4px; text-align: center; border-radius: var(--radius-sm);" @click=${() => this._onInsertEmoji(e)}>${e}</span>
                            `)}
                        </div>
                    ` : ''}
                    <button class="icon" title=${this.t('composer.emoji_title')} @click=${() => { this._emojiOpen = !this._emojiOpen; }}>
                        <platform-icon name="smile" size="22"></platform-icon>
                    </button>
                </span>
                ${(() => {
                    const hasContent = this._draft.trim().length > 0 || this._attachments.length > 0;
                    if (this._recording) {
                        return html`<button
                            class="send recording"
                            @click=${this._toggleRecording}
                            title=${this.t('composer.action_voice_stop')}
                            aria-label=${this.t('composer.action_voice_stop')}
                        ><platform-icon name="stop" size="20"></platform-icon></button>`;
                    }
                    if (hasContent) {
                        const editBusy = editing !== null && this._editOp.busy;
                        const sendLabel = editBusy ? this.t('composer.edit_pending') : this.t('composer.action_send');
                        return html`<button
                            class="send"
                            @click=${this._send}
                            ?disabled=${overLimit || editBusy}
                            aria-busy=${editBusy ? 'true' : 'false'}
                            title=${sendLabel}
                            aria-label=${sendLabel}
                        ><platform-icon name="send" size="20"></platform-icon></button>`;
                    }
                    return html`<button
                        class="send"
                        @click=${this._toggleRecording}
                        title=${this.t('composer.action_voice')}
                        aria-label=${this.t('composer.action_voice')}
                    ><platform-icon name="mic" size="20"></platform-icon></button>`;
                })()}
            </div>
            ${overLimit ? html`<div class="warn">${this.t('composer.over_limit', { max: SYNC_MESSAGE_TEXT_MAX_CHARS })}</div>` : ''}
        `;
    }
}

customElements.define('sync-message-composer', SyncMessageComposer);
