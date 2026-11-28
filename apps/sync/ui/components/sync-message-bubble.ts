/**
 * sync-message-bubble — пузырь сообщения с полным набором функций.
 *
 * Поддерживаемые типы content:
 *   text/plain, code/block, file/image, mock/image, file/document,
 *   file/audio, file/video, call/boundary, call/transcript, git/reference,
 *   custom_tool_response.
 *
 * Группировка по отправителю (атрибут data-position: first|middle|last|single)
 * определяется родителем (sync-message-list). Аватар и имя показываются
 * только в position='first'|'single' и только для чужих сообщений.
 *
 * Контекстное меню: правая кнопка / long-press 450ms на touch — action
 * `showContextMenu` slice'а `sync/messages_store`. Сама модалка — отдельный
 * компонент `<sync-message-context-menu>`.
 *
 * Режим выделения: chat_ui.selectionMode=true → показ чекбокса, клик
 * переключает выделение через chat_ui.toggleMessageSelection.
 *
 * Подсветка (flash): syncMessagesStore.flashMessageId/flashSeq → анимация подсветки.
 * Удаление: chat_ui.deletingMessageIds — ожидание, сообщение остаётся видимым;
 * chat_ui.deleteErrors — текст отказа под пузырём.
 */

import type { SyncChannelsSlice, SyncMessagesStoreSlice } from '../events/sync.types.js';
import type { SelectController } from '@platform/lib/events/select-controller.js';
import type { OpController, ControllerFor } from '@platform/lib/base/use-resource.js';
import { html, css } from 'lit';
import type {CSSResultGroup, PropertyDeclarations, PropertyValues, TemplateResult} from 'lit';
import { PlatformElement } from '@platform/lib/platform-element/index.js';
import '@platform/lib/components/platform-icon.js';
import '@platform/lib/components/platform-user-chip.js';
import '@platform/lib/components/platform-audio-message-player.js';
import { parseMentionsToSegments } from '../_helpers/sync-mention-text.js';
import { resolveAvatarImageSrc } from '@platform/lib/utils/placeholder-avatar.js';
import { formatFileSize } from '@platform/lib/utils/format-file-size.js';
import { resolveFileIconKey } from '@platform/lib/utils/file-icons.js';
import {
    buildPlatformFileDownloadUrl,
    platformFileImageVariantUrl,
} from '@platform/lib/utils/platform-files-url.js';
import { initialsFromName, syncAvatarHueVar } from '../_helpers/sync-hue.js';
import { isSpeechOriginText, messageHasSpeechOriginText } from '../_helpers/sync-speech-origin.js';
import { guestDisplayNameFromSenderId, isGuestSenderId } from '../_helpers/sync-guest-sender.js';
import { isPlainRecord } from '@platform/lib/events/payload.js';

const LONG_PRESS_MS = 450;

const EMOJI_QUICK = ['👍','👎','❤️', '😂', '🔥', '🎉', '👏'];

function isMessagesStore(value: unknown): value is SyncMessagesStoreSlice {
    return isPlainRecord(value) && isPlainRecord(value.byChannelId);
}

function isChannelsSlice(value: unknown): value is SyncChannelsSlice {
    return isPlainRecord(value) && Array.isArray(value.items);
}

/** API хранит плоский список { user_id, emoji, created_at }; для UI — одна пилюля на emoji. */
function _reactionsGroupedByEmoji(raw: unknown) {
    if (!Array.isArray(raw)) return [];
    const map = new Map();
    for (const r of raw) {
        if (!r || typeof r !== 'object') continue;
        const emoji = typeof r.emoji === 'string' ? r.emoji : '';
        if (emoji === '') continue;
        const uid = typeof r.user_id === 'string' ? r.user_id : '';
        let userIds = map.get(emoji);
        if (!userIds) {
            userIds = [];
            map.set(emoji, userIds);
        }
        if (uid !== '' && !userIds.includes(uid)) userIds.push(uid);
    }
    return [...map.entries()].map(([emoji, user_ids]) => ({ emoji, user_ids }));
}

function contentRecord(content: Record<string, unknown>): Record<string, unknown> | null {
    return isPlainRecord(content.data) ? content.data : null;
}

function messageSender(message: Record<string, unknown> | null): Record<string, unknown> | null {
    if (message === null) {
        return null;
    }
    return isPlainRecord(message.sender) ? message.sender : null;
}


export class SyncMessageBubble extends PlatformElement {
    static i18nNamespace = 'sync';

    static override properties: PropertyDeclarations = {
        message: { type: Object },
        myUserId: { type: String, attribute: 'my-user-id' },
        channelType: { type: String, attribute: 'channel-type' },
        position: { type: String, reflect: true, attribute: 'data-position' },
        members: { type: Array },
        _senderAvatarFailed: { state: true },
    };
    declare message: Record<string, unknown> | null;
    declare myUserId: string;
    declare channelType: string;
    declare position: string;
    declare members: Record<string, unknown>[];
    declare _senderAvatarFailed: boolean;

    static override styles: CSSResultGroup = css`
        :host {
            display: block;
            box-sizing: border-box;
            width: 100%;
            height: auto;
            flex: 0 0 auto;
            margin: 1px 0;
            min-width: 0;
            transition: opacity 200ms ease, transform 200ms ease;
        }
        :host([data-position="first"]) { margin-top: var(--space-2); }
        :host([data-position="single"]) { margin-top: var(--space-2); }
        :host([data-deleting]) .bubble { opacity: 0.78; }
        .row {
            display: flex;
            flex-direction: row;
            justify-content: flex-start;
            gap: var(--space-2);
            align-items: flex-end;
            width: 100%;
            min-width: 0;
        }
        @media (max-width: 767px) {
            .row,
            .row * {
                -webkit-user-select: none;
                user-select: none;
                -webkit-touch-callout: none;
            }
        }
        :host([data-own]) .row { justify-content: flex-end; }
        .row.row-call-boundary {
            box-sizing: border-box;
            width: 100%;
            max-width: 100%;
            display: block;
            text-align: center;
        }
        .row.row-call-boundary > .call-boundary {
            text-align: start;
        }
        :host([data-only-call-boundary]) {
            display: block;
            width: 100%;
            max-width: 100%;
            box-sizing: border-box;
        }
        .avatar-slot {
            width: 32px;
            flex-shrink: 0;
            display: flex;
            justify-content: center;
            align-items: flex-end;
        }
        .avatar {
            width: 32px;
            height: 32px;
            border-radius: 50%;
            display: inline-flex;
            align-items: center;
            justify-content: center;
            font-weight: 600;
            font-size: var(--text-xs);
            cursor: pointer;
        }
        .avatar.pastel-initials {
            --sync-avatar-h: 0;
            background: hsl(var(--sync-avatar-h), var(--sync-pastel-avatar-s-bg), var(--sync-pastel-avatar-l-bg));
            color: hsl(var(--sync-avatar-h), var(--sync-pastel-avatar-s-fg), var(--sync-pastel-avatar-l-fg));
        }
        .avatar.guest {
            background: var(--accent-subtle);
            color: var(--accent);
            cursor: default;
        }
        .avatar.guest platform-icon {
            flex-shrink: 0;
            line-height: 0;
        }
        .avatar img {
            width: 100%;
            height: 100%;
            object-fit: cover;
            border-radius: 50%;
        }
        :host([data-own]) .avatar-slot { display: none; }
        :host(:not([data-show-avatar])) .avatar-slot .avatar { visibility: hidden; }
        .check {
            display: none;
            margin-right: var(--space-1);
        }
        :host([data-selection]) .check {
            display: inline-flex;
            align-items: center;
        }
        .check input {
            width: 16px;
            height: 16px;
            cursor: pointer;
        }
        .bubble {
            background: var(--glass-solid-subtle);
            border: 1px solid var(--glass-border-subtle);
            border-radius: var(--radius-2xl);
            padding: 6px var(--space-3) 4px;
            display: flex;
            flex-direction: column;
            align-items: flex-start;
            box-sizing: border-box;
            flex: 0 1 auto;
            width: fit-content;
            max-width: 100%;
            min-width: 0;
            height: auto;
            position: relative;
            overflow: visible;
            color: var(--text-primary);
            box-shadow: 0 1px 2px var(--glass-shadow-subtle);
            transition: background var(--motion-duration-micro);
        }
        :host([data-own]) .bubble {
            background: var(--accent);
            color: var(--text-inverse);
            border-color: transparent;
            box-shadow: 0 2px 8px var(--accent-subtle);
        }
        :host(:not([data-own])) .bubble { border-bottom-left-radius: 6px; }
        :host([data-own]) .bubble { border-bottom-right-radius: 6px; }
        :host(:not([data-own])[data-position="middle"]) .bubble,
        :host(:not([data-own])[data-position="first"]) .bubble {
            border-bottom-left-radius: 6px;
        }
        :host([data-own][data-position="middle"]) .bubble,
        :host([data-own][data-position="first"]) .bubble {
            border-bottom-right-radius: 6px;
        }
        :host([data-flash]) .bubble {
            box-shadow: 0 0 0 3px var(--accent), 0 0 22px var(--accent);
            animation: flash-ring 1.4s ease-out;
        }
        @keyframes flash-ring {
            0% { box-shadow: 0 0 0 3px var(--accent), 0 0 22px var(--accent); }
            100% { box-shadow: 0 0 0 0 transparent; }
        }
        .sender {
            font-size: 11px;
            font-weight: 700;
            letter-spacing: 0.01em;
            margin-bottom: var(--space-1);
            color: var(--text-secondary);
            cursor: pointer;
            max-width: 100%;
            overflow-wrap: anywhere;
            white-space: normal;
        }
        .sender.guest {
            cursor: default;
        }
        :host([data-own]) .sender { display: none; }
        .reply-quote {
            border-left: 3px solid var(--accent);
            padding: 6px var(--space-3);
            margin-bottom: var(--space-2);
            background: color-mix(in srgb, var(--glass-solid-subtle) 82%, var(--sync-reply-quote-bg-mix));
            border-radius: var(--radius-sm);
            font-size: var(--text-xs);
            color: var(--text-secondary);
            cursor: pointer;
        }
        :host([data-own]) .reply-quote {
            background: color-mix(in srgb, var(--text-on-accent) 24%, transparent);
            color: var(--text-on-accent);
        }
        .reply-quote .who { font-weight: 600; }
        .forwarded {
            display: flex;
            align-items: flex-start;
            gap: 6px;
            max-width: 100%;
            min-width: 0;
            box-sizing: border-box;
            font-size: var(--text-xs);
            color: var(--text-secondary);
            margin-bottom: var(--space-1);
        }
        .forwarded platform-icon {
            flex-shrink: 0;
            margin-top: 2px;
        }
        .forwarded-label {
            flex: 1;
            min-width: 0;
            overflow-wrap: anywhere;
            word-break: break-word;
            line-height: 1.35;
        }
        :host([data-own]) .forwarded { color: var(--text-on-accent); }
        .body {
            white-space: normal;
            word-break: break-word;
            overflow-wrap: anywhere;
            max-width: 100%;
            font-size: var(--text-base);
            line-height: 1.45;
        }
        .body-text {
            white-space: pre-wrap;
            word-break: break-word;
            overflow-wrap: anywhere;
        }
        .body--speech {
            display: flex;
            flex-direction: column;
            gap: 4px;
        }
        .speech-origin {
            display: inline-flex;
            flex-direction: row;
            align-items: center;
            gap: 4px;
            font-size: var(--text-xs);
            line-height: 1;
            white-space: nowrap;
            opacity: 0.72;
        }
        .speech-origin platform-icon {
            flex: none;
            width: 12px;
            height: 12px;
            line-height: 0;
        }
        .tail-row {
            display: flex;
            flex-direction: row;
            align-items: center;
            gap: var(--space-2);
            align-self: flex-end;
            min-width: 0;
            margin-top: 2px;
            justify-content: flex-end;
            flex-wrap: wrap;
        }
        .tail-row--meta-only {
            justify-content: flex-end;
        }
        .tail-row .meta {
            margin-top: 0;
        }
        .body a { color: inherit; text-decoration: underline; }
        .mention {
            background: color-mix(in srgb, var(--accent) 18%, transparent);
            color: var(--accent);
            padding: 0 2px;
            border-radius: 3px;
            cursor: pointer;
        }
        :host([data-own]) .mention {
            background: color-mix(in srgb, var(--text-on-accent) 22%, transparent);
            color: white;
        }
        pre {
            background: var(--bg-secondary);
            color: var(--text-primary);
            padding: var(--space-2);
            border-radius: var(--radius-sm);
            font-family: var(--font-mono);
            font-size: var(--text-xs);
            overflow-x: auto;
            margin: 0;
        }
        .meta {
            display: inline-flex;
            align-items: center;
            gap: 4px;
            justify-content: flex-end;
            font-size: 11px;
            line-height: 1.2;
            color: var(--text-tertiary);
            margin-top: 2px;
            opacity: 0.88;
            white-space: normal;
        }
        :host([data-own]) .meta {
            color: var(--text-on-accent);
            opacity: 0.95;
        }
        .bubble-stack {
            display: flex;
            flex-direction: column;
            align-items: flex-start;
            width: fit-content;
            max-width: min(70%, 36rem);
            min-width: 0;
        }
        :host([data-own]) .bubble-stack { align-items: flex-end; }
        .delivery {
            display: flex;
            flex-direction: column;
            align-items: flex-end;
            gap: 2px;
            margin-top: 4px;
            max-width: 100%;
            font-size: var(--text-xs);
            line-height: 1.35;
        }
        .delivery-pending {
            color: var(--text-tertiary);
        }
        .delivery-failed {
            color: var(--error);
        }
        .delivery-retry {
            align-self: flex-end;
            margin: 0;
            padding: 0;
            border: none;
            background: transparent;
            color: var(--error);
            font: inherit;
            font-weight: 600;
            cursor: pointer;
            text-decoration: underline;
            text-underline-offset: 2px;
        }
        .delivery-retry:focus-visible {
            outline: 2px solid var(--error);
            outline-offset: 2px;
        }
        .delete-status,
        .delete-error {
            margin-top: 4px;
            max-width: 100%;
            font-size: var(--text-xs);
            line-height: 1.35;
        }
        .delete-status { color: var(--text-tertiary); }
        .delete-error { color: var(--error); }
        .reaction-pending {
            display: inline-flex;
            align-items: center;
            gap: 6px;
            margin-top: 4px;
            color: var(--text-tertiary);
            font-size: var(--text-xs);
            line-height: 1.35;
        }
        .reaction-pending-emoji {
            display: inline-flex;
            align-items: center;
            padding: 2px 6px;
            border-radius: 12px;
            border: 1px dashed var(--accent);
            color: var(--text-primary);
        }
        .reaction-error {
            margin-top: 4px;
            max-width: 100%;
            color: var(--error);
            font-size: var(--text-xs);
            line-height: 1.35;
        }
        .reactions {
            display: flex;
            flex-wrap: wrap;
            gap: var(--space-1);
        }
        .reaction {
            display: inline-flex;
            align-items: center;
            gap: 2px;
            padding: 2px 6px;
            border-radius: 12px;
            background: var(--glass-tint-medium);
            color: var(--text-primary);
            cursor: pointer;
            font-size: var(--text-xs);
            border: 1px solid transparent;
        }
        :host([data-own]) .reaction { background: color-mix(in srgb, var(--text-on-accent) 20%, transparent); color: white; }
        .reaction.mine { border-color: var(--accent); }
        .file {
            display: grid;
            grid-template-columns: 32px minmax(0, 1fr) 34px;
            align-items: center;
            gap: 10px;
            box-sizing: border-box;
            width: min(100%, 520px);
            min-width: min(260px, 100%);
            padding: 10px 12px;
            background: color-mix(in srgb, var(--glass-tint-medium) 84%, transparent);
            border: 1px solid var(--glass-border-subtle);
            border-radius: var(--radius-lg);
            cursor: pointer;
            transition: background var(--motion-duration-micro), border-color var(--motion-duration-micro), transform var(--motion-duration-micro);
        }
        .body + .file,
        .file + .file {
            margin-top: 8px;
        }
        .file:hover {
            background: color-mix(in srgb, var(--glass-tint-medium) 94%, var(--accent-subtle));
            border-color: color-mix(in srgb, var(--glass-border-subtle) 64%, var(--accent));
        }
        .file:active {
            transform: translateY(1px);
        }
        .file:focus-visible {
            outline: 2px solid var(--accent);
            outline-offset: 2px;
        }
        .file platform-icon[file-icon] {
            width: 32px;
            height: 32px;
            justify-self: center;
        }
        :host([data-own]) .file {
            background: color-mix(in srgb, var(--text-on-accent) 16%, transparent);
            border-color: color-mix(in srgb, var(--text-on-accent) 16%, transparent);
        }
        :host([data-own]) .file:hover {
            background: color-mix(in srgb, var(--text-on-accent) 22%, transparent);
            border-color: color-mix(in srgb, var(--text-on-accent) 28%, transparent);
        }
        .file-info { flex: 1; min-width: 0; }
        .file-name {
            font-size: var(--text-sm);
            font-weight: 650;
            line-height: 1.25;
            white-space: nowrap;
            overflow: hidden;
            text-overflow: ellipsis;
        }
        .file-size {
            font-size: var(--text-xs);
            color: var(--text-secondary);
            margin-top: 2px;
        }
        :host([data-own]) .file-size { color: var(--text-on-accent); }
        .file a {
            width: 34px;
            height: 34px;
            display: inline-flex;
            align-items: center;
            justify-content: center;
            border-radius: 999px;
            color: inherit;
            opacity: 0.74;
            text-decoration: none;
            transition: background var(--motion-duration-micro), opacity var(--motion-duration-micro);
        }
        .file a:hover {
            background: color-mix(in srgb, var(--text-primary) 8%, transparent);
            opacity: 1;
        }
        :host([data-own]) .file a:hover {
            background: color-mix(in srgb, var(--text-on-accent) 18%, transparent);
        }
        .audio-attachment {
            display: block;
            align-self: flex-start;
            width: min(360px, 100%);
            max-width: 100%;
            min-width: 0;
            margin: 0;
            padding: 0;
            box-sizing: border-box;
        }
        .image-wrap {
            margin: -2px 0;
            max-width: 100%;
        }
        .image-wrap img {
            width: auto;
            height: auto;
            max-width: min(320px, 100%);
            max-height: 360px;
            border-radius: var(--radius-lg);
            display: block;
            cursor: zoom-in;
            box-shadow: 0 1px 3px var(--glass-shadow-subtle);
            transition: opacity var(--motion-duration-micro);
        }
        .image-wrap img:hover { opacity: 0.95; }
        .video-attachment {
            display: inline-block;
            max-width: 320px;
            vertical-align: top;
        }
        .video-wrap {
            position: relative;
            display: block;
            border-radius: var(--radius-lg);
            overflow: hidden;
            background: var(--sync-call-tile);
        }
        .video-wrap video {
            max-width: 320px;
            width: 100%;
            vertical-align: bottom;
            border-radius: var(--radius-lg);
            background: black;
            display: block;
        }
        .video-overlay-actions {
            position: absolute;
            top: var(--space-2);
            left: var(--space-2);
            z-index: 2;
            display: inline-flex;
            align-items: center;
            gap: 6px;
            pointer-events: auto;
        }
        .video-action {
            box-sizing: border-box;
            width: 32px;
            height: 32px;
            padding: 0;
            border: none;
            border-radius: var(--radius-md);
            background: color-mix(in srgb, var(--sync-call-tile) 52%, transparent);
            color: var(--text-primary);
            cursor: pointer;
            display: inline-flex;
            align-items: center;
            justify-content: center;
            text-decoration: none;
            backdrop-filter: blur(6px);
            -webkit-backdrop-filter: blur(6px);
            transition: background var(--motion-duration-micro);
        }
        .video-action:hover:not([disabled]) {
            background: color-mix(in srgb, var(--sync-call-tile) 68%, transparent);
        }
        .video-action[disabled] {
            opacity: 0.75;
            cursor: default;
        }
        .video-action-a {
            font-size: var(--text-sm);
            font-weight: 800;
            line-height: 1;
            letter-spacing: -0.02em;
        }
        .video-action platform-icon {
            color: var(--text-primary);
        }
        .call-boundary {
            display: inline-flex;
            flex-wrap: wrap;
            align-items: center;
            justify-content: center;
            gap: var(--space-2);
            font-size: var(--text-xs);
            color: var(--text-secondary);
            padding: var(--space-1) var(--space-3);
            background: var(--glass-tint-medium);
            border-radius: 999px;
            max-width: 100%;
        }
        .call-join-btn {
            padding: 2px 10px;
            background: var(--accent);
            color: white;
            border: none;
            border-radius: 999px;
            cursor: pointer;
            font-size: var(--text-xs);
        }
        .transcript {
            display: flex;
            flex-direction: column;
            gap: var(--space-1);
            font-size: var(--text-xs);
            margin-top: var(--space-1);
        }
        .transcript .turn {
            display: grid;
            grid-template-columns: 24px 1fr;
            gap: var(--space-1);
        }
        .transcribe-btn {
            background: transparent;
            border: 1px solid var(--glass-border-medium);
            color: var(--text-primary);
            padding: 2px 8px;
            border-radius: var(--radius-sm);
            cursor: pointer;
            font-size: var(--text-xs);
        }
        :host([data-own]) .bubble .transcribe-btn {
            color: var(--text-inverse);
            border-color: color-mix(in srgb, var(--text-on-accent) 60%, transparent);
        }
        .call-boundary .transcribe-call-a-btn {
            box-sizing: border-box;
            min-width: 28px;
            min-height: 28px;
            padding: 2px 6px;
            display: inline-flex;
            align-items: center;
            justify-content: center;
        }
        .call-boundary .transcribe-a-glyph {
            font-size: var(--text-sm);
            font-weight: 800;
            line-height: 1;
            letter-spacing: -0.02em;
            color: var(--text-primary);
        }
        .quick-reactions {
            display: none;
            position: absolute;
            top: -28px;
            right: 8px;
            left: auto;
            margin: 0;
            box-sizing: border-box;
            width: max-content;
            max-width: calc(100dvw - var(--platform-safe-left) - var(--platform-safe-right) - 16px);
            flex-wrap: nowrap;
            align-items: center;
            background: var(--glass-solid-strong);
            border: 1px solid var(--glass-border-medium);
            border-radius: 999px;
            padding: 2px 6px;
            gap: 2px;
            box-shadow: 0 4px 12px var(--glass-shadow-medium);
            z-index: 10;
            pointer-events: none;
        }
        .bubble:hover .quick-reactions {
            display: inline-flex;
            pointer-events: auto;
        }
        .quick-reactions span {
            cursor: pointer;
            font-size: 16px;
            line-height: 1;
            padding: 2px;
            border-radius: 50%;
            flex-shrink: 0;
            transition: transform 100ms ease;
        }
        .quick-reactions span:hover { transform: scale(1.25); background: var(--glass-tint-medium); }
    `;
    private _store: ControllerFor<'sync/messages_store'>;
    private _react: OpController;
    private _transcribeAudio: OpController;
    private _transcribeVideo: OpController;
    private _transcribeCall: OpController;
    private _callAccept: OpController;
    private _chatUi: ControllerFor<'sync/chat_ui'>;
    private _messagesStoreSel: SelectController<SyncMessagesStoreSlice | undefined>;
    private _channelsSel: SelectController<SyncChannelsSlice | undefined>;
    private _longPressTimer: number | null;
    private _captureSelectStartMobile: (e: Event) => void;
    private _longPressTriggered: boolean;
    private _senderAvatarSig: string;

    constructor() {
        super();
        this.message = null;
        this.myUserId = '';
        this.channelType = '';
        this.position = 'single';
        this.members = [];
        this._store = this.useSlice('sync/messages_store');
        this._react = this.useOp('sync/messages_react');
        this._transcribeAudio = this.useOp('sync/messages_transcribe_audio');
        this._transcribeVideo = this.useOp('sync/messages_transcribe_video');
        this._transcribeCall = this.useOp('sync/messages_transcribe_call');
        this._callAccept = this.useOp('sync/calls_accept');
        this._chatUi = this.useSlice('sync/chat_ui');
        this._messagesStoreSel = this.select((s) => {
            const store = s.syncMessagesStore;
            return isMessagesStore(store) ? store : undefined;
        });
        this._channelsSel = this.select((s) => {
            const channels = s.syncChannels;
            return isChannelsSlice(channels) ? channels : undefined;
        });
        this._longPressTimer = null;
        this._longPressTriggered = false;
        this._senderAvatarFailed = false;
        this._senderAvatarSig = '';
        this._captureSelectStartMobile = (e: Event) => {
            if (!window.matchMedia || !window.matchMedia('(max-width: 767px)').matches) return;
            e.preventDefault();
        };
    }

    override connectedCallback(): void {
        super.connectedCallback();
        const sr = this.shadowRoot;
        if (sr) {
            sr.addEventListener('selectstart', this._captureSelectStartMobile, true);
        }
    }

    override disconnectedCallback(): void {
        const sr = this.shadowRoot;
        if (sr) {
            sr.removeEventListener('selectstart', this._captureSelectStartMobile, true);
        }
        super.disconnectedCallback();
    }

    override updated(changed: PropertyValues<this>): void {
        super.updated?.(changed);
        if (changed.has('message') || changed.has('myUserId')) {
            const sender = messageSender(this.message);
            const own = sender !== null && sender.user_id === this.myUserId;
            this.toggleAttribute('data-own', own);
            const onlyCallBoundary = this._isCallBoundaryOnlyRow(
                this.message && this.message.contents,
            );
            this.toggleAttribute('data-only-call-boundary', onlyCallBoundary);
            const showAvatar = !own && (this.position === 'first' || this.position === 'single');
            this.toggleAttribute('data-show-avatar', showAvatar);
            if (sender !== null && typeof sender.user_id === 'string') {
                const au = typeof sender.avatar_url === 'string' ? sender.avatar_url : '';
                const sig = `${sender.user_id}|${au}`;
                if (this._senderAvatarSig !== sig) {
                    this._senderAvatarSig = sig;
                    this._senderAvatarFailed = false;
                }
            }
        }
        const slice = this._chatUi.value;
        const selectionMode = !!(slice && slice.selectionMode === true);
        this.toggleAttribute('data-selection', selectionMode);
        const messageId = this.message && this.message.message_id;
        const flashId = this._messagesStoreSel.value && this._messagesStoreSel.value.flashMessageId;
        this.toggleAttribute('data-flash', !!(messageId && flashId === messageId));
        const deleting = !!(slice && Array.isArray(slice.deletingMessageIds)
            && messageId && slice.deletingMessageIds.includes(messageId));
        this.toggleAttribute('data-deleting', deleting);
    }

    _onPointerDown(e: PointerEvent) {
        if (e.pointerType !== 'touch') return;
        this._clearTextSelection();
        this._longPressTriggered = false;
        this._longPressTimer = window.setTimeout(() => {
            this._longPressTriggered = true;
            this._clearTextSelection();
            this._showContextMenu(e.clientX, e.clientY);
        }, LONG_PRESS_MS);
    }

    _onPointerUp() {
        if (this._longPressTimer !== null) {
            window.clearTimeout(this._longPressTimer);
            this._longPressTimer = null;
        }
    }

    _onContextMenu(e: MouseEvent) {
        e.preventDefault();
        this._showContextMenu(e.clientX, e.clientY);
    }

    _showContextMenu(x: number, y: number) {
        const messageId = this.message && this.message.message_id;
        if (typeof messageId !== 'string') return;
        const channelId = this.message && typeof this.message.channel_id === 'string'
            ? this.message.channel_id
            : '';
        if (channelId === '') return;
        this._store.showContextMenu({
            messageId,
            channelId,
            x: typeof x === 'number' ? x : 0,
            y: typeof y === 'number' ? y : 0,
        });
    }

    _clearTextSelection() {
        const sel = typeof window !== 'undefined' ? window.getSelection() : null;
        if (sel && typeof sel.removeAllRanges === 'function') {
            sel.removeAllRanges();
        }
    }

    _onBubbleClick(e: Event) {
        if (this._longPressTriggered) {
            this._longPressTriggered = false;
            e.preventDefault();
            e.stopPropagation();
            return;
        }
        const slice = this._chatUi.value;
        if (!(slice && slice.selectionMode === true)) return;
        const messageId = this.message && this.message.message_id;
        if (typeof messageId !== 'string') return;
        this._chatUi.toggleMessageSelection({ messageId });
    }

    _onReplyQuoteClick() {
        const parent = this.message && this.message.parent_message_id;
        if (typeof parent !== 'string' || parent === '') return;
        this.emit('jump-to-message', { messageId: parent });
    }

    _onSenderAvatarError(e: Event) {
        e.stopPropagation();
        this._senderAvatarFailed = true;
    }

    _onSenderClick() {
        const sender = messageSender(this.message);
        const senderId = sender !== null && typeof sender.user_id === 'string' ? sender.user_id : '';
        if (typeof senderId !== 'string' || senderId === '') return;
        if (isGuestSenderId(senderId)) return;
        this.openModal('platform.user_info', { userId: senderId });
    }

    _onMentionClick(userId: string) {
        if (typeof userId !== 'string' || userId === '') return;
        this.openModal('platform.user_info', { userId });
    }

    private async _onReaction(emoji: string) {
        if (!this.message || typeof emoji !== 'string' || emoji === '') return;
        const channelId = this.message.channel_id;
        const messageId = this.message.message_id;
        if (typeof channelId !== 'string' || channelId === '' || typeof messageId !== 'string' || messageId === '') {
            throw new Error('sync bubble: reaction target required');
        }
        this._chatUi.startReaction({ messageId, emoji });
        const saved = await this._react.run({
            channel_id: channelId,
            message_id: messageId,
            emoji,
        });
        if (saved !== null) {
            this._chatUi.finishReaction({ messageId });
            return;
        }
        const error = this._react.error;
        if (error === null || error === '') {
            throw new Error('sync bubble: reaction failure message required');
        }
        this._chatUi.failReaction({ messageId, message: error });
    }

    _onTranscribeAudio() {
        if (!this.message) return;
        this._transcribeAudio.run({
            channel_id: this.message.channel_id,
            message_id: this.message.message_id,
        });
    }

    _onTranscribeVideo() {
        if (!this.message) return;
        this._transcribeVideo.run({
            channel_id: this.message.channel_id,
            message_id: this.message.message_id,
        });
    }

    _onTranscribeCall(callId: string) {
        if (typeof callId !== 'string' || callId === '') return;
        if (!this.message || typeof this.message.channel_id !== 'string') return;
        this._transcribeCall.run({
            channel_id: this.message.channel_id,
            call_id: callId,
        });
    }

    _onJoinCall(callId: string) {
        if (typeof callId !== 'string' || callId === '') return;
        this._callAccept.run({ call_id: callId });
    }

    _reactionsNonEmpty() {
        const raw = this.message && Array.isArray(this.message.reactions) ? this.message.reactions : [];
        return _reactionsGroupedByEmoji(raw).length > 0;
    }

    _renderTailRow() {
        const hasReactions = this._reactionsNonEmpty();
        if (!hasReactions) {
            return html`<div class="tail-row tail-row--meta-only">${this._renderMeta()}</div>`;
        }
        return html`
            <div class="tail-row">
                ${this._renderReactions()}
                ${this._renderMeta()}
            </div>
        `;
    }

    _renderText(content: Record<string, unknown>) {
        const data = contentRecord(content);
        const text = data && (typeof data.body === 'string' ? data.body : (typeof data.text === 'string' ? data.text : ''));
        if (typeof text !== 'string' || text === '') return '';
        const segments = parseMentionsToSegments(text, this.members);
        const speechOrigin = isSpeechOriginText(content);
        const bodyClass = speechOrigin ? 'body body--speech' : 'body';
        const textNodes = segments.map((s) => s.kind === 'mention'
            ? html`<span class="mention" @click=${(e: Event) => {
                        e.stopPropagation(); this._onMentionClick(typeof s.userId === 'string' ? s.userId : ''); }}>${s.value}</span>`
            : s.value);
        if (speechOrigin) {
            return html`<div class=${bodyClass}><span class="speech-origin"><platform-icon name="mic" size="12"></platform-icon><span>${this.t('bubble.speech_origin')}</span></span><span class="body-text">${textNodes}</span></div>`;
        }
        return html`<div class=${bodyClass}><span class="body-text">${textNodes}</span></div>`;
    }

    _renderCodeBlock(content: Record<string, unknown>) {
        const data = contentRecord(content);
        const code = data && typeof data.code === 'string' ? data.code : '';
        const lang = data && typeof data.language === 'string' ? data.language : '';
        if (code === '') return '';
        return html`<pre><code data-lang=${lang}>${code}</code></pre>`;
    }

    _renderImage(content: Record<string, unknown>) {
        const data = contentRecord(content);
        if (!data) return '';
        let url = '';
        if (typeof data.url === 'string' && data.url !== '') url = data.url;
        else if (typeof data.file_id === 'string') url = buildPlatformFileDownloadUrl(data.file_id);
        if (url === '') return '';
        const alt = (typeof data.alt_text === 'string' && data.alt_text !== '')
            ? data.alt_text
            : (typeof data.original_name === 'string' ? data.original_name : '');
        // В пузыре — вариант md (480px contain WebP), по клику открываем оригинал.
        const previewUrl = platformFileImageVariantUrl(url, 'md');
        return html`<div class="image-wrap"><img src=${previewUrl} alt=${alt} loading="lazy" @click=${() => window.open(url, '_blank')} /></div>`;
    }

    _openFileData(data: Record<string, unknown> | null, url: string, source: string) {
        if (!data || typeof data.file_id !== 'string' || data.file_id.length === 0) return;
        this.openFile({
            file_id: data.file_id,
            original_name: typeof data.original_name === 'string' ? data.original_name : (typeof data.name === 'string' ? data.name : ''),
            content_type: typeof data.content_type === 'string' ? data.content_type : (typeof data.mime_type === 'string' ? data.mime_type : ''),
            file_size: typeof data.file_size === 'number' ? data.file_size : null,
            url,
        }, { source });
    }

    _onFileOpenKeydown(event: KeyboardEvent, data: Record<string, unknown> | null, url: string) {
        if (event.key !== 'Enter' && event.key !== ' ') return;
        event.preventDefault();
        this._openFileData(data, url, 'sync_message_file_keyboard');
    }

    _renderFile(content: Record<string, unknown>) {
        const data = contentRecord(content);
        const fileId = data ? data.file_id : null;
        if (typeof fileId !== 'string') return '';
        let name = '';
        if (data && typeof data.original_name === 'string' && data.original_name !== '') name = data.original_name;
        else if (data && typeof data.name === 'string' && data.name !== '') name = data.name;
        else name = this.t('bubble.file_fallback');
        const url =
            (data && typeof data.url === 'string' && data.url !== '')
                ? data.url
                : buildPlatformFileDownloadUrl(fileId);
        const size = data && typeof data.file_size === 'number'
            ? formatFileSize(data.file_size)
            : '';
        const mimeType = data && typeof data.content_type === 'string'
            ? data.content_type
            : (data && typeof data.mime_type === 'string' ? data.mime_type : '');
        const iconKey = resolveFileIconKey(name, mimeType);
        return html`
            <div
                class="file"
                role="button"
                tabindex="0"
                @click=${() => this._openFileData(data, url, 'sync_message_file')}
                @keydown=${(event: KeyboardEvent) => this._onFileOpenKeydown(event, data, url)}
            >
                <platform-icon file-icon name=${iconKey} size="28"></platform-icon>
                <div class="file-info">
                    <div class="file-name">${name}</div>
                    ${size ? html`<div class="file-size">${size}</div>` : ''}
                </div>
                <a
                    href=${url}
                    download=${name}
                    title=${this.t('bubble.download_title')}
                    @click=${(event: Event) => event.stopPropagation()}
                >
                    <platform-icon name="download" size="18"></platform-icon>
                </a>
            </div>
        `;
    }

    _renderAudio(content: Record<string, unknown>) {
        const data = contentRecord(content);
        const fileId = data ? data.file_id : null;
        if (typeof fileId !== 'string') return '';
        const url =
            (data && typeof data.url === 'string' && data.url !== '')
                ? data.url
                : buildPlatformFileDownloadUrl(fileId);
        const status = data && typeof data.transcription_status === 'string' ? data.transcription_status : 'idle';
        const durationMs = data && typeof data.duration_ms === 'number' ? data.duration_ms : 0;
        const hasWaveform = data && Array.isArray(data.waveform);
        const waveform = hasWaveform ? data.waveform : null;
        const transcriptionText = data && typeof data.transcription_text === 'string' ? data.transcription_text : '';
        const transcriptionError = data && typeof data.transcription_error === 'string' ? data.transcription_error : '';
        if (!this.message || !Array.isArray(this.message.contents)) {
            throw new Error('message.contents обязателен для file/audio');
        }
        const hideTranscription = messageHasSpeechOriginText(this.message.contents);
        return html`
            <div class="audio-attachment">
                <platform-audio-message-player
                    src=${url}
                    duration-ms=${durationMs}
                    .waveform=${waveform}
                    transcription-status=${status}
                    .transcriptionText=${hideTranscription ? '' : transcriptionText}
                    .transcriptionError=${transcriptionError}
                    ?hide-transcription=${hideTranscription}
                    @request-transcription=${this._onTranscribeAudio}
                ></platform-audio-message-player>
            </div>
        `;
    }

    _renderVideo(content: Record<string, unknown>) {
        const data = contentRecord(content);
        const fileId = data ? data.file_id : null;
        if (typeof fileId !== 'string') return '';
        const url =
            (data && typeof data.url === 'string' && data.url !== '')
                ? data.url
                : buildPlatformFileDownloadUrl(fileId);
        const status = data ? data.transcription_status : null;
        let name = '';
        if (data && typeof data.original_name === 'string' && data.original_name !== '') {
            name = data.original_name;
        } else {
            name = this.t('bubble.file_fallback');
        }
        const transcribeControl = status === 'processing'
            ? html`
                <button
                    type="button"
                    class="video-action"
                    disabled
                    title=${this.t('message_bubble.transcribe_processing')}
                ><span class="video-action-a" aria-hidden="true">...</span></button>
            `
            : status !== 'done'
                ? html`
                <button
                    type="button"
                    class="video-action"
                    title=${this.t('message_bubble.action_transcribe')}
                    @click=${(e: Event) => {
                        e.stopPropagation();
                        this._onTranscribeVideo();
                    }}
                ><span class="video-action-a">A</span></button>
            `
                : '';
        return html`
            <div class="video-attachment">
                <div class="video-wrap">
                    <video controls src=${url} preload="metadata"></video>
                    <div class="video-overlay-actions">
                        ${transcribeControl}
                        <a
                            class="video-action"
                            href=${url}
                            download=${name}
                            title=${this.t('bubble.download_title')}
                            @click=${(e: Event) => e.stopPropagation()}
                        ><platform-icon name="download" size="16"></platform-icon></a>
                    </div>
                </div>
            </div>
        `;
    }

    _renderCallBoundary(content: Record<string, unknown>) {
        const data = contentRecord(content);
        const phase = data ? data.phase : null;
        const callId = data ? data.call_id : null;
        if (phase === 'started') {
            return html`
                <div class="call-boundary">
                    <platform-icon name="phone" size="14"></platform-icon>
                    ${this.t('bubble.call_boundary_started')}
                    ${typeof callId === 'string' ? html`
                        <button class="call-join-btn" @click=${() => this._onJoinCall(callId)} title=${this.t('bubble.call_boundary_join_title')}>
                            ${this.t('bubble.call_boundary_join')}
                        </button>
                    ` : ''}
                </div>
            `;
        }
        const showTranscribe = data ? data.has_recording !== false : true;
        return html`
            <div class="call-boundary">
                <platform-icon name="phone-off" size="14"></platform-icon>
                ${this.t('bubble.call_boundary_ended')}
                ${typeof callId === 'string' && showTranscribe ? html`
                    <button
                        type="button"
                        class="transcribe-btn transcribe-call-a-btn"
                        title=${this.t('bubble.transcribe_meeting')}
                        aria-label=${this.t('bubble.transcribe_meeting')}
                        @click=${() => this._onTranscribeCall(callId)}
                    ><span class="transcribe-a-glyph" aria-hidden="true">A</span></button>
                ` : ''}
            </div>
        `;
    }

    _renderTranscript(content: Record<string, unknown>) {
        const data = contentRecord(content);
        const turns = data && Array.isArray(data.turns) ? data.turns : [];
        if (turns.length === 0) return html`<div class="body">${this.t('bubble.transcript_preview')}</div>`;
        return html`
            <div class="body">${this.t('bubble.transcript_preview')}</div>
            <div class="transcript">
                ${turns.map((turn: Record<string, unknown>) => {
                    const userId = typeof turn.user_id === 'string' ? turn.user_id : '';
                    return html`<div class="turn">
                        ${userId !== ''
                            ? html`<platform-user-chip user-id=${userId} size="sm" ?interactive=${true}></platform-user-chip>`
                            : html`<span></span>`}
                        <span>${typeof turn.text === 'string' ? turn.text : ''}</span>
                    </div>`;
                })}
            </div>
        `;
    }

    _renderGitRef(content: Record<string, unknown>) {
        const data = contentRecord(content);
        if (!data) return '';
        const label = typeof data.label === 'string' && data.label !== '' ? data.label : 'git';
        return html`<div class="file"><platform-icon name="git-branch" size="18"></platform-icon><div class="file-info"><div class="file-name">${label}</div></div></div>`;
    }

    _renderToolResponse(content: Record<string, unknown>) {
        const data = contentRecord(content);
        if (!data) return '';
        const text = typeof data.text === 'string' ? data.text : '';
        return html`<div class="file"><platform-icon name="zap" size="18"></platform-icon><div class="file-info"><div class="file-name">${text}</div></div></div>`;
    }

    _renderContent(content: Record<string, unknown>) {
        if (!content || typeof content.type !== 'string') return '';
        switch (content.type) {
            case 'text/plain':       return this._renderText(content);
            case 'code/block':       return this._renderCodeBlock(content);
            case 'mock/image':
            case 'file/image':       return this._renderImage(content);
            case 'file/audio':       return this._renderAudio(content);
            case 'file/video':       return this._renderVideo(content);
            case 'call/boundary':    return this._renderCallBoundary(content);
            case 'call/transcript':  return this._renderTranscript(content);
            case 'git/reference':    return this._renderGitRef(content);
            case 'custom_tool_response': return this._renderToolResponse(content);
            default:
                if (content.type.startsWith('file/')) return this._renderFile(content);
                return html`<div class="body">${this.t('bubble.default_message')}</div>`;
        }
    }

    _renderReplyQuote() {
        const parentId = this.message && this.message.parent_message_id;
        if (typeof parentId !== 'string' || parentId === '') return '';
        const channelId = this.message !== null && typeof this.message.channel_id === 'string' ? this.message.channel_id : '';
        const messagesSlice = this._messagesStoreSel.value;
        const channelData = channelId !== '' && messagesSlice && messagesSlice.byChannelId
            ? messagesSlice.byChannelId[channelId]
            : null;
        const items = channelData && Array.isArray(channelData.items) ? channelData.items : [];
        const parent = items.find((m: Record<string, unknown>) => m.message_id === parentId);
        if (!parent) {
            return html`<div class="reply-quote" @click=${this._onReplyQuoteClick}>
                <span class="who">${this.t('bubble.default_message')}</span>
            </div>`;
        }
        let senderName = '';
        if (parent.sender && typeof parent.sender === 'object') {
            senderName = this._senderDisplayName(parent.sender);
        }
        const contents = parent.contents;
        let previewContent: Record<string, unknown> | null = null;
        if (Array.isArray(contents)) {
            for (const content of contents) {
                if (isPlainRecord(content) && content.type === 'text/plain') {
                    previewContent = content;
                    break;
                }
            }
        }
        const data = previewContent === null ? null : previewContent.data;
        const previewData = isPlainRecord(data) ? data : null;
        const previewBody = previewData !== null && typeof previewData.body === 'string'
            ? previewData.body
            : (previewData !== null && typeof previewData.text === 'string' ? previewData.text : '');
        const previewText = previewBody !== ''
            ? previewBody.slice(0, 80)
            : this.t('bubble.default_message');
        return html`<div class="reply-quote" @click=${this._onReplyQuoteClick}>
            <span class="who">${senderName}</span>: ${previewText}
        </div>`;
    }

    _renderForwarded() {
        const forwarded = this.message !== null && isPlainRecord(this.message.forwarded_from)
            ? this.message.forwarded_from
            : null;
        if (forwarded === null) return '';
        const label = typeof forwarded.label === 'string' ? forwarded.label : '';
        return html`<div class="forwarded">
            <platform-icon name="forward" size="12"></platform-icon>
            <span class="forwarded-label">${this.t('bubble.forwarded_from', { label })}</span>
        </div>`;
    }

    _renderReactions() {
        const raw = this.message && Array.isArray(this.message.reactions)
            ? this.message.reactions
            : [];
        const reactions = _reactionsGroupedByEmoji(raw);
        if (reactions.length === 0) return '';
        return html`
            <div class="reactions">
                ${reactions.map((r) => html`
                    <span
                        class=${Array.isArray(r.user_ids) && r.user_ids.includes(this.myUserId) ? 'reaction mine' : 'reaction'}
                        @click=${() => this._onReaction(r.emoji)}
                    >${r.emoji} ${r.user_ids.length}</span>
                `)}
            </div>
        `;
    }

    _renderStatus() {
        const message = this.message;
        if (!message) return '';
        const status = message.status;
        if (typeof status !== 'string' || status === '') return '';
        const sender = isPlainRecord(message.sender) ? message.sender : null;
        const own = sender !== null && sender.user_id === this.myUserId;
        if (!own) return '';
        if (message._pending === true) return html`<platform-icon name="clock" size="11"></platform-icon>`;
        if (typeof message._error === 'string' && message._error !== '') return '';
        const channelsSlice = this._channelsSel.value;
        const channelId = typeof message.channel_id === 'string' ? message.channel_id : '';
        const readMap = channelId !== '' && channelsSlice && channelsSlice.readByChannelUser
            ? channelsSlice.readByChannelUser[channelId]
            : null;
        const sentAtMs = typeof message.sent_at === 'string'
            ? Date.parse(message.sent_at)
            : NaN;
        let isRead = false;
        if (readMap && typeof readMap === 'object' && !Number.isNaN(sentAtMs)) {
            for (const [readerId, readAt] of Object.entries(readMap)) {
                if (readerId === this.myUserId) continue;
                if (typeof readAt !== 'string') continue;
                const readAtMs = Date.parse(readAt);
                if (!Number.isNaN(readAtMs) && readAtMs >= sentAtMs) {
                    isRead = true;
                    break;
                }
            }
        }
        if (message._pending) return html`<platform-icon name="clock" size="11"></platform-icon>`;
        if (isRead || status === 'read') return html`<platform-icon name="check-double" size="11"></platform-icon>`;
        if (status === 'delivered') return html`<platform-icon name="check" size="11"></platform-icon>`;
        return html`<platform-icon name="check" size="11"></platform-icon>`;
    }

    _renderDelivery() {
        const message = this.message;
        if (!message) return '';
        const sender = isPlainRecord(message.sender) ? message.sender : null;
        if (sender === null || sender.user_id !== this.myUserId) return '';
        const errorText = typeof message._error === 'string' && message._error !== ''
            ? message._error
            : null;
        if (errorText !== null) {
            return html`<div class="delivery" role="alert">
                <span class="delivery-failed">${this.t('message_bubble.send_failed_reason', { error: errorText })}</span>
                <button type="button" class="delivery-retry" @click=${this._onResendFailed}>
                    ${this.t('message_bubble.send_failed_action_resend')}
                </button>
            </div>`;
        }
        if (message._pending === true) {
            return html`<div class="delivery delivery-pending" role="status">
                <span>${this.t('message_bubble.send_pending')}</span>
            </div>`;
        }
        return '';
    }

    _renderDeleteStatus() {
        const message = this.message;
        if (!message) return '';
        const messageId = typeof message.message_id === 'string' ? message.message_id : '';
        if (messageId === '') return '';
        const slice = this._chatUi.value;
        if (!slice) return '';
        if (slice.deletingMessageIds.includes(messageId)) {
            return html`<div class="delete-status" role="status">${this.t('message_bubble.delete_pending')}</div>`;
        }
        const error = slice.deleteErrors[messageId];
        if (typeof error !== 'string' || error === '') return '';
        return html`<div class="delete-error" role="alert">${this.t('message_bubble.delete_failed', { error })}</div>`;
    }

    _renderReactionStatus() {
        const message = this.message;
        if (!message) return '';
        const messageId = typeof message.message_id === 'string' ? message.message_id : '';
        if (messageId === '') return '';
        const slice = this._chatUi.value;
        if (!slice) return '';
        const pending = slice.reactionPending[messageId];
        if (typeof pending === 'string' && pending !== '') {
            return html`<div class="reaction-pending" role="status">
                <span class="reaction-pending-emoji">${pending}</span>
                <span>${this.t('message_bubble.reaction_pending')}</span>
            </div>`;
        }
        const error = slice.reactionErrors[messageId];
        if (typeof error !== 'string' || error === '') return '';
        return html`<div class="reaction-error" role="alert">${this.t('message_bubble.reaction_failed', { error })}</div>`;
    }

    _onResendFailed(e: Event) {
        e.stopPropagation();
        if (!this.message) return;
        const channelId = this.message.channel_id;
        const localId = this.message.local_id;
        if (typeof channelId !== 'string' || typeof localId !== 'string') return;
        this._store.resendOptimistic({ channelId, localId });
    }

    _renderMeta() {
        const sentAt = this.message && this.message.sent_at;
        const time = typeof sentAt === 'string'
            ? new Date(sentAt).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' })
            : '';
        const edited = this.message && this.message.edited_at
            ? html`<span>${this.t('bubble.edited_short')}</span>`
            : '';
        const pinned = this.message && this.message.is_pinned
            ? html`<platform-icon name="pin" size="11" title=${this.t('bubble.pinned_title')}></platform-icon>`
            : '';
        return html`<div class="meta">${pinned}${edited}<span>${time}</span>${this._renderStatus()}</div>`;
    }

    _stringContentType(c: Record<string, unknown> | null | undefined) {
        if (c == null || typeof c !== 'object') return null;
        const t = c.type;
        if (typeof t !== 'string') return null;
        const s = t.trim();
        return s === '' ? null : s;
    }

    /**
     * Блоки для решения, «только call/boundary» это или нет: пустые text/plain
     * (часто приезжают с бэка вторым slot) не считаем содержимым.
     */
    _relevantContentBlocks(raw: unknown): Record<string, unknown>[] {
        if (!Array.isArray(raw)) return [];
        const out: Record<string, unknown>[] = [];
        for (const c of raw) {
            if (c == null || typeof c !== 'object') continue;
            const st = this._stringContentType(c);
            if (st == null) continue;
            if (st === 'text/plain') {
                const data = c.data;
                if (data && typeof data === 'object' && 'body' in data) {
                    const b = data.body;
                    if (b == null) continue;
                    if (typeof b === 'string' && b.trim() === '') continue;
                } else {
                    continue;
                }
            }
            out.push(c);
        }
        return out;
    }

    _isCallBoundaryOnlyRow(contents: unknown) {
        const rel = this._relevantContentBlocks(contents);
        return rel.length > 0 && rel.every((c) => this._stringContentType(c) === 'call/boundary');
    }

    _isGuestSender(sender: Record<string, unknown> | null | undefined) {
        return Boolean(sender && typeof sender.user_id === 'string' && isGuestSenderId(sender.user_id));
    }

    _senderDisplayName(sender: Record<string, unknown> | null | undefined) {
        if (!sender || typeof sender !== 'object') {
            throw new Error('sender обязателен');
        }
        if (typeof sender.user_id !== 'string' || sender.user_id === '') {
            throw new Error('sender.user_id обязателен');
        }
        if (isGuestSenderId(sender.user_id)) {
            const guestName = guestDisplayNameFromSenderId(sender.user_id);
            if (guestName !== null) return guestName;
            return this.t('bubble.guest');
        }
        if (typeof sender.display_name === 'string' && sender.display_name !== '') {
            return sender.display_name;
        }
        return sender.user_id;
    }

    _renderAvatar() {
        const sender = messageSender(this.message);
        if (sender === null || typeof sender.user_id !== 'string') return html`<span class="avatar"></span>`;
        if (isGuestSenderId(sender.user_id)) {
            return html`<span class="avatar guest" title=${this._senderDisplayName(sender)}>
                <platform-icon name="user" size="18"></platform-icon>
            </span>`;
        }
        const name = this._senderDisplayName(sender);
        const hueVar = syncAvatarHueVar(sender.user_id);
        if (this._senderAvatarFailed) {
            return html`<span class="avatar pastel-initials" style=${hueVar} @click=${this._onSenderClick}>${initialsFromName(name)}</span>`;
        }
        const sUrl = typeof sender.avatar_url === 'string' && sender.avatar_url !== ''
            ? sender.avatar_url
            : null;
        const resolved = resolveAvatarImageSrc({ avatarUrl: sUrl, seed: sender.user_id });
        return html`<span class="avatar" @click=${this._onSenderClick}>
            <img src=${resolved.src} alt="" @error=${this._onSenderAvatarError} />
        </span>`;
    }

    override render(): TemplateResult {
        if (!this.message) return html``;
        const sender = isPlainRecord(this.message.sender) ? this.message.sender : null;
        const senderId = sender !== null && typeof sender.user_id === 'string' ? sender.user_id : '';
        const isOwn = senderId === this.myUserId;
        const relevant = this._relevantContentBlocks(this.message.contents);
        const onlyCallBoundaryLayout =
            relevant.length > 0
            && relevant.every((c) => this._stringContentType(c) === 'call/boundary');
        if (onlyCallBoundaryLayout) {
            return html`
                <div class="row row-call-boundary">
                    ${relevant.map((c) => this._renderContent(c))}
                </div>
            `;
        }
        const contents = Array.isArray(this.message.contents) ? this.message.contents : [];
        const slice = this._chatUi.value;
        const selectionMode = slice && slice.selectionMode === true;
        const messageId = typeof this.message.message_id === 'string' ? this.message.message_id : '';
        const selected = slice && Array.isArray(slice.selectedMessageIds)
            && messageId !== ''
            && slice.selectedMessageIds.includes(messageId);
        const showSenderName = !isOwn && (this.position === 'first' || this.position === 'single');
        const senderName = sender !== null ? this._senderDisplayName(sender) : '';
        const senderIsGuest = this._isGuestSender(sender);
        const bodyMain = html`${contents.map((c) => this._renderContent(c))}`;
        return html`
            <div class="row"
                 @contextmenu=${this._onContextMenu}
                 @pointerdown=${this._onPointerDown}
                 @pointerup=${this._onPointerUp}
                 @pointercancel=${this._onPointerUp}
                 @click=${this._onBubbleClick}
            >
                ${selectionMode ? html`<span class="check"><input type="checkbox" .checked=${!!selected} /></span>` : ''}
                ${!isOwn ? html`<div class="avatar-slot">${this._renderAvatar()}</div>` : ''}
                <div class="bubble-stack">
                    <div class="bubble">
                        ${showSenderName && senderName ? html`<div class="sender${senderIsGuest ? ' guest' : ''}" @click=${this._onSenderClick}>${senderName}</div>` : ''}
                        ${this._renderForwarded()}
                        ${this._renderReplyQuote()}
                        ${bodyMain}
                        ${this._renderTailRow()}
                        <span class="quick-reactions">
                            ${EMOJI_QUICK.map((e) => html`<span @click=${(ev: Event) => { ev.stopPropagation(); this._onReaction(e); }}>${e}</span>`)}
                        </span>
                    </div>
                    ${this._renderDelivery()}
                    ${this._renderDeleteStatus()}
                    ${this._renderReactionStatus()}
                </div>
            </div>
        `;
    }
}

customElements.define('sync-message-bubble', SyncMessageBubble);
