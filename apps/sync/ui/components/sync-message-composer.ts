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

import type { ReplyDecision } from '@platform/lib/events/wire/sync.gen.js';
import { keyed } from 'lit/directives/keyed.js';
import './sync-guide-picker.js';
import { sendOptimistic } from '../_helpers/message-actions.js';
import { composerFieldStyles, installComposerSizing } from '@platform/lib/components/composer-field.js';
import { renderFileInput } from '@platform/lib/components/file-input.js';
import type { SelectController } from '@platform/lib/events/select-controller.js';
import type { AuthUser } from '@platform/lib/events/reducers/auth.js';
import type { OpController, ResourceController, ControllerFor } from '@platform/lib/base/use-resource.js';
import { isPlainRecord } from '@platform/lib/events/payload.js';
import { html, css, nothing } from 'lit';
import type {CSSResultGroup, PropertyDeclarations, PropertyValues, TemplateResult} from 'lit';
import { PlatformElement } from '@platform/lib/platform-element/index.js';
import { buildSyncMessageFileCreateSpecJson } from '@platform/lib/utils/file-create-spec.js';
import '@platform/lib/components/platform-icon.js';
import '@platform/lib/components/platform-button.js';
import { SYNC_MESSAGE_TEXT_MAX_CHARS } from './_helpers/sync-limits.js';
import { PlatformFilePickerModal, type PickedFile } from '@platform/lib/components/platform-file-picker-modal.js';
import { resolveChannelTitle, resolveDisplayName, supportIdentity } from '../_helpers/sync-id-resolvers.js';
import { extractMentionedUserIdsFromPlainText, mentionParticipants } from '../_helpers/sync-mention-text.js';
import { hasGetUserMediaApi, pickVoiceMimeType } from '@platform/lib/utils/voice-recording.js';
import { formatDurationMs } from '@platform/lib/utils/format-duration.js';

const TYPING_DEBOUNCE_MS = 1500;

const VOICE_DRAFT_WAVE_HEIGHTS_PX = Object.freeze([
    12, 20, 14, 24, 16, 22, 10, 26, 18, 14, 20, 16, 22, 12, 24, 18,
]);

const formatVoiceDurationMs = formatDurationMs;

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
        supportService: { attribute: false },
        operatorAfter: { attribute: false },
        callId: { type: String, attribute: 'call-id' },
        _uploadCount: { state: true },
        _uploadFailed: { state: true },
        _requestingMic: { state: true },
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
    declare supportService?: string;
    declare operatorAfter?: string;
    declare callId: string;
    declare _uploadCount: number;
    declare _uploadFailed: boolean;
    declare _requestingMic: boolean;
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
            border-radius: var(--radius-full);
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
        .decisions {
            display: flex;
            flex-wrap: wrap;
            justify-content: flex-end;
            gap: var(--space-1);
        }
        .decisions platform-button { flex: 1 1 auto; }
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
            max-height: min(24dvh, 12rem);
            overflow-y: auto;
            display: flex;
            flex-wrap: wrap;
            gap: var(--space-1);
        }
        .att span { overflow: hidden; white-space: nowrap; text-overflow: ellipsis; }
        .att platform-icon { flex: none; }
        .upload-feedback {
            display: flex;
            align-items: center;
            gap: var(--space-2);
            color: var(--text-secondary);
            font-size: var(--text-sm);
        }
        .upload-feedback button { margin-inline-start: auto; }
        .att {
            display: inline-flex;
            border: 1px solid var(--island-border);
            max-width: 100%;
            min-height: 36px;
            align-items: center;
            gap: 4px;
            background: var(--glass-tint-subtle);
            padding: 4px 10px;
            border-radius: var(--radius-full);
            font-size: var(--text-xs);
            color: var(--text-secondary);
            cursor: pointer;
        }
        .include-service { align-self: flex-start; }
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
            border-radius: var(--radius-full);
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
                grid-template-columns: auto repeat(2, minmax(0, 1fr)) auto;
                gap: 0;
                padding: var(--space-1);
            }
            button.tools { display: inline-flex; grid-area: 1 / 1; }
            button.tools[aria-expanded="true"] { background: var(--selection-bg); color: var(--selection-text); }
            .pill textarea { grid-area: 1 / 2 / 2 / 4; font-size: 1rem; width: 100%; padding-inline: var(--space-1); }
            .pill textarea::placeholder { white-space: nowrap; text-overflow: ellipsis; }
            button.send { grid-area: 1 / 4; }
            .pill > button.icon:not(.tools), .emoji-anchor { grid-row: 2; justify-self: center; }
            .emoji-anchor { position: static; }
            .tools[aria-expanded="false"] ~ :is(button.icon, .emoji-anchor) { display: none; }
        }
        :host([call-id]) {
            padding: var(--space-2) var(--space-3);
            border-top: 1px solid var(--sync-call-border);
            --text-primary: var(--sync-call-text);
            --text-secondary: var(--sync-call-text-subtle);
            --text-tertiary: var(--sync-call-text-subtle);
            --glass-solid-medium: var(--sync-call-panel-strong);
            --glass-solid-strong: var(--sync-call-panel-strong);
        }
        :host([call-id]) :is(.att, .pill) {
            background: var(--sync-call-surface);
            border-color: var(--sync-call-border-strong);
        }
        :host([call-id]) .pill:focus-within { border-color: var(--accent); }
        :host([call-id]) :is(button.send, button.icon) {
            min-width: 44px;
            min-height: 44px;
        }
        .pill button.icon:disabled { opacity: var(--opacity-disabled); cursor: not-allowed; }
        .emoji-popup button {
            place-self: center;
            width: var(--control-height-dense);
            height: var(--control-height-dense);
            display: grid;
            place-items: center;
            cursor: pointer;
            font-size: var(--text-lg);
            padding: 0;
            text-align: center;
            background: transparent;
            border: none;
            border-radius: var(--radius-full);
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
    private readonly _channels = this.useResource('sync/channels');
    private _authSel: SelectController<AuthUser | null>;
    private _mediaRecorder: MediaRecorder | null;
    private _session = new AbortController();
    private _draftKey = '';
    private _draftChannel = '';
    private decisionAt = '';
    private _draftCallId = '';
    private _beforeEdit: string | null = null;
    private _typingTimer: ReturnType<typeof setTimeout> | null;

    constructor() {
        super();
        installComposerSizing(this);
        this.channelId = '';
        this.callId = '';
        this._requestingMic = false;
        this._uploadCount = 0;
        this._uploadFailed = false;
        this.threadId = '';
        this._draft = '';
        this._attachments = [];
        this._toolsOpen = false;
        this._emojiOpen = false;
        this._recording = false;
        this._mentionQuery = null;
        this._mediaRecorder = null;
        this._typingTimer = null;
        this._mentionIndex = 0;
        this._sendOp = this.useOp('sync/messages_send');
        this._editOp = this.useOp('sync/messages_edit');
        this._upload = this.useOp('platform/file_create');
        this._typing = this.useOp('sync/channel_typing');
        this._members = this.useResource('sync/company_members');
        this._store = this.useSlice('sync/messages_store');
        this._authSel = this.select((s) => s.auth.user);
        this.useEvent('sync/context/channel_revoked', event => {
            if (isPlainRecord(event.payload) && event.payload.channel_id === this._draftChannel) this._leaveDraft(false);
        });
        this.useEvent('sync/context/company_cleared', () => this._leaveDraft(false));
        this.useEvent('sync/call_ui/overlay_closed', () => {
            if (this.callId) this._leaveDraft(false);
        });
    }

    private _activeEdit: string | null = null;
    private _activeReply: string | null = null;

    override connectedCallback() {
        super.connectedCallback();
        this.requestUpdate();
    }

    override disconnectedCallback() {
        this._leaveDraft(true);
        super.disconnectedCallback();
    }

    /** Keep typing local. Only park a draft when the editor leaves its conversation. */
    private _leaveDraft(save: boolean) {
        this._session.abort();
        this._releaseRecorder();
        if (this._typingTimer !== null) clearTimeout(this._typingTimer);
        this._typingTimer = null;
        if (save && this._draftKey) {
            this._store.saveDraft({
                key: this._draftKey, channelId: this._draftChannel, callId: this._draftCallId,
                text: this._beforeEdit ?? this._draft, attachments: this._attachments,
            });
        }
        this._draftKey = '';
        this.decisionAt = '';
        this._draft = '';
        this._beforeEdit = null;
        this._activeEdit = null;
        this._activeReply = null;
        this._mentionQuery = null;
        this._emojiOpen = false;
        this._toolsOpen = false;
        this._requestingMic = false;
        this._uploadCount = 0;
        this._uploadFailed = false;
        this._attachments = [];
    }

    override willUpdate(changed: PropertyValues<this>) {
        super.willUpdate(changed);
        if (!this.isConnected) return;
        const key = JSON.stringify([this._authSel.value?.user_id, this.channelId, this.threadId, this.callId]);
        if (this._draftKey !== key) {
            if (this._draftKey) this._leaveDraft(true);
            this._session = new AbortController();
            this._draftKey = key;
            this._draftChannel = this.channelId;
            this._draftCallId = this.callId;
            const saved = this._store.value.drafts[key];
            this._draft = saved?.text ?? '';
            this._attachments = saved ? [...saved.attachments] : [];
        }
        const reply = this._replyMessage();
        const replyId = typeof reply?.message_id === 'string' ? reply.message_id : null;
        const editId = this._editMessageId();
        if (editId !== this._activeEdit) {
            this._activeEdit = editId;
            if (editId) {
                this._beforeEdit ??= this._draft;
                const contents = this._target(editId)?.contents;
                const text = Array.isArray(contents) ? contents.find(b => isPlainRecord(b) && b.type === 'text/plain') : null;
                this._draft = isPlainRecord(text) && isPlainRecord(text.data) && typeof text.data.body === 'string'
                    ? text.data.body : '';
                this._focusTextarea();
            } else {
                this._draft = this._beforeEdit ?? '';
                this._beforeEdit = null;
            }
        }
        if (replyId && replyId !== this._activeReply) this._focusTextarea();
        this._activeReply = replyId;
        if (!this._draft.trim() && !this._attachments.length) this.decisionAt = '';
        else if (!editId && this.operatorAfter && !this.decisionAt) this.decisionAt = this.operatorAfter;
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

    focusRootDraft() {
        this._cancelMode();
        this._focusTextarea();
    }

    private _focusTextarea() {
        void this.updateComplete.then(() => {
            const field = composerTextarea(this.renderRoot);
            if (!field || !this.isConnected) return;
            field.focus();
            field.setSelectionRange(field.value.length, field.value.length);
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
        this._typing.run({channel_id: this.channelId, typing: true, ...(this.threadId && {thread_id: this.threadId})});
        this._typingTimer = setTimeout(() => { this._typingTimer = null; }, TYPING_DEBOUNCE_MS);
    }

    _maybeMentionPopup(text: string, textarea: HTMLTextAreaElement) {
        const cursor = textarea.selectionStart;
        const before = text.slice(0, cursor);
        const lastAt = before.lastIndexOf('@');
        if (lastAt < 0 || /[\p{L}\p{N}_.+-]$/u.test(before.slice(0, lastAt))) {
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

    private mentionCandidates() {
        const channel = this._channels.items.find(row => row.channel_id === this.channelId);
        const messages = this._store.value.byChannelId[this.channelId]?.items ?? [];
        const candidates = mentionParticipants(channel?.support_requester_id ? [] : this._members.items, messages);
        const viewer = this._authSel.value?.user_id;
        if (typeof viewer === 'string') candidates.delete(viewer);
        return candidates;
    }

    _filteredMembers() {
        if (!this._mentionQuery) return [];
        const q = this._mentionQuery.query.toLowerCase();
        const channelMemberIds = this._channelMemberIdSet();
        return [...this.mentionCandidates().values()]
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
        const slice = this._channels.state;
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
        if (e.isComposing) return;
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
            if (this._editMessageId() || this._replyMessage()) {
                e.stopPropagation();
                this._cancelMode();
            }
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

    private _pickDocument() {
        const channel = this._channels.items.find(c => c.channel_id === this.channelId);
        const {signal} = this._session;
        if (!channel || signal.aborted || this._editMessageId()) return;
        this._toolsOpen = false;
        this._emojiOpen = false;
        const support = supportIdentity(channel);
        const title = resolveChannelTitle(channel);
        if (!title) return;
        const copyDestination = support
            ? `${title} · ${this.t(support.requester ? 'support.private' : 'support.open_shared')}`
            : title;
        this.openModal(PlatformFilePickerModal, {
            copyDestination, destinationSignal: signal,
            uploadSpec: buildSyncMessageFileCreateSpecJson({channelId: this.channelId}),
            onSelect: (file: PickedFile) => {
                if (signal.aborted) return;
                const { file_id, original_name, content_type, file_size } = file;
                this._attachments = [...this._attachments, { file_id, original_name, content_type, file_size }];
                this._focusTextarea();
            },
        });
    }

    async _onPickFiles(e: Event) {
        const input = e.target;
        if (!(input instanceof HTMLInputElement)) throw new Error('sync-message-composer: file input required');
        const files = Array.from(input.files ?? []);
        input.value = '';
        await this._uploadFiles(files);
    }

    async _onPaste(e: ClipboardEvent) {
        const files = Array.from(e.clipboardData?.files ?? []);
        if (!files.length) return;
        e.preventDefault();
        await this._uploadFiles(files);
    }

    async _onDrop(e: DragEvent) {
        e.preventDefault();
        await this._uploadFiles(Array.from(e.dataTransfer?.files ?? []));
    }

    private async _uploadFiles(files: File[], durationMs?: number) {
        const {signal} = this._session;
        if (!this.channelId || signal.aborted || !files.length || this._editMessageId()) return;
        const spec = buildSyncMessageFileCreateSpecJson({channelId: this.channelId});
        this._uploadCount++;
        try {
            for (const file of files) {
                const result = await this._upload.run({file, spec, signal});
                if (signal.aborted) return;
                if (!isPlainRecord(result) || typeof result.file_id !== 'string' || !result.file_id) {
                    this._uploadFailed = true;
                    continue;
                }
                this._appendFile(file, result, durationMs);
            }
        } finally {
            if (!signal.aborted) this._uploadCount--;
        }
    }

    private _appendFile(file: File, result: Record<string, unknown>, durationMs?: number) {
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
        } else if (durationMs !== undefined) {
            entry.duration_ms = durationMs;
        }
        if (durationMs !== undefined) entry.voiceMessage = true;
        this._attachments = [...this._attachments, entry];
    }

    _removeAttachment(idx: number) {
        this._attachments = this._attachments.filter((_, i) => i !== idx);
    }

    private _releaseRecorder() {
        const recorder = this._mediaRecorder;
        this._mediaRecorder = null;
        this._recording = false;
        if (!recorder) return;
        recorder.onstop = recorder.ondataavailable = recorder.onerror = null;
        if (recorder.state !== 'inactive') recorder.stop();
        for (const track of recorder.stream.getTracks()) track.stop();
    }

    async _toggleRecording() {
        const {signal} = this._session;
        if (this.callId || signal.aborted || this._requestingMic || this._editMessageId()) return;
        if (this._mediaRecorder) {
            if (this._mediaRecorder.state !== 'inactive') this._mediaRecorder.stop();
            return;
        }
        if (!hasGetUserMediaApi()) {
            this.toast('composer.voice_insecure_context', {type: 'error'});
            return;
        }
        const type = pickVoiceMimeType();
        if (!type) {
            this.toast('composer.voice_unsupported', {type: 'error'});
            return;
        }
        this._requestingMic = true;
        let stream: MediaStream | undefined;
        try {
            stream = await navigator.mediaDevices.getUserMedia({audio: true});
            if (signal.aborted) return;
            const recorder = new MediaRecorder(stream, {mimeType: type});
            const chunks: Blob[] = [];
            const started = performance.now();
            recorder.ondataavailable = (event: BlobEvent) => {
                if (event.data.size) chunks.push(event.data);
            };
            recorder.onerror = () => {
                this._releaseRecorder();
                this.toast('composer.voice_failed', {type: 'error'});
            };
            recorder.onstop = () => {
                this._releaseRecorder();
                if (signal.aborted) return;
                if (!chunks.length) {
                    this.toast('composer.audio_empty', {type: 'error'});
                    return;
                }
                const duration = Math.max(1, Math.round(performance.now() - started));
                const ext = type.startsWith('audio/mp4') ? 'm4a' : type.startsWith('audio/ogg') ? 'ogg' : 'webm';
                const file = new File(chunks, `voice-${Date.now()}.${ext}`, {type});
                void this._uploadFiles([file], duration);
            };
            recorder.start();
            this._mediaRecorder = recorder;
            this._recording = true;
        } catch (error) {
            if (signal.aborted) return;
            const code = error instanceof DOMException ? error.name : '';
            const key = code === 'NotAllowedError' || code === 'SecurityError'
                ? 'composer.voice_permission_denied'
                : (code === 'NotFoundError' ? 'composer.voice_no_microphone' : 'composer.voice_failed');
            this.toast(key, {type: 'error'});
        } finally {
            if (!signal.aborted) this._requestingMic = false;
            if (stream && this._mediaRecorder?.stream !== stream) {
                for (const track of stream.getTracks()) track.stop();
            }
        }
    }

    private _target(id: string | null) {
        if (!id || this.callId) return null;
        return this._store.value.byChannelId[this.channelId]?.items.find(m =>
            m.message_id === id && (m.thread_id ?? '') === this.threadId) ?? null;
    }

    _replyMessage() {
        return this._target(this._store.value.replyToMessageId);
    }

    _editMessageId() {
        const id = this._store.value.editMessageId;
        return this._target(id) ? id : null;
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
        if (this._editMessageId()) this._store.setEditMode({messageId: null});
        else if (this._replyMessage()) this._store.setReplyMode({messageId: null});
    }

    async _send() {
        await this._submit();
    }

    async _submit(decision?: ReplyDecision) {
        if (decision && (!this.threadId || this.decisionAt !== decision.after_message_id
            || this.operatorAfter !== decision.after_message_id || this._sendOp.busy)) return;
        const text = this._draft.trim();
        const editId = this._editMessageId();
        if (!text && (editId || !this._attachments.length)) return;
        if (this._draft.length > SYNC_MESSAGE_TEXT_MAX_CHARS || !this.channelId || this._session.signal.aborted
            || this._uploadCount || this._requestingMic || this._recording || this._uploadFailed) return;

        const ids = extractMentionedUserIdsFromPlainText(text);
        const candidates = ids.length ? this.mentionCandidates() : null;
        const mentions = ids.filter(id => candidates?.has(id));
        const data = mentions.length ? {body: text, mentions} : {body: text};
        if (editId) {
            if (this._editOp.busy || editId !== this._activeEdit) return;
            const {signal} = this._session;
            const previous = this._target(editId)?.contents;
            if (!Array.isArray(previous) || !previous.every(isPlainRecord)) return;
            const first = previous.findIndex(block => block.type === 'text/plain');
            const edited = previous.map((block, index) => {
                if (index !== first) return block;
                const fields = isPlainRecord(block.data) ? {...block.data} : {};
                delete fields.mentions;
                return {...block, data: {...fields, ...data}};
            });
            if (first < 0) edited.push({type: 'text/plain', data, order: edited.length});
            const saved = await this._editOp.run({
                channel_id: this.channelId, message_id: editId, body: {contents: edited},
            });
            if (saved !== null && !signal.aborted && editId === this._editMessageId() && this._draft.trim() === text) {
                this._cancelMode();
            }
            return;
        }
        if (this._activeEdit) return;
        const contents: Record<string, unknown>[] = [];
        if (text.length > 0) {
            contents.push({ type: 'text/plain', data, order: 0 });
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
        const sending = sendOptimistic(this._store, this._sendOp, this.channelId, this._authSel.value, contents, {
            ...(this.threadId && {thread_id: this.threadId}),
            ...(decision && {reply_decision: decision}),
            ...(this.callId && {call_id: this.callId}),
            ...(reply && {parent_message_id: reply.message_id}),
        });
        this._draft = '';
        this._attachments = [];
        this._toolsOpen = false;
        this._emojiOpen = false;
        if (reply) this._store.setReplyMode({ messageId: null });
        await sending;
    }

    override render(): TemplateResult {
        const reply = this._replyMessage();
        const editing = this._editMessageId();
        const overLimit = this._draft.length > SYNC_MESSAGE_TEXT_MAX_CHARS;
        const memberSuggestions = this._filteredMembers();
        const channel = this._channels.items.find(row => row.channel_id === this.channelId);
        const placeholder = !editing && channel?.type === 'support'
            ? this.t(this.threadId ? 'support.reply_placeholder' : 'support.question_placeholder')
            : this.t('composer.placeholder');
        const service = this.supportService;
        const context = service && !editing && !this.callId && !this.threadId
            ? this.t('support.context', {service}) : '';
        const emojis = ['👍', '❤️', '😂', '🎉', '🔥', '👏', '😮', '😢', '🙏', '🤔', '💯', '🚀', '✨', '🌟', '💡', '✅', '⚡', '🎯'];
        return html`
            ${this.operatorAfter && !editing && !this._recording ? keyed(
                JSON.stringify([this._draftKey, this.platformLocale]),
                html`<sync-guide-picker .insert=${(link: string) => {
                    if (!this._draft.includes(link)) this._draft = this._draft ? `${this._draft}\n${link}` : link;
                    this._focusTextarea();
                }}></sync-guide-picker>`,
            ) : null}
            ${service && context && !this._draft.includes(context) ? html`
                <platform-button class="include-service" variant="ghost" @click=${() => {
                    this._draft = `${context}\n${this._draft}`;
                    this._focusTextarea();
                }}>${this.t('support.include_service', {service})}</platform-button>
            ` : nothing}
            ${reply ? html`
                <div class="mode-bar">
                    <span>${this.t('composer.reply_to', { name: resolveDisplayName(isPlainRecord(reply.sender) ? reply.sender : null) })}</span>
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
            ${this._uploadCount ? html`
                <div class="upload-feedback" role="status">
                    <platform-spinner size="xs"></platform-spinner>
                    <span>${this.t('composer.uploading')}</span>
                </div>` : nothing}
            ${this._uploadFailed ? html`
                <div class="upload-feedback" role="alert">
                    <span>${this.t('composer.upload_failed')}</span>
                    <button class="icon" aria-label=${this.t('close')} @click=${() => { this._uploadFailed = false; }}>
                        <platform-icon name="close" size="16"></platform-icon>
                    </button>
                </div>` : nothing}
            ${!editing && this._attachments.length > 0 ? html`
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
                            <button type="button" class="att"
                                title=${att.original_name}
                                aria-label=${`${this.t('composer.remove_attachment')} ${att.original_name}`}
                                @click=${() => this._removeAttachment(i)}>
                                <platform-icon name="paperclip" size="14"></platform-icon>
                                <span>${att.original_name}</span>
                                <platform-icon name="close" size="14"></platform-icon>
                            </button>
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
                <button class="icon" ?disabled=${!!editing} title=${this.t('composer.attach_photo_video')} @click=${() => this._clickPicker('photopick')}>
                    <platform-icon name="image" size="22"></platform-icon>
                </button>
                <button class="icon" ?disabled=${!!editing} title=${this.t('composer.attach_file')} @click=${() => this._clickPicker('filepick')}>
                    <platform-icon name="paperclip" size="22"></platform-icon>
                </button>
                <button class="icon" type="button" ?disabled=${!!editing || !channel}
                    title=${this.t('composer.office')} aria-label=${this.t('composer.office')} @click=${this._pickDocument}>
                    <platform-icon name="folder" size="22"></platform-icon>
                </button>
                <textarea
                    data-canon="composer"
                    rows="1"
                    .value=${this._draft}
                    @input=${this._onInput}
                    @keydown=${this._onKeyDown}
                    @paste=${this._onPaste}
                    aria-label=${placeholder}
                    placeholder=${placeholder}
                ></textarea>
                <span class="emoji-anchor">
                    ${this._emojiOpen ? html`
                        <div class="emoji-popup">
                            ${emojis.map((e) => html`
                                <button type="button" @click=${() => this._onInsertEmoji(e)}>${e}</button>
                            `)}
                        </div>
                    ` : ''}
                    <button class="icon" title=${this.t('composer.emoji_title')} @click=${() => { this._emojiOpen = !this._emojiOpen; }}>
                        <platform-icon name="smile" size="22"></platform-icon>
                    </button>
                </span>
                ${(() => {
                    const hasContent = this._draft.trim().length > 0 || (!editing && this._attachments.length > 0);
                    if (this._recording) {
                        return html`<button
                            class="send recording"
                            @click=${this._toggleRecording}
                            title=${this.t('composer.action_voice_stop')}
                            aria-label=${this.t('composer.action_voice_stop')}
                        ><platform-icon name="stop" size="20"></platform-icon></button>`;
                    }
                    if (hasContent || this.callId || editing || this._uploadCount || this._uploadFailed) {
                        const editBusy = editing !== null && this._editOp.busy;
                        const sendLabel = editBusy ? this.t('composer.edit_pending') : this.t('composer.action_send');
                        return html`<button
                            class="send"
                            @click=${this._send}
                            ?disabled=${!hasContent || overLimit || editBusy || !!this._uploadCount || this._uploadFailed || this._requestingMic}
                            aria-busy=${editBusy ? 'true' : 'false'}
                            title=${sendLabel}
                            aria-label=${sendLabel}
                        ><platform-icon name="send" size="20"></platform-icon></button>`;
                    }
                    return html`<button
                        class="send"
                        @click=${this._toggleRecording}
                        ?disabled=${this._requestingMic}
                        title=${this.t('composer.action_voice')}
                        aria-label=${this.t('composer.action_voice')}
                    ><platform-icon name="mic" size="20"></platform-icon></button>`;
                })()}
            </div>
            ${this.operatorAfter && !editing && !this._recording ? html`
                ${this.decisionAt && this.decisionAt !== this.operatorAfter ? html`
                    <div class="warn" role="status">${this.t('support.new_while_writing')}</div>
                    <platform-button variant="ghost" class="reviewed" @click=${() => {
                        if (this.operatorAfter) this.decisionAt = this.operatorAfter;
                        this.requestUpdate();
                    }}>${this.t('support.reviewed')}</platform-button>`
                : html`<div class="decisions">
                    ${(['wait','resolve'] as const).map(action => {
                        const disabled = (!this._draft.trim() && !this._attachments.length) || overLimit || this._sendOp.busy
                            || !!this._uploadCount || this._uploadFailed || this._requestingMic;
                        const label = this.t(action === 'resolve' ? 'support.send_resolve' : 'support.send_wait');
                        const after = this.operatorAfter;
                        return html`<platform-button class=${action} variant="ghost" ?disabled=${disabled}
                            title=${action === 'wait' ? this.t('support.wait_hint') : label}
                            @click=${() => after && this._submit({action, after_message_id: after})}>${label}</platform-button>`;
                    })}
                </div>`}` : null}
            ${overLimit ? html`<div class="warn">${this.t('composer.over_limit', { max: SYNC_MESSAGE_TEXT_MAX_CHARS })}</div>` : ''}
        `;
    }
}

customElements.define('sync-message-composer', SyncMessageComposer);
