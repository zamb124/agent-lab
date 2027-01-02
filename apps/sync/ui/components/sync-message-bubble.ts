import { transcriptionAction, transcriptionActionStyles } from '@platform/lib/components/transcription-action.js';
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

import { changeHighlight } from '@platform/lib/platform-element/change-highlight.js';
import { inlineIconAction } from '@platform/lib/styles/shared/button.styles.js';
import { changeStyles } from '@platform/lib/styles/shared/records.styles.js';
import { codeBlock } from '@platform/lib/styles/shared/code.styles.js';
import { supportStatusKey } from '../_helpers/sync-id-resolvers.js';
import { formatPlatformDateTime, formatPlatformTime } from '@platform/lib/utils/format-platform-date.js';
import type { ThreadActivity } from '@platform/lib/events/wire/sync.gen.js';
import { activityTime } from './_helpers/sync-channel-display.js';
import type { ReadPosition } from '../events/sync.types.js';
import { joinCall } from '../_helpers/call-actions.js';
import { isOutboxMessage, messageDelivery, messageReceipt } from './sync-message-delivery.js';
import type { OpController, ControllerFor } from '@platform/lib/base/use-resource.js';
import { html, css, nothing } from 'lit';
import { keyed } from 'lit/directives/keyed.js';
import { messageMediaStyles } from '../styles/message-media.styles.js';
import type {CSSResultGroup, PropertyDeclarations, PropertyValues, TemplateResult} from 'lit';
import { myReaction, toggleReaction } from './_helpers/sync-reactions.js';
import { PlatformElement } from '@platform/lib/platform-element/index.js';
import '@platform/lib/components/platform-icon.js';
import '@platform/lib/components/platform-user-chip.js';
import '@platform/lib/components/platform-audio-message-player.js';
import { parseMentionsToSegments } from '../_helpers/sync-mention-text.js';
import { chatAvatarStyles, chatPerson, employeeBadge, renderPersonAvatar } from './_helpers/sync-chat-avatar.js';
import { UserAvatar } from '@platform/lib/components/user-avatar.js';
import { syncFileScope } from '../_helpers/sync-file-access.js';
import './sync-message-file.js';
import './sync-message-video.js';
import {
    buildPlatformFileDownloadUrl,
    platformFileImageVariantUrl,
} from '@platform/lib/utils/platform-files-url.js';
import { isSpeechOriginText, messageHasSpeechOriginText } from '../_helpers/sync-speech-origin.js';
import { guestDisplayNameFromSenderId, isGuestSenderId } from '../_helpers/sync-guest-sender.js';
import { isPlainRecord } from '@platform/lib/events/payload.js';

const LONG_PRESS_MS = 450;

const EMOJI_QUICK = ['👍','👎','❤️', '😂', '🔥', '🎉', '👏'];

/** API хранит плоский список { user_id, emoji, created_at }; для UI — одна пилюля на emoji. */
function isActivity(value: unknown): value is ThreadActivity {
    return isPlainRecord(value) && typeof value.thread_id === 'string' && typeof value.sent_at === 'string'
        && typeof value.reply_count === 'number' && typeof value.unread_count === 'number'
        && typeof value.mention_count === 'number'
        && (value.unread_message_id === null || typeof value.unread_message_id === 'string');
}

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

function isPhoto(block: Record<string, unknown> | undefined) {
    return block?.type === 'file/image' || block?.type === 'mock/image';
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
        peerRead: {attribute: false},
        arrival: {attribute: false},
        insideThread: {attribute: false},
        myUserId: { type: String, attribute: 'my-user-id' },
        channelType: { type: String, attribute: 'channel-type' },
        position: { type: String, reflect: true, attribute: 'data-position' },
        members: { type: Array },
    };
    declare message: Record<string, unknown> | null;
    declare myUserId: string;
    declare arrival?: boolean;
    declare insideThread: boolean;
    declare peerRead: ReadPosition | undefined;
    declare channelType: string;
    declare position: string;
    declare members: Record<string, unknown>[];

    static override styles: CSSResultGroup = [changeStyles, css`
        ${transcriptionActionStyles}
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
        ${chatAvatarStyles}
        .avatar.guest {
            background: var(--accent-subtle);
            color: var(--accent);
            cursor: default;
        }
        .avatar.guest platform-icon {
            flex-shrink: 0;
            line-height: 0;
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
        .bubble {
            background: var(--glass-solid-subtle);
            border: 1px solid var(--glass-border-subtle);
            border-radius: var(--sync-bubble-radius);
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
            box-shadow: var(--glass-shadow-subtle);
            transition: background var(--motion-duration-micro);
        }
        :host([data-own]) .bubble {
            background: var(--accent);
            color: var(--text-on-accent);
            border-color: transparent;
            box-shadow: 0 2px 8px var(--accent-subtle);
        }
        :host(:not([data-own])) .bubble { border-bottom-left-radius: var(--sync-bubble-radius-grouped); }
        :host([data-own]) .bubble { border-bottom-right-radius: var(--sync-bubble-radius-grouped); }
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
        .team-reply {
            display: inline-flex;
            align-items: center;
            gap: var(--space-1);
            color: var(--accent);
            font-size: var(--text-xs);
            font-weight: var(--font-semibold);
        }
        .sender .employee-badge { margin-inline-start: var(--space-1); }
        .sender.guest {
            cursor: default;
        }
        :host([data-own]) .sender { display: none; }
        .reply-quote {
            border-left: 3px solid var(--accent);
            padding: 6px var(--space-3);
            margin-bottom: var(--space-2);
            background: color-mix(in srgb, var(--glass-solid-subtle) 82%, var(--glass-tint-medium));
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
        :host([data-own]) .bubble [data-remote-change] { --change-accent: var(--text-on-accent); }
        .bubble [data-remote-change] {
            padding-inline: var(--space-1);
        }
        .restore-change {
            ${inlineIconAction}
            vertical-align: middle;
            margin-inline-start: var(--space-1);
            color: inherit;
            background: color-mix(in srgb, currentColor 12%, transparent);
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
        .tail-row .meta {
            margin-top: 0;
        }
        .body a { color: inherit; text-decoration: underline; }
        .mention {
            background: color-mix(in srgb, var(--accent) 18%, transparent);
            color: var(--accent);
            padding: 0 2px;
            border-radius: var(--radius-xs);
            cursor: pointer;
        }
        :host([data-own]) .mention {
            background: color-mix(in srgb, var(--text-on-accent) 22%, transparent);
            color: var(--text-on-accent);
        }
        pre {
            ${codeBlock}
            background: var(--bg-secondary);
            color: var(--text-primary);
            padding: var(--space-2);
            font-size: var(--text-xs);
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
            white-space: normal;
        }
        :host([data-own]) .meta {
            color: var(--text-on-accent);
        }
        .bubble:has(> .question-replies) {
            --branch-line: var(--border-subtle);
            --branch-label: var(--accent);
            --branch-detail: var(--text-secondary);
            --branch-counter: var(--text-on-accent);
            --branch-mention: var(--error);
            padding-block: var(--space-2) 0;
        }
        .row:has(.question-replies) .avatar-slot {
            align-self: flex-start;
            margin-top: var(--space-1);
        }
        :host([data-own]) .bubble:has(> .question-replies) {
            --branch-line: color-mix(in srgb, currentColor 26%, transparent);
            --branch-label: var(--text-on-accent);
            --branch-detail: color-mix(in srgb, var(--text-on-accent) 90%, transparent);
            --branch-counter: var(--accent);
            --branch-mention: var(--text-on-accent);
        }
        .tail-row:has(.question-state) {
            width: 100%;
            margin-top: var(--space-1);
        }
        .question-state {
            display: inline-flex;
            align-items: center;
            gap: var(--space-1);
            margin-inline-end: auto;
            color: var(--branch-detail);
            font-size: var(--text-xs);
            line-height: 1.35;
        }
        .question-state:not(:has(platform-icon))::before {
            content: '';
            border-radius: 50%;
            width: 5px;
            height: 5px;
            background: currentColor;
        }
        .question-replies {
            border-radius: var(--radius-sm);
            display: grid;
            grid-template-columns: auto minmax(0, 1fr) auto;
            align-items: center;
            gap: var(--space-2);
            box-sizing: border-box;
            width: 14rem;
            min-width: 100%;
            max-width: 100%;
            min-height: 44px;
            margin-top: var(--space-2);
            padding: var(--space-2) 0;
            color: var(--branch-label);
            background: transparent;
            border: 0;
            border-top: 1px solid var(--branch-line);
            cursor: pointer;
            font: inherit;
            font-size: var(--text-sm);
            text-align: start;
            line-height: 1.35;
            font-variant-numeric: tabular-nums;
        }
        .question-replies:focus-visible {
            outline: 2px solid currentColor;
            outline-offset: 2px;
        }
        .question-replies platform-icon { flex: none; }
        .reply-details {
            display: grid;
            gap: 2px;
            min-width: 0;
            overflow-wrap: anywhere;
        }
        .reply-title, .reply-actions, .reply-mention {
            display: flex;
            gap: var(--space-1);
            align-items: center;
        }
        .reply-title {
            flex-wrap: wrap;
            align-items: baseline;
            font-weight: var(--font-semibold);
        }
        .reply-title time {
            display: inline-flex;
            gap: var(--space-1);
            color: var(--branch-detail);
            font-size: var(--text-xs);
            font-weight: var(--font-normal);
        }
        .reply-title time::before { content: '·'; }
        .new-reply {
            display: inline-grid;
            place-items: center;
            box-sizing: border-box;
            min-width: 1.375rem;
            min-height: 1.375rem;
            padding-inline: var(--space-1);
            border-radius: var(--radius-lg);
            color: var(--branch-counter);
            background: var(--branch-label);
            font-size: var(--text-xs);
        }
        .reply-mention {
            color: var(--branch-mention);
            font-size: var(--text-xs);
            font-weight: var(--font-semibold);
        }
        .mention-mark {
            display: grid;
            place-items: center;
            width: 1.75rem;
            height: 1.75rem;
            border-radius: var(--radius-full);
            color: var(--branch-mention);
            background: color-mix(in srgb, currentColor 14%, transparent);
            font-size: var(--text-base);
            font-weight: var(--font-bold);
            line-height: 1;
        }
        @media (hover: hover) {
            .question-replies:hover .reply-title { text-decoration: underline; text-underline-offset: 3px; }
            .bubble:has(.question-replies:hover) .quick-reactions { display: none; }
        }
        @media (hover: hover) and (prefers-reduced-motion: no-preference) {
            .reply-actions platform-icon { transition: transform var(--motion-duration-micro); }
            .question-replies:hover .reply-actions platform-icon { transform: translateX(2px); }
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
        .bubble-stack:has(.question-replies) { max-width: min(max(70%, 16rem), 100%, 36rem); }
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
            border-radius: var(--radius-full);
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
            border-radius: var(--radius-full);
            background: var(--glass-tint-medium);
            color: var(--text-primary);
            cursor: pointer;
            font-size: var(--text-xs);
            border: 1px solid transparent;
        }
        :host([data-own]) .reaction { background: color-mix(in srgb, var(--text-on-accent) 20%, transparent); color: var(--text-on-accent); }
        .reaction.mine { border-color: var(--accent); }
        :host([data-own]) .reaction.mine { border-color: currentColor; }
        .reaction:focus-visible { outline: 2px solid currentColor; outline-offset: 2px; }
        .reaction { min-height: 24px; font-family: inherit; }
        .reaction:hover { box-shadow: inset 0 0 0 1px currentColor; }
        sync-message-file {
            width: min(100%, 520px);
            min-width: min(260px, 100%);
        }
        .body + sync-message-file, sync-message-file + sync-message-file { margin-top: var(--space-2); }
        .reference {
            display: flex;
            align-items: center;
            gap: var(--space-2);
            font-size: var(--text-sm);
            overflow-wrap: anywhere;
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
            border-radius: var(--radius-full);
            max-width: 100%;
        }
        .call-join-btn {
            padding: 2px 10px;
            background: var(--accent);
            color: var(--text-on-accent);
            border: none;
            border-radius: var(--radius-full);
            cursor: pointer;
            font-size: var(--text-xs);
        }
        .transcript {
            display: grid;
            gap: var(--space-3);
            margin: var(--space-2) 0 0;
            padding: var(--space-3) 0 0;
            list-style: none;
            border-top: 1px solid var(--glass-border-medium);
        }
        .transcript .turn {
            display: grid;
            gap: var(--space-1);
            min-width: 0;
            line-height: 1.5;
            overflow-wrap: anywhere;
            white-space: pre-wrap;
        }
        .turn-author {
            font-size: var(--text-xs);
            font-weight: 600;
        }
        .transcript-title {
            display: flex;
            align-items: center;
            gap: var(--space-2);
            font-weight: 600;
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
            border-radius: var(--radius-full);
            padding: 2px 6px;
            gap: var(--toolbar-action-gap);
            box-shadow: var(--glass-shadow-medium);
            z-index: 10;
            pointer-events: none;
        }
        .bubble:hover .quick-reactions {
            display: inline-flex;
            pointer-events: auto;
        }
        @media (hover: none) {
            .bubble:has(> .media) .quick-reactions { display: none; }
        }
        .quick-reactions button {
            background: transparent;
            border: none;
            cursor: pointer;
            font-size: 16px;
            line-height: 1;
            padding: 2px;
            border-radius: 50%;
            flex-shrink: 0;
            transition: transform 100ms ease;
        }
        .quick-reactions button[aria-pressed=true] { box-shadow: inset 0 0 0 1px var(--accent); }
        .quick-reactions button:hover { transform: scale(1.25); background: var(--glass-tint-medium); }
        ${messageMediaStyles}
    `];
    private _store: ControllerFor<'sync/messages_store'>;
    private _restoreText?: OpController;
    private _react: OpController;
    private _transcribeAudio: OpController;
    private _transcribeVideo: OpController;
    private _transcribeCall: OpController;
    private _callAccept: OpController;
    private _callUi: ControllerFor<'sync/call_ui'>;
    private _chatUi: ControllerFor<'sync/chat_ui'>;
    private _longPressTimer: number | null;
    private _captureSelectStartMobile: (e: Event) => void;
    private _longPressTriggered: boolean;
    private readonly avatar = new UserAvatar(this);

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
        this._callUi = this.useSlice('sync/call_ui');
        this._chatUi = this.useSlice('sync/chat_ui');
        this._longPressTimer = null;
        this._longPressTriggered = false;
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
        }
        const slice = this._chatUi.value;
        const selectionMode = !!(slice && slice.selectionMode === true);
        this.toggleAttribute('data-selection', selectionMode);
        const messageId = this.message && this.message.message_id;
        const flashId = this._store.value.flashMessageId;
        this.toggleAttribute('data-flash', !!(messageId && flashId === messageId));
        const deleting = !!(slice && Array.isArray(slice.deletingMessageIds)
            && messageId && slice.deletingMessageIds.includes(messageId));
        this.toggleAttribute('data-deleting', deleting);
    }

    _onPointerDown(e: PointerEvent) {
        if (e.pointerType !== 'touch' || !this.message || isOutboxMessage(this.message)) return;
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
        if (!this.message || isOutboxMessage(this.message)) return;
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
        if (!slice?.selectionMode || !this.message || isOutboxMessage(this.message)) return;
        const messageId = this.message && this.message.message_id;
        if (typeof messageId !== 'string') return;
        this._chatUi.toggleMessageSelection({ messageId });
    }

    _onReplyQuoteClick() {
        const parent = this.message && this.message.parent_message_id;
        if (typeof parent !== 'string' || parent === '') return;
        this.emit('jump-to-message', { messageId: parent });
    }

    _onSenderClick() {
        const sender = messageSender(this.message);
        const senderId = sender !== null && typeof sender.user_id === 'string' ? sender.user_id : '';
        if (typeof senderId !== 'string' || senderId === '') return;
        if (isGuestSenderId(senderId)) return;
        this.openLinkedObject({ kind: 'user', id: senderId });
    }

    _onMentionClick(userId: string) {
        if (typeof userId !== 'string' || userId === '') return;
        this.openLinkedObject({ kind: 'user', id: userId });
    }

    private async _onReaction(emoji: string) {
        if (this.message) await toggleReaction(this._chatUi, this._react, this.message, this.myUserId, emoji);
    }

    _onTranscribeAudio() {
        if (!this.message) return;
        this._transcribeAudio.run({
            channel_id: this.message.channel_id,
            message_id: this.message.message_id,
        });
    }

    private _videoRequestMatches() {
        const payload = this._transcribeVideo.state.lastRequest?.payload;
        return isPlainRecord(payload) && payload.message_id === this.message?.message_id;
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
        return joinCall(this._callUi, this._callAccept, callId);
    }

    _reactionsNonEmpty() {
        const raw = this.message && Array.isArray(this.message.reactions) ? this.message.reactions : [];
        return _reactionsGroupedByEmoji(raw).length > 0;
    }

    private _renderTailRow(status: string | null) {
        const hasReactions = this._reactionsNonEmpty();
        const key = this.message?.message_id;
        const reactions = JSON.stringify(this.message?.reactions ?? []);
        return html`
            <div ?data-remote-change=${changeHighlight(typeof key === 'string' ? key : undefined, reactions)}
                 class="tail-row${!hasReactions && !status ? ' tail-row--meta-only' : ''}">
                ${status ? html`<span class="question-state" role="status">
                    ${this.message?.support_state === 'done' ? html`<platform-icon name="check" size="13"></platform-icon>` : nothing}
                    ${status}</span>` : nothing}
                ${hasReactions ? this._renderReactions() : nothing}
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
        const key = this.message?.message_id;
        const message = this.message;
        const channel = message?.channel_id;
        const contents = message?.contents;
        const canRestore = typeof key === 'string' && typeof channel === 'string' && !!this.myUserId
            && messageSender(message)?.user_id === this.myUserId && !speechOrigin
            && Array.isArray(contents) && contents.length === 1 && content.type === 'text/plain';
        const body = changeHighlight(typeof key === 'string' ? key : undefined, text,
            (changed, undo) => html`<span class="body-text" ?data-remote-change=${changed}>${textNodes}</span>${undo}`,
            canRestore ? {
                label: this.t('message_bubble.restore_text'),
                version: typeof message?.edited_at === 'string' ? message.edited_at : undefined,
                restore: async expected => {
                    this._restoreText ??= this.useOp('sync/messages_edit');
                    const saved = await this._restoreText.run({
                        channel_id: channel, message_id: key, body: {contents, expected_edited_at: expected},
                    });
                    if (saved === null) this.toast('sync:message_bubble.restore_failed', {type: 'error'});
                    return saved !== null;
                },
            } : undefined,
        );
        if (speechOrigin) {
            return html`<div class=${bodyClass}><span class="speech-origin"><platform-icon name="mic" size="12"></platform-icon><span>${this.t('bubble.speech_origin')}</span></span>${body}</div>`;
        }
        return html`<div class=${bodyClass}>${body}</div>`;
    }

    _renderCodeBlock(content: Record<string, unknown>) {
        const data = contentRecord(content);
        const code = data && typeof data.code === 'string' ? data.code : '';
        const lang = data && typeof data.language === 'string' ? data.language : '';
        if (code === '') return '';
        return html`<pre><code data-lang=${lang}>${code}</code></pre>`;
    }

    private _renderImage(content: Record<string, unknown>, large: boolean) {
        const data = contentRecord(content);
        if (!data) return nothing;
        const url = typeof data.url === 'string' && data.url !== '' ? data.url
            : typeof data.file_id === 'string' ? buildPlatformFileDownloadUrl(data.file_id) : '';
        if (!url) return nothing;
        const alt = typeof data.alt_text === 'string' && data.alt_text ? data.alt_text
            : typeof data.original_name === 'string' ? data.original_name : '';
        const open = this.t('message_bubble.open_image');
        const preview = platformFileImageVariantUrl(url, 'md');
        const highDensity = large && preview !== url ? platformFileImageVariantUrl(url, 'lg') + ' 2x' : nothing;
        return keyed(url, html`
            <a class="image-wrap" href=${url} target="_blank" rel="noopener"
                aria-label=${open + ' ' + alt}
                @click=${(event: MouseEvent) => {
                    if (typeof data.file_id !== 'string' || !data.file_id || event.metaKey || event.ctrlKey) return;
                    event.preventDefault();
                    this.openFile({...data, url}, {source: 'sync_message_image', accessScope: syncFileScope(this.message?.channel_id)});
                }}>
                <img src=${preview} srcset=${highDensity} alt=${alt} loading="lazy" decoding="async"
                    @load=${(event: Event) => {
                        const img = event.currentTarget;
                        if (img instanceof HTMLImageElement) {
                            const ratio = img.naturalWidth / img.naturalHeight;
                            img.toggleAttribute('data-vertical', ratio < 0.72);
                            img.toggleAttribute('data-tall', ratio <= 1);
                            img.toggleAttribute('data-wide', ratio >= 1.4);
                        }
                    }}
                    @error=${(event: Event) => {
                        if (event.currentTarget instanceof HTMLImageElement) event.currentTarget.toggleAttribute('data-failed', true);
                    }}>
                <span class="unavailable">${open}</span>
            </a>`);
    }

    private _renderPhotos(photos: Record<string, unknown>[], selecting: boolean) {
        const tiles = photos.map((photo, i) => this._renderImage(photo, i === 0 && (photos.length === 1 || photos.length === 3)));
        if (tiles.length === 1 || tiles.length === 3) {
            return html`<div class="media photos" ?inert=${selecting}>${tiles}</div>`;
        }
        // A pair absorbs each missing slot in a three-column layout.
        const pairCount = (3 - tiles.length % 3) % 3;
        const rows = [];
        for (let index = 0; index < tiles.length;) {
            const size = index < pairCount * 2 ? 2 : 3;
            rows.push(html`<div class="photo-row">${tiles.slice(index, index + size)}</div>`);
            index += size;
        }
        return html`<div class="media photos" ?inert=${selecting}>${rows}</div>`;
    }

    private _renderBlocks(blocks: Record<string, unknown>[], selecting: boolean, status: string | null) {
        // The composer sends the caption first. Keep transcripts and interleaved text in reading order.
        const first = blocks[0];
        const caption = first?.type === 'text/plain' && !isSpeechOriginText(first) && blocks.length > 1
            && blocks.slice(1).every(block => isPhoto(block) || block.type === 'file/video');
        const parts = [];
        const firstVideo = blocks.find(block => block.type === 'file/video');
        for (let index = caption ? 1 : 0; index < blocks.length;) {
            const block = blocks[index];
            if (!block) break;
            if (!isPhoto(block)) {
                parts.push(block.type === 'file/video'
                    ? this._renderVideo(block, selecting, block === firstVideo)
                    : this._renderContent(block));
                index++;
                continue;
            }
            const start = index;
            while (index < blocks.length && isPhoto(blocks[index])) index++;
            parts.push(this._renderPhotos(blocks.slice(start, index), selecting));
        }
        const tail = this._renderTailRow(status);
        parts.push(caption ? html`<div class="caption">${this._renderText(first)}${tail}</div>` : tail);
        return parts;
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

    private _renderVideo(content: Record<string, unknown>, selecting: boolean, firstVideo: boolean) {
        const data = contentRecord(content);
        if (!data || typeof data.file_id !== 'string') return nothing;
        const url = typeof data.url === 'string' && data.url !== '' ? data.url : buildPlatformFileDownloadUrl(data.file_id);
        return keyed(url, html`
            <sync-message-video class="media" ?inert=${selecting} .file=${data} src=${url}
                .canTranscribe=${firstVideo} .transcribing=${this._videoRequestMatches() && this._transcribeVideo.busy}
                @request-transcription=${this._onTranscribeVideo}>
            </sync-message-video>`);
    }

    _renderCallBoundary(content: Record<string, unknown>) {
        const data = contentRecord(content);
        const phase = data ? data.phase : null;
        const callId = data ? data.call_id : null;
        if (phase === 'started') {
            const channel = this.message?.channel_id;
            const active = typeof channel === 'string' ? this._callUi.value.activeCallChannels[channel] : null;
            return html`
                <div class="call-boundary">
                    <platform-icon name="phone" size="14"></platform-icon>
                    ${this.t('bubble.call_boundary_started')}
                    ${typeof callId === 'string' && isPlainRecord(active) && active.call_id === callId ? html`
                        <button class="call-join-btn" ?disabled=${this._callAccept.busy} @click=${() => this._onJoinCall(callId)} title=${this.t('bubble.call_boundary_join_title')}>
                            ${this.t('bubble.call_boundary_join')}
                        </button>
                    ` : ''}
                </div>
            `;
        }
        const showTranscribe = data?.has_recording === true || data?.has_speech === true;
        return html`
            <div class="call-boundary">
                <platform-icon name="phone-off" size="14"></platform-icon>
                ${this.t('bubble.call_boundary_ended')}
                ${typeof callId === 'string' && showTranscribe ? transcriptionAction(
                    this.t('bubble.transcribe_meeting'), () => this._onTranscribeCall(callId),
                ) : ''}
            </div>
        `;
    }

    _renderTranscript(content: Record<string, unknown>) {
        const data = contentRecord(content);
        const entries: unknown[] = data && Array.isArray(data.entries) ? data.entries : [];
        const label = this.t('bubble.transcript_preview');
        return html`
            <div class="transcript-title">
                <platform-icon name="file-text" size="16"></platform-icon>${label}
            </div>
            ${data?.coverage_uncertain === true
                ? html`<p class="transcript-coverage" role="note">${this.t('bubble.transcript_coverage')}</p>` : nothing}
            ${entries.length ? html`
                <ol class="transcript" aria-label=${label}>
                    ${entries.map(entry => {
                        if (!isPlainRecord(entry) || typeof entry.text !== 'string') return '';
                        return html`<li class="turn">
                            <bdi class="turn-author">${entry.user_id === null ? this.t('call_overlay.recording_start_meeting') : typeof entry.display_name === 'string' ? entry.display_name : ''}</bdi>
                            <span dir="auto">${entry.text}</span>
                        </li>`;
                    })}
                </ol>` : html`<p>${this.t('call_aggregate_empty_body')}</p>`}
        `;
    }

    _renderGitRef(content: Record<string, unknown>) {
        const data = contentRecord(content);
        if (!data) return '';
        const label = typeof data.label === 'string' && data.label !== '' ? data.label : 'git';
        return html`<div class="reference"><platform-icon name="git-branch" size="18"></platform-icon><span>${label}</span></div>`;
    }

    _renderToolResponse(content: Record<string, unknown>) {
        const data = contentRecord(content);
        if (!data) return '';
        const text = typeof data.text === 'string' ? data.text : '';
        return html`<div class="reference"><platform-icon name="zap" size="18"></platform-icon><span>${text}</span></div>`;
    }

    _renderContent(content: Record<string, unknown>) {
        if (!content || typeof content.type !== 'string') return '';
        switch (content.type) {
            case 'text/plain':       return this._renderText(content);
            case 'code/block':       return this._renderCodeBlock(content);
            case 'file/audio':       return this._renderAudio(content);
            case 'call/boundary':    return this._renderCallBoundary(content);
            case 'call/transcript':  return this._renderTranscript(content);
            case 'git/reference':    return this._renderGitRef(content);
            case 'custom_tool_response': return this._renderToolResponse(content);
            default:
                if (content.type.startsWith('file/')) {
                    return html`<sync-message-file .channelId=${this.message?.channel_id} .file=${contentRecord(content)}></sync-message-file>`;
                }
                return html`<div class="body">${this.t('bubble.default_message')}</div>`;
        }
    }

    _renderReplyQuote() {
        const parentId = this.message && this.message.parent_message_id;
        if (typeof parentId !== 'string' || parentId === '') return '';
        const channelId = this.message !== null && typeof this.message.channel_id === 'string' ? this.message.channel_id : '';
        const parent = this._store.value.byChannelId[channelId]?.items.find((m: Record<string, unknown>) => m.message_id === parentId);
        if (!parent) {
            return html`<div class="reply-quote" @click=${this._onReplyQuoteClick}>
                <span class="who">${this.t('bubble.default_message')}</span>
            </div>`;
        }
        let senderName = '';
        if (isPlainRecord(parent.sender)) {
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
                ${reactions.map((r) => {
                    const mine = r.user_ids.includes(this.myUserId);
                    const hint = this.t(mine ? 'message_bubble.remove_reaction' : 'message_bubble.add_reaction', {emoji: r.emoji});
                    return html`<button type="button" class=${mine ? 'reaction mine' : 'reaction'}
                        aria-pressed=${String(mine)} title=${hint} aria-label=${hint + ' · ' + r.user_ids.length}
                        @click=${(event: Event) => { event.stopPropagation(); void this._onReaction(r.emoji); }}
                    >${r.emoji} ${r.user_ids.length}</button>`;
                })}
            </div>
        `;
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

    private replies(threadId: string, value: unknown, changed = false) {
        const activity = isActivity(value) && value.thread_id === threadId ? value : null;
        const count = activity?.reply_count;
        const form = count && new Intl.PluralRules(this.platformLocale).select(count);
        const open = this.t(this.message?.support_thread_id ? 'support.replies' : 'context_menu.action_open_thread');
        const title = count ? this.t(form === 'one' ? 'support.reply_one' : form === 'few'
            ? 'support.reply_few' : 'support.reply_other', {count}) : open;
        const unread = activity?.unread_count;
        const mentioned = activity?.mention_count;
        const last = activity ? this.t('support.last_reply', {
            time: formatPlatformDateTime(activity.sent_at, this.platformLocale),
        }) : '';
        const action = mentioned ? this.t('support.go_mention') : unread ? this.t('support.go_reply') : open;
        const label = [action, count && title, last, unread && this.t('support.unread_replies', {count: unread}),
            mentioned && this.t('support.mentioned_you')].filter(Boolean).join(' · ');
        return html`<button class="question-replies" type="button" ?data-remote-change=${changed} aria-label=${label}
            @pointerdown=${(event: PointerEvent) => event.stopPropagation()}
            @click=${(event: Event) => {
                event.stopPropagation();
                this.dispatch('sync/threads/open_requested', {threadId, messageId: activity?.unread_message_id});
            }}>
            ${mentioned ? html`<span class="mention-mark" aria-hidden="true">@</span>`
                : html`<platform-icon name="message-square" size="18"></platform-icon>`}
            <span class="reply-details">
                <span class="reply-title">${title}
                    ${activity ? html`<time datetime=${activity.sent_at} title=${last}>
                        ${activityTime(activity.sent_at, this.platformLocale, this.t('sidebar.time_yesterday'))}
                    </time>` : nothing}
                </span>
                ${mentioned ? html`<span class="reply-mention">${this.t('support.mentioned_you')}
                    ${mentioned > 1 ? html`<b>· ${mentioned}</b>` : nothing}</span>` : nothing}
            </span>
            <span class="reply-actions">
                ${unread ? html`<strong class="new-reply" title=${this.t('support.unread_replies', {count: unread})}>${unread}</strong>` : nothing}
                <platform-icon name="chevron-right" size="16"></platform-icon>
            </span>
        </button>`;
    }

    _renderMeta() {
        const sentAt = this.message && this.message.sent_at;
        const time = typeof sentAt === 'string'
            ? formatPlatformTime(sentAt, this.platformLocale)
            : '';
        const edited = this.message && this.message.edited_at
            ? html`<span>${this.t('bubble.edited_short')}</span>`
            : '';
        const pinned = this.message && this.message.is_pinned
            ? html`<platform-icon name="pin" size="11" title=${this.t('bubble.pinned_title')}></platform-icon>`
            : '';
        return html`<div class="meta">${pinned}${edited}<span>${time}</span>${messageReceipt(this.message, this.myUserId, this.peerRead, key => this.t(key))}</div>`;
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
                const data = contentRecord(c);
                const body = typeof data?.body === 'string' ? data.body : data?.text;
                if (typeof body !== 'string' || !body.trim()) continue;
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

    private _renderAvatar(sender: ReturnType<typeof chatPerson>) {
        if (!sender) return nothing;
        if (isGuestSenderId(sender.user_id)) {
            return html`<span class="avatar guest" title=${this._senderDisplayName(sender)}>
                <platform-icon name="user" size="18"></platform-icon>
            </span>`;
        }
        return renderPersonAvatar(this.avatar, sender, {
            profile: { label: sender.name, open: this._onSenderClick },
        });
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
        const slice = this._chatUi.value;
        const selectionMode = slice?.selectionMode && !isOutboxMessage(this.message);
        const messageId = typeof this.message.message_id === 'string' ? this.message.message_id : '';
        const selected = slice && Array.isArray(slice.selectedMessageIds)
            && messageId !== ''
            && slice.selectedMessageIds.includes(messageId);
        const question = !selectionMode && !this.insideThread && typeof this.message.support_thread_id === 'string'
            ? this.message.support_thread_id : null;
        const discussion = typeof this.message.reply_thread_id === 'string' ? this.message.reply_thread_id : '';
        const status = question ? this.t(supportStatusKey(this.message.support_state)) : null;
        const showSenderName = !isOwn && (this.position === 'first' || this.position === 'single');
        const person = isOwn ? null : chatPerson(sender);
        const senderName = sender !== null ? this._senderDisplayName(sender) : '';
        const senderIsGuest = this._isGuestSender(sender);
        const videoError = this._videoRequestMatches() ? this._transcribeVideo.error : null;
        return html`
            <div class="row"
                 @contextmenu=${this._onContextMenu}
                 @pointerdown=${this._onPointerDown}
                 @pointerup=${this._onPointerUp}
                 @pointercancel=${this._onPointerUp}
                 @click=${this._onBubbleClick}
            >
                ${selectionMode ? html`<span class="check"><input type="checkbox" aria-label=${this.t('context_menu.select')} .checked=${!!selected} /></span>` : ''}
                ${!isOwn ? html`<div class="avatar-slot">${this._renderAvatar(person)}</div>` : ''}
                <div class="bubble-stack" ?data-remote-change=${this.arrival}>
                    <div class="bubble">
                        ${showSenderName && senderName ? html`<div class="sender${senderIsGuest ? ' guest' : ''}" @click=${this._onSenderClick}>${senderName}${
                            person?.is_flow_employee && this.channelType !== 'direct' ? employeeBadge(key => this.t(key)) : nothing
                        }</div>` : ''}
                        ${!isOwn && this.message.support_team_reply === true ? html`<span class="team-reply">
                            <platform-icon name="help" size="14"></platform-icon>${this.t('support.team_reply')}
                        </span>` : nothing}
                        ${this._renderForwarded()}
                        ${this._renderReplyQuote()}
                        ${this.message.thread_anchor ? html`<em>${this.t('support.withdrawn')}</em>
                            ${status ? this._renderTailRow(status) : nothing}`
                            : this._renderBlocks(relevant, selectionMode, status)}
                        ${question ? this.replies(question, this.message.thread_activity)
                            : changeHighlight(messageId, discussion, changed => discussion && !selectionMode && !this.insideThread
                                ? this.replies(discussion, null, changed) : html``)}
                        ${this.message.thread_anchor ? nothing : html`<span class="quick-reactions">
                            ${EMOJI_QUICK.map((e) => html`<button type="button"
                                aria-pressed=${String(this.message && myReaction(this.message, this.myUserId) === e)}
                                @click=${(ev: Event) => { ev.stopPropagation(); void this._onReaction(e); }}>${e}</button>`)}
                        </span>`}
                    </div>
                    ${isOwn ? messageDelivery(this.message) : nothing}
                    ${videoError ? html`<div class="reaction-error" role="alert">${videoError}</div>` : nothing}
                    ${this._renderDeleteStatus()}
                    ${this._renderReactionStatus()}
                </div>
            </div>
        `;
    }
}

customElements.define('sync-message-bubble', SyncMessageBubble);
