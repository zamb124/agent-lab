/**
 * sync-call-overlay-modal — полноэкранный оверлей звонка LiveKit (SFU).
 *
 * Полностью соответствует event-канону (`frontend.mdc`, `ui_factories.mdc`,
 * `ui_components.mdc`):
 *   - State через фабрики `useOp`/`useSlice`/`useEvent`/`select`.
 *   - Никаких `localStorage` напрямую, никакого `fetch/httpRequest`.
 *   - Аудионастройки (NS/EC/AGC, camera default, deviceIds) живут в slice
 *     `sync/call_prefs`, persist делает bridge-effect
 *     `sync-call-prefs.effect.js` через `STORAGE_PERSIST_REQUESTED`.
 *
 * Одна плитка на участника. При показе экрана камера остаётся в PiP.
 * Сворачивание сохраняет комнату и потоки до завершения звонка.
 */

import { utcNow } from '@platform/lib/utils/instant.js';
import { formatPlatformTime } from '@platform/lib/utils/format-platform-date.js';
import type { SyncCallPrefsSlice, SyncCallUiSlice, SyncMessagesStoreSlice } from '../events/sync.types.js';
import { TEAM_EVENTS, type TeamState } from '@platform/lib/events/reducers/team.js';
import type { AuthUser } from '@platform/lib/events/reducers/auth.js';
import type { PlatformEvent } from '@platform/lib/events/contract.js';
import { isPlainRecord } from '@platform/lib/events/payload.js';
import type { Track, Room as LkRoom } from 'livekit-client';
import type { SelectController } from '@platform/lib/events/select-controller.js';
import type { OpController, ControllerFor } from '@platform/lib/base/use-resource.js';
import { repeat } from 'lit/directives/repeat.js';
import { html, css, nothing } from 'lit';
import type {CSSResultGroup, PropertyDeclarations, PropertyValues, TemplateResult} from 'lit';
import { PlatformModal } from '@platform/lib/components/glass-modal.js';
import { registerModalKind } from '@platform/lib/utils/modal-registry.js';
import '@platform/lib/components/platform-button.js';
import '@platform/lib/components/platform-icon.js';
import '@platform/lib/components/platform-user-chip.js';
import '@platform/lib/components/platform-switch.js';
import '@platform/lib/components/fields/platform-field.js';
import '@platform/lib/components/platform-spinner.js';
import '@platform/lib/components/platform-empty-state.js';
import { initialsFromName, syncAvatarHueVar } from '../_helpers/sync-hue.js';
import { guestDisplayNameFromSenderId, isGuestSenderId } from '../_helpers/sync-guest-sender.js';
import '@platform/lib/components/platform-elapsed-time.js';
import { getPlatformBrandBootstrap } from '@platform/lib/utils/platform-brand.js';
import {
    SYNC_CALL_ENDED,
    SYNC_CALL_RECORDING_FAILED,
    SYNC_CALL_RECORDING_STARTED,
    SYNC_CALL_RECORDING_STOPPED,
} from '../events/types.js';

type LkModule = typeof import('livekit-client');
type LkTrack = Track;
type LkVideoEl = HTMLVideoElement & { _pipTrackId?: string };

interface EmployeeState {
    takingNote: boolean;
    notesId: string | undefined;
    notesCount: number;
    createdCount: number;
    replyId: string | undefined;
    requesterSid: string | undefined;
    phase: string;
    speaker: string;
}

function employeeState(metadata: string | undefined, callId: string): EmployeeState | null {
    if (!metadata?.startsWith('{')) return null;
    try {
        const value: unknown = JSON.parse(metadata);
        if (isPlainRecord(value) && value.kind === 'flow_employee' && value.call_id === callId
            && typeof value.phase === 'string' && typeof value.speaker === 'string') {
            return {
                phase: value.phase, speaker: value.speaker,
                takingNote: value.taking_note === true,
                createdCount: typeof value.created_count === 'number' && Number.isSafeInteger(value.created_count)
                    && value.created_count > 0 ? value.created_count : 0,
                notesCount: typeof value.notes_count === 'number' ? value.notes_count : 0,
                notesId: typeof value.notes_id === 'string' ? value.notes_id : undefined,
                replyId: typeof value.reply_id === 'string' ? value.reply_id : undefined,
                requesterSid: typeof value.requester_sid === 'string' ? value.requester_sid : undefined,
            };
        }
    } catch (error) {
        if (!(error instanceof SyntaxError)) throw error;
    }
    return null;
}

interface CallOverlayTile {
    employee: EmployeeState | null;
    participantIdentity: string;
    isLocal: boolean;
    track: LkTrack | null;
    isScreen: boolean;
    micMuted: boolean;
}

interface DeviceListEntry { deviceId: string; label: string }
type DeviceLists = Record<'audioinput' | 'videoinput' | 'audiooutput', DeviceListEntry[]>;

/** Document Picture-in-Picture API (Chromium), нет в DOM-lib. */
interface DocumentPipApi {
    window?: Window | null;
    requestWindow(options?: Record<string, unknown>): Promise<Window>;
}

function isDocumentPipApi(value: unknown): value is DocumentPipApi {
    return isPlainRecord(value) && typeof value.requestWindow === 'function';
}

function _documentPipApi(): DocumentPipApi | undefined {
    if (typeof window === 'undefined' || !('documentPictureInPicture' in window)) return undefined;
    const pip = window.documentPictureInPicture;
    return isDocumentPipApi(pip) ? pip : undefined;
}

function isSyncCallUiState(value: unknown): value is SyncCallUiSlice {
    return isPlainRecord(value)
        && typeof value.overlayMinimized === 'boolean'
        && typeof value.overlayChatOpen === 'boolean'
        && typeof value.recordingStatus === 'string'
        && isPlainRecord(value.activeCallChannels);
}

function isSyncCallPrefsState(value: unknown): value is SyncCallPrefsSlice {
    return isPlainRecord(value)
        && typeof value.cameraEnabled === 'boolean'
        && typeof value.hydrated === 'boolean'
        && isPlainRecord(value.deviceIds);
}

function isSyncMessagesState(value: unknown): value is SyncMessagesStoreSlice {
    return isPlainRecord(value) && isPlainRecord(value.byChannelId);
}

function errorMessage(err: unknown): string | null {
    if (!isPlainRecord(err) || typeof err.message !== 'string') return null;
    return err.message;
}

function recordOrNull(value: unknown): Record<string, unknown> | null {
    return isPlainRecord(value) ? value : null;
}

function isLkVideo(value: Element | null): value is LkVideoEl {
    return value instanceof HTMLVideoElement;
}

function isPictureInPictureAction(action: string): action is MediaSessionAction {
    return action === 'enterpictureinpicture';
}

const SCROLL_TOP_THRESHOLD = 60;
const COPY_LINK_FEEDBACK_MS = 2000;

function _canUseMediaDevices() {
    if (typeof navigator === 'undefined') return false;
    const md = navigator.mediaDevices;
    return md !== null && md !== undefined && typeof md.getUserMedia === 'function';
}

export class SyncCallOverlayModal extends PlatformModal {
    static modalKind = 'sync.call_overlay';
    static i18nNamespace = 'sync';

    static override properties: PropertyDeclarations = {
        ...PlatformModal.properties,
        callId: { type: String },
        callType: { type: String },
        channelId: { type: String },
        /** Предзагруженные учётные данные LiveKit после гостевого join_accept (без sync/call_token). */
        livekitToken: { type: String },
        livekitUrl: { type: String },
        participantNames: { type: Object },
        /** LiveKit participant_identity из JoinResponse, для чата и подписей «Вы». */
        participantIdentity: { type: String },
        _status: { state: true },
        _error: { state: true },
        _tiles: { state: true },
        _speakers: { state: true },
        _micBusy: { state: true },
        _camBusy: { state: true },
        _reconnecting: { state: true },
        _micMuted: { state: true },
        _camOff: { state: true },
        _screenOn: { state: true },
        _devicesMenuOpen: { state: true },
        _moreMenuOpen: { state: true },
        _employeesOpen: { state: true },
        /** Узкая ширина: запись и устройства только в меню «⋯». */
        _controlsCompact: { state: true },
        _participantMenuParticipantIdentity: { state: true },
        _deviceLists: { state: true },
        _audioOutputSupported: { state: true },
        _fullscreenTileKey: { state: true },
        _copyLinkFeedback: { state: true },
        _chatInput: { state: true },
        _chatSending: { state: true },
        /** Пользователь свернул плавающую панель «камера при демонстрации экрана» (трек не гасим). */
        _sharePipDismissed: { state: true },
    };
    declare callId: string;
    declare callType: string;
    declare channelId: string;
    declare livekitToken: string;
    declare livekitUrl: string;
    declare participantNames: Record<string, unknown> | null;
    declare participantIdentity: string;
    declare _status: string;
    declare _error: string | null;
    declare _tiles: CallOverlayTile[];
    declare _speakers: Set<string>;
    declare _micBusy: boolean;
    declare _camBusy: boolean;
    declare _reconnecting: boolean;
    private _connectedAt = 0;
    declare _micMuted: boolean;
    declare _camOff: boolean;
    declare _screenOn: boolean;
    declare _devicesMenuOpen: boolean;
    declare _moreMenuOpen: boolean;
    declare _employeesOpen: boolean;
    declare _controlsCompact: boolean;
    declare _participantMenuParticipantIdentity: string | null;
    declare _deviceLists: DeviceLists;
    declare _audioOutputSupported: boolean;
    declare _fullscreenTileKey: string | null;
    declare _copyLinkFeedback: boolean;
    declare _chatInput: string;
    declare _chatSending: boolean;
    declare _sharePipDismissed: boolean;

    static override styles: CSSResultGroup = [
        ...(PlatformModal.styles ? [PlatformModal.styles] : []),
        css`
            :host {
                position: fixed;
                inset: 0;
                z-index: var(--z-modal);
                background:
                    radial-gradient(ellipse at 50% 0%, color-mix(in srgb, var(--accent) 14%, transparent), transparent 72%),
                    var(--sync-call-bg);
                color: var(--sync-call-text);
                box-sizing: border-box;
                overflow: hidden;
                touch-action: manipulation;
                --call-gap: var(--space-3);
                --call-speaker: color-mix(in srgb, var(--success) 62%, var(--sync-call-text));
                --call-ctrl-size: 52px;
            }
            :host([open]), :host([closing]) {
                display: flex !important;
                flex-direction: column;
                width: 100%;
                height: 100%;
                max-width: none;
                min-height: 0;
                z-index: var(--platform-modal-layer-z, var(--z-modal)) !important;
                box-sizing: border-box;
                padding: var(--platform-safe-top) var(--platform-safe-right)
                    var(--platform-safe-bottom) var(--platform-safe-left) !important;
            }
            :host([data-minimized]) {
                display: none !important;
            }
            @media (prefers-reduced-motion: no-preference) {
                :host([open]) {
                    transition: opacity var(--motion-duration-enter) var(--motion-ease-decelerate);
                }
                @starting-style { :host([open]) { opacity: 0; } }
                :host([closing]) {
                    opacity: 0;
                    pointer-events: none;
                    transition: opacity var(--motion-duration-exit) var(--motion-ease-accelerate);
                }
            }

            .header {
                position: relative;
                z-index: 10000;
                isolation: isolate;
                flex-shrink: 0;
                display: flex;
                align-items: center;
                justify-content: space-between;
                padding: var(--space-2);
                color: var(--sync-call-text-subtle);
                font-size: var(--text-sm);
                pointer-events: auto;
            }
            .header-left, .header-right {
                display: inline-flex;
                align-items: center;
                gap: var(--space-2);
            }
            .header .ctrl platform-icon {
                pointer-events: none;
            }
            .header .header-right .ctrl.header-icon-btn {
                width: 36px;
                height: 36px;
                min-width: 36px;
                min-height: 36px;
                flex-shrink: 0;
                touch-action: manipulation;
                -webkit-tap-highlight-color: transparent;
            }
            .status-dot {
                width: 8px;
                height: 8px;
                border-radius: 50%;
                background: var(--success);
                display: inline-block;
                box-shadow: 0 0 0 4px color-mix(in srgb, var(--success) 15%, transparent);
            }
            .header-left {
                font-variant-numeric: tabular-nums;
                color: var(--sync-call-text);
                font-weight: var(--font-semibold);
            }
            .people {
                display: inline-flex;
                align-items: center;
                gap: var(--space-1);
                font-variant-numeric: tabular-nums;
                padding: 0 var(--space-2);
            }
            .reconnecting {
                position: absolute;
                top: var(--space-3);
                left: 50%;
                translate: -50% 0;
                padding: var(--space-2) var(--space-4);
                background: var(--sync-call-panel);
                border-radius: 100px;
                z-index: 80;
                white-space: nowrap;
            }
            .connecting {
                position: absolute;
                inset: 0;
                display: grid;
                place-content: center;
                justify-items: center;
                gap: var(--space-6);
                color: var(--sync-call-text);
                font-weight: var(--font-semibold);
            }
            .signal {
                position: relative;
                display: grid;
                place-items: center;
                width: clamp(56px, 16vmin, 96px);
                aspect-ratio: 1;
                border-radius: 50%;
                background: linear-gradient(145deg, color-mix(in srgb, var(--accent) 50%, var(--sync-call-panel)), var(--sync-call-surface));
                box-shadow: inset 0 0 0 1px var(--sync-call-border-strong);
            }
            .signal::before, .signal::after {
                position: absolute;
                content: '';
                inset: 0;
                border: 1px solid var(--sync-call-border-strong);
                border-radius: inherit;
            }
            @media (prefers-reduced-motion: no-preference) {
                .signal::before, .signal::after {
                    animation: call-signal var(--motion-duration-loading) var(--motion-ease-standard) infinite;
                }
                .signal::after { animation-delay: calc(-0.5 * var(--motion-duration-loading)); }
            }
            @keyframes call-signal {
                from { opacity: 1; transform: scale(1); }
                to { opacity: 0; transform: scale(1.7); }
            }
            .recording-badge {
                display: inline-flex;
                align-items: center;
                gap: 6px;
                color: var(--error);
                font-size: var(--text-xs);
                font-weight: 800;
                letter-spacing: 0.08em;
                text-transform: uppercase;
            }
            .recording-dot {
                width: 10px;
                height: 10px;
                border-radius: 50%;
                background: var(--error);
            }

            .stage {
                flex: 1 1 0;
                min-height: 0;
                position: relative;
                display: flex;
                overflow: hidden;
            }
            .video-grid {
                flex: 1;
                min-height: 0;
                min-width: 0;
                display: grid;
                gap: var(--space-2);
                padding: 0 var(--space-2);
                grid-auto-rows: minmax(0, 1fr);
                grid-template-columns: repeat(2, minmax(0, 1fr));
                overflow-y: auto;
                overscroll-behavior: contain;
            }
            .video-grid.one { grid-template-columns: minmax(0, 1fr); }
            .video-grid.trio .tile:first-child { grid-column: 1 / -1; }
            @media (orientation: landscape) and (max-height: 520px) {
                .video-grid.trio { grid-template-columns: repeat(3, minmax(0, 1fr)); }
                .video-grid.trio .tile:first-child { grid-column: auto; }
            }
            .video-grid.many {
                grid-template-columns: repeat(auto-fit, minmax(min(100%, clamp(136px, 30vw, 320px)), 1fr));
                grid-auto-rows: minmax(144px, 1fr);
            }
            @media (orientation: portrait) {
                .video-grid.two { grid-template-columns: minmax(0, 1fr); }
            }
            .tile {
                position: relative;
                min-width: 0;
                min-height: 0;
                background:
                    radial-gradient(ellipse at 50% 40%, hsl(var(--sync-avatar-h) 52% 52% / 0.18), transparent 78%),
                    var(--sync-call-surface);
                border-radius: var(--radius-2xl);
                overflow: hidden;
                isolation: isolate;
                display: grid;
                place-items: center;
                container-type: size;
            }
            .tile::after {
                content: '';
                position: absolute;
                inset: 0;
                pointer-events: none;
                border-radius: inherit;
                box-shadow: inset 0 0 0 2px var(--call-speaker);
                opacity: 0;
                z-index: 1;
            }
            .tile.speaking::after { opacity: 1; }
            .tile.screen { background: var(--sync-call-tile); }
            .tile video {
                position: absolute;
                inset: 0;
                width: 100%;
                height: 100%;
                object-fit: cover;
                opacity: 0;
                pointer-events: none;
            }
            .tile video.playing { opacity: 1; }
            .tile video.self { transform: scaleX(-1); }
            .tile.screen video { object-fit: contain; }
            @container (aspect-ratio < 3/5) {
                .tile video { object-fit: contain; }
            }
            @media (prefers-reduced-motion: no-preference) {
                .tile::after, .tile video {
                    transition: opacity var(--motion-duration-enter) var(--motion-ease-standard);
                }
                .ctrl:active:not(:disabled) { transform: scale(0.94); }
            }
            .tile:is(:fullscreen, :-webkit-full-screen) {
                width: 100%;
                height: 100%;
                aspect-ratio: auto;
                border-radius: 0;
            }
            .tile:is(:fullscreen, :-webkit-full-screen) video {
                object-fit: contain;
                pointer-events: auto;
            }

            .avatar {
                width: clamp(48px, 30cqmin, 124px);
                aspect-ratio: 1;
                border-radius: 50%;
                display: grid;
                place-items: center;
                background: linear-gradient(145deg, hsl(var(--sync-avatar-h) 45% 48%), hsl(var(--sync-avatar-h) 50% 28%));
                box-shadow: inset 0 0 0 1px var(--sync-call-border-strong), 0 0 0 7px var(--sync-call-surface);
                color: var(--sync-call-text);
                font-weight: var(--font-semibold);
                font-size: clamp(18px, 10cqmin, 42px);
            }
            .name {
                position: absolute;
                left: var(--space-3);
                bottom: var(--space-3);
                display: inline-flex;
                align-items: center;
                gap: 6px;
                padding: 6px 10px;
                box-sizing: border-box;
                max-width: calc(100% - 2 * var(--space-3));
                background: color-mix(in srgb, var(--sync-call-tile) 72%, transparent);
                color: var(--sync-call-text);
                font-size: var(--text-xs);
                border-radius: 999px;
                pointer-events: auto;
            }
            .name > platform-icon { flex: none; }
            .participant-name {
                min-width: 0;
                overflow: hidden;
                white-space: nowrap;
                text-overflow: ellipsis;
            }
            .crown { display: inline-flex; color: var(--warning); }
            .tile-btn {
                position: absolute;
                width: 34px;
                height: 34px;
                border-radius: var(--radius-md);
                border: none;
                background: color-mix(in srgb, var(--sync-call-tile) 55%, transparent);
                color: var(--sync-call-text);
                cursor: pointer;
                display: inline-flex;
                align-items: center;
                justify-content: center;
                z-index: 50;
                pointer-events: auto;
                transition: background var(--motion-duration-micro);
            }
            .tile-btn:hover { background: color-mix(in srgb, var(--sync-call-tile) 78%, transparent); }
            .tile-btn.active { background: var(--accent); }
            .tile-fs { top: var(--space-2); right: var(--space-2); }
            .tile-actions { top: var(--space-2); left: var(--space-2); }
            .tile-action-menu {
                position: absolute;
                top: 46px;
                left: var(--space-2);
                width: min(220px, 100% - 2 * var(--space-2));
                box-sizing: border-box;
                overflow: auto;
                max-height: calc(100% - 50px);
                padding: var(--space-1);
                background: var(--sync-call-panel-strong);
                border: 1px solid var(--sync-call-border-strong);
                border-radius: var(--radius-lg);
                z-index: 60;
            }
            .tile-action-menu button {
                width: 100%;
                padding: 8px 10px;
                background: transparent;
                border: none;
                border-radius: var(--radius-md);
                color: var(--sync-call-text);
                text-align: left;
                cursor: pointer;
                font-size: var(--text-sm);
            }
            .tile-action-menu button:hover { background: var(--sync-call-surface-strong); }

            .chat-panel {
                position: absolute;
                top: var(--space-4);
                right: calc(var(--space-4) + var(--platform-launcher-inline-end-inset, 0px));
                bottom: var(--space-4);
                width: min(360px, calc(100vw - var(--space-8)));
                background: var(--sync-call-panel-strong);
                border: 1px solid var(--sync-call-border);
                border-radius: var(--radius-2xl);
                display: flex;
                flex-direction: column;
                z-index: 130;
            }
            .chat-header {
                display: flex;
                align-items: center;
                justify-content: space-between;
                gap: var(--space-2);
                padding: var(--space-3);
                border-bottom: 1px solid var(--sync-call-border);
                color: var(--sync-call-text);
                font-weight: var(--font-semibold);
            }
            .chat-close {
                width: 30px; height: 30px;
                border: 1px solid var(--sync-call-border-strong);
                background: var(--sync-call-surface);
                color: var(--sync-call-text);
                border-radius: 50%;
                cursor: pointer;
                display: inline-flex;
                align-items: center;
                justify-content: center;
            }
            .chat-list {
                flex: 1;
                min-height: 0;
                overflow-y: auto;
                padding: var(--space-3);
                display: flex;
                flex-direction: column;
                gap: var(--space-2);
            }
            .chat-empty {
                text-align: center;
                color: var(--sync-call-text-subtle);
                font-size: var(--text-xs);
                padding: var(--space-3);
            }
            .chat-item {
                background: var(--sync-call-surface);
                border: 1px solid var(--sync-call-border);
                border-radius: var(--radius-md);
                padding: 8px 10px;
                color: var(--sync-call-text);
            }
            .chat-item.self {
                background: color-mix(in srgb, var(--accent) 22%, transparent);
                border-color: color-mix(in srgb, var(--accent) 42%, transparent);
            }
            .chat-meta {
                display: flex;
                justify-content: space-between;
                gap: 6px;
                margin-bottom: 4px;
                font-size: 11px;
                color: var(--sync-call-text-subtle);
            }
            .chat-text {
                margin: 0;
                white-space: pre-wrap;
                word-break: break-word;
                color: var(--sync-call-text);
                font-size: var(--text-sm);
                line-height: 1.4;
            }
            .chat-delivery {
                margin: 6px 0 0;
                font-size: var(--text-xs);
                line-height: 1.35;
                color: var(--sync-call-text-subtle);
            }
            .chat-older-status,
            .chat-older-error {
                margin: 0;
                text-align: center;
                font-size: var(--text-xs);
                line-height: 1.35;
            }
            .chat-older-status { color: var(--sync-call-text-subtle); }
            .chat-older-error { color: var(--error); }
            .chat-delivery-failed {
                color: var(--error);
                display: flex;
                flex-direction: column;
                align-items: flex-start;
                gap: 2px;
            }
            .chat-item.self .chat-delivery-failed { align-items: flex-end; }
            .chat-retry {
                align-self: flex-end;
                margin: 0;
                padding: 0;
                border: none;
                background: transparent;
                color: var(--error);
                font: inherit;
                font-weight: 600;
                cursor: pointer;
            }
            .chat-composer {
                border-top: 1px solid var(--sync-call-border);
                padding: var(--space-2) var(--space-3);
                display: flex;
                gap: var(--space-2);
                align-items: flex-end;
            }
            .chat-input {
                flex: 1;
                min-height: 36px;
                max-height: 120px;
                padding: 8px 10px;
                border-radius: var(--radius-md);
                border: 1px solid var(--sync-call-border-strong);
                background: var(--sync-call-surface);
                color: var(--sync-call-text);
                font: inherit;
                font-size: var(--text-sm);
                resize: none;
                outline: none;
            }
            .chat-input:focus { border-color: var(--accent); }
            .chat-send {
                display: inline-flex;
                align-items: center;
                justify-content: center;
                width: 36px;
                height: 36px;
                padding: 0;
                border: none;
                border-radius: var(--radius-full);
                background: var(--accent);
                color: var(--text-on-accent);
                cursor: pointer;
                flex-shrink: 0;
                box-shadow: 0 2px 8px var(--accent-subtle);
                transition: transform var(--motion-duration-micro), background var(--motion-duration-micro), box-shadow var(--motion-duration-micro);
            }
            .chat-send:hover { transform: translateY(-1px); background: var(--accent-hover); }
            .chat-send:active { transform: translateY(0); }
            .chat-send:disabled { opacity: 0.5; cursor: default; transform: none; box-shadow: none; }

            .controls {
                display: flex;
                align-self: center;
                flex: none;
                position: relative;
                align-items: center;
                justify-content: center;
                margin: var(--space-3) auto var(--space-2);
                padding: var(--space-2);
                max-width: 100%;
                box-sizing: border-box;
                background: var(--sync-call-panel-strong);
                border: 1px solid var(--sync-call-border);
                border-radius: 999px;
                gap: var(--call-gap);
            }
            .slot-left, .slot-right, .slot-center {
                display: inline-flex;
                align-items: center;
                gap: var(--call-gap);
            }
            .controls--compact .slot-left { display: none; }

            .ctrl {
                width: var(--call-ctrl-size);
                height: var(--call-ctrl-size);
                min-width: var(--call-ctrl-size);
                min-height: var(--call-ctrl-size);
                flex-shrink: 0;
                border-radius: 50%;
                border: none;
                background: var(--sync-call-surface-strong);
                color: var(--sync-call-text);
                cursor: pointer;
                display: inline-flex;
                align-items: center;
                justify-content: center;
                transition: var(--motion-transition-interactive);
            }
            .ctrl:where(:hover:not(:disabled)) { background: var(--sync-call-border-strong); }
            .ctrl.active {
                background: var(--sync-call-text);
                color: var(--sync-call-tile);
            }
            .ctrl[disabled] { opacity: 0.54; cursor: not-allowed; }
            .ctrl[aria-expanded="true"]:not(.chat-active) { background: var(--sync-call-border-strong); }
            button:focus-visible {
                outline: 2px solid var(--sync-call-text);
                outline-offset: 2px;
            }
            .ctrl.hangup, .ctrl.recording-active {
                background: var(--platform-btn-danger-bg);
                color: var(--platform-btn-danger-text);
            }
            .ctrl.hangup:hover:not(:disabled), .ctrl.recording-active:hover:not(:disabled) {
                background: var(--platform-btn-danger-bg-hover);
            }
            .ctrl.recording-active {
                box-shadow: 0 0 0 3px color-mix(in srgb, var(--error) 35%, transparent);
            }
            .ctrl.chat-active {
                background: var(--accent);
                color: var(--text-on-accent);
            }
            .ctrl.login-in-call {
                width: auto;
                min-width: 36px;
                padding: 0 10px;
                font-size: var(--text-xs);
                white-space: nowrap;
            }

            .menu {
                position: absolute;
                bottom: calc(100% + var(--space-2));
                box-sizing: border-box;
                width: min(320px, 100%);
                max-height: calc(100dvh - 144px - env(safe-area-inset-top) - env(safe-area-inset-bottom));
                overflow: auto;
                overscroll-behavior: contain;
                padding: var(--space-2);
                background: var(--sync-call-panel-strong);
                border: 1px solid var(--sync-call-border-strong);
                border-radius: var(--radius-lg);
                color: var(--sync-call-text);
                z-index: 100;
            }
            .menu.employee-list {
                inset: 100% var(--space-2) auto auto;
                width: min(340px, 100% - 2 * var(--space-2));
                padding: var(--space-4);
                font-size: var(--text-sm);
            }
            .employee-list p, .employee-phase { color: var(--sync-call-text-subtle); font-size: var(--text-xs); }
            .employee-row, .employee-actions { display: flex; align-items: center; gap: var(--space-2); }
            .employee-row { justify-content: space-between; min-height: 48px; }
            .employee-row platform-user-chip {
                min-width: 0;
                overflow: hidden;
                --text-primary: var(--sync-call-text);
                --text-tertiary: var(--sync-call-text-subtle);
            }
            .employee-receipt {
                display: inline-flex;
                align-items: center;
                gap: var(--space-1);
                color: var(--call-speaker);
                font-weight: var(--font-semibold);
                font-variant-numeric: tabular-nums;
            }
            .employee-phase {
                display: grid;
                justify-items: center;
                align-content: center;
                min-height: 2.8em;
                line-height: 1.4;
                max-width: calc(100cqw - 2 * var(--space-2));
                white-space: nowrap;
            }
            .employee-phase > span {
                max-width: 100%;
                min-width: 0;
                overflow: hidden;
                text-overflow: ellipsis;
            }
            @container (height < 165px) {
                .employee-phase { min-height: 1.4em; }
                .employee-receipt + span { display: none; }
            }
            @media (prefers-reduced-motion: no-preference) {
                .employee-body .avatar:is([data-phase="transcribing"], [data-phase="thinking"], [data-phase="synthesizing"], [data-phase="queued"]) {
                    animation: employee-wait 1.4s ease-in-out infinite alternate;
                }
                .employee-body .avatar:is([data-phase="listening"], [data-phase="speaking"])::after {
                    content: "";
                    position: absolute;
                    inset: -4px;
                    border: 2px solid var(--call-speaker);
                    border-radius: inherit;
                    pointer-events: none;
                    animation: employee-pulse 1.6s ease-out infinite;
                }
                @keyframes employee-pulse {
                    from { opacity: .7; transform: scale(1); }
                    to { opacity: 0; transform: scale(1.24); }
                }
                @keyframes employee-wait {
                    from { opacity: 0.72; transform: scale(.95); }
                    to { opacity: 1; transform: scale(1); }
                }
            }
            .employee-body {
                display: grid;
                width: 100cqw;
                grid-template-columns: minmax(0, 1fr);
                justify-items: center;
                align-content: center;
                gap: var(--space-2);
                padding-bottom: 32px;
                max-width: 100%;
            }
            .employee-body .avatar { position: relative; overflow: visible; width: clamp(40px, 22cqmin, 96px); font-size: clamp(16px, 8cqmin, 36px); }
            .employee-body .avatar:is([data-phase="listening"], [data-phase="speaking"]) {
                box-shadow: 0 0 0 3px var(--call-speaker);
            }
            .employee-actions { --call-ctrl-size: 40px; min-height: var(--call-ctrl-size); }
            .employee-actions .employee-note[data-filled] { color: var(--call-speaker); }
            .employee-actions .employee-ask, .header .ctrl.employee-picker[aria-expanded="true"] {
                color: var(--sync-call-tile);
                background: var(--sync-call-text);
            }
            .ai-mark {
                display: inline-flex;
                align-items: center;
                gap: var(--space-1);
                padding: 2px var(--space-2);
                border-radius: var(--radius-full);
                background: color-mix(in srgb, var(--call-speaker) 18%, transparent);
                color: var(--call-speaker);
                font-size: var(--text-xs);
                line-height: 1.35;
            }
            @container (width < 220px) {
                .name {
                    left: var(--space-1);
                    max-width: calc(100% - 2 * var(--space-1));
                    gap: var(--space-1);
                    padding: 4px 6px;
                }
                .ai-mark { padding-inline: var(--space-1); }
            }
            @container (height < 192px) {
                .employee-body .avatar { display: none; }
                .employee-body { gap: var(--space-1); padding-bottom: 26px; }
                .name {
                    bottom: var(--space-1);
                    padding-block: 2px;
                }
            }
            @media (max-width: 360px) {
                .header-right:has(.employee-picker) .people { display: none; }
            }
            .menu.left { left: 0; }
            .menu.right { right: 0; }
            .menu-toggle-row {
                display: flex;
                align-items: center;
                justify-content: space-between;
                gap: var(--space-3);
                padding: 8px 4px;
                font-size: var(--text-sm);
                color: var(--sync-call-text);
            }
            .menu-toggle-label {
                flex: 1;
                min-width: 0;
                line-height: 1.3;
            }
            .menu-toggle-row platform-switch {
                flex-shrink: 0;
            }
            .menu-toggle-row + .menu-toggle-row { border-top: 1px solid var(--sync-call-border); }
            .menu-section-title {
                padding: 6px 4px;
                font-size: var(--text-xs);
                color: var(--sync-call-text-subtle);
                text-transform: uppercase;
                letter-spacing: 0.06em;
            }
            .menu-hint {
                margin: 0 0 var(--space-3);
                padding: var(--space-2) var(--space-3);
                font-size: var(--text-xs);
                line-height: 1.45;
                color: var(--warning);
                background: color-mix(in srgb, var(--warning) 12%, transparent);
                border: 1px solid color-mix(in srgb, var(--warning) 35%, transparent);
                border-radius: var(--radius-md);
            }

            /* platform-field в оверлее всегда на тёмном фоне; без локальных токенов текст enum — цвет light-theme. */
            .menu platform-field,
            .menu-devices-inline platform-field {
                display: block;
                margin-bottom: var(--space-2);
                --text-primary: color-mix(in srgb, var(--sync-call-text) 95%, transparent);
                --text-secondary: color-mix(in srgb, var(--sync-call-text) 65%, transparent);
                --text-tertiary: color-mix(in srgb, var(--sync-call-text) 55%, transparent);
                --glass-solid-medium: var(--sync-call-panel-strong);
                --glass-solid-subtle: color-mix(in srgb, var(--sync-call-text) 10%, transparent);
                --glass-border-subtle: var(--sync-call-border-strong);
                --accent-subtle: color-mix(in srgb, var(--accent) 28%, transparent);
            }

            .error-bar {
                padding: var(--space-2) var(--space-6);
                color: var(--error);
                background: color-mix(in srgb, var(--error) 32%, transparent);
                font-size: var(--text-xs);
                text-align: center;
            }

            .center-state {
                flex: 1;
                display: flex;
                flex-direction: column;
                align-items: center;
                justify-content: center;
                gap: var(--space-3);
                color: var(--sync-call-text-subtle);
            }

            .local-share-pip {
                position: absolute;
                top: var(--space-4);
                right: var(--space-4);
                z-index: 120;
                display: flex;
                flex-direction: column;
                align-items: stretch;
                gap: var(--space-2);
                width: min(200px, 38vw);
                padding: var(--space-2);
                border-radius: var(--radius-lg);
                background: var(--sync-call-panel);
                border: 1px solid var(--sync-call-border-strong);
                box-shadow: 0 8px 32px color-mix(in srgb, var(--sync-call-tile) 45%, transparent);
                pointer-events: auto;
            }
            .local-share-pip video {
                width: 100%;
                aspect-ratio: 16 / 9;
                border-radius: var(--radius-md);
                background: var(--sync-call-tile-alt);
                object-fit: cover;
                display: block;
            }
            .local-share-pip-actions {
                display: flex;
                flex-wrap: wrap;
                gap: 6px;
                justify-content: flex-end;
            }
            .local-share-pip-actions button {
                min-width: 36px;
                height: 36px;
                padding: 0 8px;
                border-radius: var(--radius-md);
                border: none;
                background: var(--sync-call-surface-strong);
                color: var(--sync-call-text);
                cursor: pointer;
                display: inline-flex;
                align-items: center;
                justify-content: center;
            }
            .local-share-pip-actions button:hover {
                background: var(--sync-call-surface-strong);
            }
            .local-share-pip-restore {
                position: absolute;
                top: var(--space-4);
                right: var(--space-4);
                z-index: 119;
                padding: 8px 12px;
                border-radius: var(--radius-md);
                border: 1px solid var(--sync-call-border-strong);
                background: var(--sync-call-panel);
                color: var(--sync-call-text);
                font-size: var(--text-xs);
                cursor: pointer;
            }
            .local-share-pip-restore:hover {
                background: var(--sync-call-panel-strong);
            }
            .local-share-pip--controls-only {
                width: auto;
                min-width: min(200px, 38vw);
            }
            .local-share-pip--controls-only .local-share-pip-actions {
                justify-content: center;
            }

            @media (max-width: 640px) {
                .chat-panel {
                    top: auto;
                    left: var(--space-2);
                    right: var(--space-2);
                    bottom: var(--space-2);
                    width: auto;
                    max-height: min(100% - 2 * var(--space-2), 420px);
                }
            }

            .controls--compact {
                --call-ctrl-size: var(--control-height);
                --call-gap: clamp(var(--space-1), 100vw - 340px, var(--space-2));
                padding: 6px;
                margin-top: var(--space-2);
            }
            @media (max-width: 640px), (max-height: 440px) {
                .header { padding-inline-start: var(--space-3); }
                .header-right { gap: var(--space-1); }
                .people { padding: 0 var(--space-1); }
                .video-grid { padding: 0 var(--space-2); }
                .tile { border-radius: var(--radius-xl); }
                .ctrl.login-in-call { height: 36px; min-height: 36px; border-radius: 999px; }
            }
            @media (max-height: 440px) {
                .controls { --call-ctrl-size: 44px; padding: var(--space-1); margin-top: var(--space-2); }
            }
            .menu-row-btn {
                display: flex;
                align-items: center;
                gap: 10px;
                width: 100%;
                margin: 0 0 var(--space-2);
                padding: 10px 12px;
                border: none;
                border-radius: var(--radius-md);
                background: var(--sync-call-surface);
                color: var(--sync-call-text);
                font: inherit;
                font-size: var(--text-sm);
                text-align: left;
                cursor: pointer;
            }
            .menu-row-btn:hover {
                background: var(--sync-call-surface-strong);
            }
            .menu-row-btn[disabled] {
                color: var(--sync-call-text-subtle);
                cursor: not-allowed;
            }
            .menu-row-btn.recording-active {
                background: color-mix(in srgb, var(--error) 35%, transparent);
            }
            .menu-row-btn span {
                flex: 1;
                min-width: 0;
            }
            .menu-devices-inline {
                margin: 0 0 var(--space-3);
                padding: 0 4px var(--space-2);
                border-bottom: 1px solid var(--sync-call-border);
            }
        `,
    ];
    private _tokenOp: OpController;
    private _statusOp: OpController;
    private _hangupOp: OpController;
    private _recordingStartOp: OpController;
    private _recordingStopOp: OpController;
    private _team: SelectController<TeamState>;
    private _employeeInviteOp: OpController;
    private readonly _invitingEmployees = new Set<string>();
    private _adminTransferOp: OpController;
    private _linkCreateOp: OpController;
    private _sendMessageOp: OpController;
    private _loadOlderOp: OpController;
    private _callUi: ControllerFor<'sync/call_ui'>;
    private _callPrefs: ControllerFor<'sync/call_prefs'>;
    private _messagesStore: ControllerFor<'sync/messages_store'>;
    private _callUiSel: SelectController<SyncCallUiSlice | undefined>;
    private _prefsSel: SelectController<SyncCallPrefsSlice | undefined>;
    private _messagesSel: SelectController<SyncMessagesStoreSlice | undefined>;
    private _authUserSel: SelectController<AuthUser | null>;
    private _authStatusSel: SelectController<string>;
    private _pipDocWindowRef: Window | null;
    private _pipDocVideoEl: LkVideoEl | null;
    private _room: LkRoom | null;
    private _lk: LkModule | null;
    private readonly _audio = new Map<Track, HTMLMediaElement>();
    private readonly _video = new Map<HTMLVideoElement, Track>();
    private _copyLinkTimer: number | null;
    private _minimizeDeferTimer: number | null;
    private _suppressHangupUntil: number;
    private _roomConnectRequestId: number;
    private _mqlCompact: MediaQueryList | null = null;
    private _onMqlCompactChange: (() => void) | null = null;
    private _onHostMinimizePointerCapture: (e: Event) => void;

    constructor() {
        super();
        this.callId = '';
        this.callType = 'video';
        this.channelId = '';
        this.livekitToken = '';
        this.livekitUrl = '';
        this.participantNames = null;
        this.participantIdentity = '';
        this._status = 'connecting';
        this._error = null;
        this._tiles = [];
        this._micMuted = true;
        this._camOff = true;
        this._screenOn = false;
        this._devicesMenuOpen = false;
        this._employeesOpen = false;
        this._moreMenuOpen = false;
        this._controlsCompact = typeof window !== 'undefined' && typeof window.matchMedia === 'function'
            ? window.matchMedia('(max-width: 640px)').matches
            : false;
        this._participantMenuParticipantIdentity = null;
        this._deviceLists = { audioinput: [], videoinput: [], audiooutput: [] };
        this._audioOutputSupported = typeof HTMLMediaElement !== 'undefined'
            && 'setSinkId' in HTMLMediaElement.prototype;
        this._fullscreenTileKey = null;
        this._copyLinkFeedback = false;
        this._chatInput = '';
        this._chatSending = false;
        this._sharePipDismissed = false;
        /** Окно Document Picture-in-Picture (всегда поверх; видно при другой вкладке / не-браузерном шаринге). */
        this._pipDocWindowRef = null;
        /** `<video>` внутри окна Document PiP; если задано — дублирующая панель в оверлее не показывается. */
        this._pipDocVideoEl = null;

        this._room = null;
        this._lk = null;
        this._speakers = new Set();
        this._micBusy = false;
        this._camBusy = false;
        this._reconnecting = false;
        this._copyLinkTimer = null;
        this._minimizeDeferTimer = null;
        /** После тапа «свернуть» игнорировать сброс, пока не закончится жест (ложный hit на трубку). */
        this._suppressHangupUntil = 0;
        this._roomConnectRequestId = 0;

        this._tokenOp = this.useOp('sync/call_token');
        this._statusOp = this.useOp('sync/call_status');
        this._hangupOp = this.useOp('sync/calls_hangup');
        this._recordingStartOp = this.useOp('sync/calls_recording_start');
        this._recordingStopOp = this.useOp('sync/calls_recording_stop');
        this._team = this.select(s => s.team);
        this._employeeInviteOp = this.useOp('sync/calls_employee_invite');
        this._adminTransferOp = this.useOp('sync/calls_admin_transfer');
        this._linkCreateOp = this.useOp('sync/call_link_create');
        this._sendMessageOp = this.useOp('sync/messages_send');
        this._loadOlderOp = this.useOp('sync/messages_load_older');

        this._callUi = this.useSlice('sync/call_ui');
        this._callPrefs = this.useSlice('sync/call_prefs');
        this._messagesStore = this.useSlice('sync/messages_store');

        this._callUiSel = this.select((s) => isSyncCallUiState(s.syncCallUi) ? s.syncCallUi : undefined);
        this._prefsSel = this.select((s) => isSyncCallPrefsState(s.syncCallPrefs) ? s.syncCallPrefs : undefined);
        this._messagesSel = this.select((s) => isSyncMessagesState(s.syncMessagesStore) ? s.syncMessagesStore : undefined);
        this._authUserSel = this.select((s) => s.auth.user);
        this._authStatusSel = this.select((s) => s.auth.status);

        this.useEvent(SYNC_CALL_ENDED, (event) => this._onCallEnded(event));
        this.useEvent(SYNC_CALL_RECORDING_STARTED, (event) => this._onRecordingPush(event, 'recording'));
        this.useEvent(SYNC_CALL_RECORDING_STOPPED, (event) => this._onRecordingPush(event, 'idle'));
        this.useEvent(SYNC_CALL_RECORDING_FAILED, (event) => this._onRecordingPush(event, 'failed'));

        this._onFullscreenChange = this._onFullscreenChange.bind(this);
        this._onDocumentPointerDown = this._onDocumentPointerDown.bind(this);
        this._onDocumentKeydown = this._onDocumentKeydown.bind(this);
        this._onPipDocPageHide = this._onPipDocPageHide.bind(this);
        this._onMediaSessionEnterPip = this._onMediaSessionEnterPip.bind(this);
        /**
         * Сворачивание: клик по шапке иногда не доходит до @click (портал в body, перехват).
         * На capture фазе на хосте проверяем composedPath и обрабатываем до всплытия.
         * Без preventDefault: иначе на мобильных ломается цепочка pointerup/click после скрытия хоста.
         */
        this._onHostMinimizePointerCapture = (e: Event) => {
            const path = typeof e.composedPath === 'function' ? e.composedPath() : [];
            const hit = path.find((n: EventTarget) => n instanceof HTMLElement && n.hasAttribute('data-call-minimize'));
            if (!hit) return;
            e.stopPropagation();
            this._onMinimize(e);
        };
    }

    _sharePipRequestOptions() {
        return {
            width: 280,
            height: 260,
            copyStyleSheets: true,
        };
    }

    _onPipDocPageHide(ev: Event) {
        if (this._pipDocWindowRef === null || ev.currentTarget !== this._pipDocWindowRef) {
            return;
        }
        this._pipDocWindowRef.removeEventListener('pagehide', this._onPipDocPageHide);
        this._pipDocWindowRef = null;
        this._pipDocVideoEl = null;
        this.requestUpdate();
    }

    override connectedCallback(): void {
        super.connectedCallback();
        this.addEventListener('pointerdown', this._onHostMinimizePointerCapture, true);
        this.useDomEvent(document, 'fullscreenchange', this._onFullscreenChange);
        this.useDomEvent(document, 'webkitfullscreenchange', this._onFullscreenChange);
        this.useDomEvent(document, 'pointerdown', this._onDocumentPointerDown, true);
        this.useDomEvent(document, 'keydown', this._onDocumentKeydown, true);
        this._mqlCompact = typeof window !== 'undefined' && typeof window.matchMedia === 'function'
            ? window.matchMedia('(max-width: 640px)')
            : null;
        if (this._mqlCompact) {
            this._onMqlCompactChange = () => {
                this._controlsCompact = this._mqlCompact === null ? false : this._mqlCompact.matches;
            };
            this._controlsCompact = this._mqlCompact === null ? false : this._mqlCompact.matches;
            this._mqlCompact.addEventListener('change', this._onMqlCompactChange);
        }
    }

    override disconnectedCallback(): void {
        this.removeEventListener('pointerdown', this._onHostMinimizePointerCapture, true);
        if (this._copyLinkTimer !== null) {
            window.clearTimeout(this._copyLinkTimer);
            this._copyLinkTimer = null;
        }
        if (this._minimizeDeferTimer !== null) {
            window.clearTimeout(this._minimizeDeferTimer);
            this._minimizeDeferTimer = null;
        }
        if (this._mqlCompact && this._onMqlCompactChange) {
            this._mqlCompact.removeEventListener('change', this._onMqlCompactChange);
            this._mqlCompact = null;
            this._onMqlCompactChange = null;
        }
        this._disconnectRoom();
        super.disconnectedCallback();
    }

    override async firstUpdated() {
        this._ensureActiveCallUi();
        await this._connectRoom();
    }

    /**
     * Слайс `activeCall` обязан совпадать с открытой модалкой: иначе свёртка
     * (баннер в шапке) не включается. Гостевой join и старые пути могли
     * открыть только модалку без overlay_opened.
     */
    _ensureActiveCallUi() {
        if (!this.callId || typeof this.callId !== 'string' || this.callId === '') return;
        const slice = this._callUiSel.value;
        if (slice && slice.activeCall && slice.activeCall.call_id === this.callId) return;
        const channelId = typeof this.channelId === 'string' ? this.channelId : '';
        const callType = typeof this.callType === 'string' && this.callType !== '' ? this.callType : 'video';
        this._callUi.openOverlay({
            call_id: this.callId,
            channel_id: channelId,
            call_type: callType,
            livekit_room_name: null,
            livekit_url: null,
        });
    }

    /**
     * Токен и URL из гостевого join_accept; иначе запрос sync/call_token (участник с сессией).
     */
    _prefetchedLiveKitBundle() {
        const tk = typeof this.livekitToken === 'string' ? this.livekitToken : '';
        const url = typeof this.livekitUrl === 'string' ? this.livekitUrl : '';
        if (tk === '' || url === '') return null;
        const raw = this.participantNames;
        const participant_names =
            raw !== null && raw !== undefined && typeof raw === 'object' ? raw : {};
        return { token: tk, livekit_url: url, participant_names };
    }

    async _connectRoom() {
        if (!this.callId) return;
        const connectRequestId = ++this._roomConnectRequestId;
        try {
            let tokenResult: Record<string, unknown> | null = this._prefetchedLiveKitBundle();
            if (tokenResult === null) {
                try {
                    await this._tokenOp.run({ call_id: this.callId });
                } catch (err) {
                    if (connectRequestId !== this._roomConnectRequestId) return;
                    this._status = 'error';
                    this._error = errorMessage(err) ?? this.t('call_overlay.err_token_failed');
                    return;
                }
                tokenResult = recordOrNull(this._tokenOp.lastResult);
            }
            if (connectRequestId !== this._roomConnectRequestId) return;
            if (!tokenResult || typeof tokenResult.token !== 'string' || typeof tokenResult.livekit_url !== 'string') {
                this._status = 'error';
                this._error = this.t('call_overlay.err_livekit_required');
                return;
            }
            const lk = await import('livekit-client');
            if (connectRequestId !== this._roomConnectRequestId) return;
            this._lk = lk;
            const room = new lk.Room({
                adaptiveStream: true,
                dynacast: true,
                audioCaptureDefaults: this._audioOptions(),
                ...(lk.ScreenSharePresets
                    && isPlainRecord(lk.ScreenSharePresets.h1080fps30)
                    && lk.ScreenSharePresets.h1080fps30.encoding !== undefined
                    ? { publishDefaults: { screenShareEncoding: lk.ScreenSharePresets.h1080fps30.encoding } }
                    : {}),
            });
            this._room = room;
            const ev = lk.RoomEvent;
            const sync = () => this._syncParticipants();
            room.on(ev.ParticipantConnected, sync);
            room.on(ev.ParticipantMetadataChanged, sync);
            room.on(ev.ParticipantDisconnected, sync);
            room.on(ev.TrackSubscribed, sync);
            room.on(ev.TrackUnsubscribed, sync);
            room.on(ev.LocalTrackPublished, sync);
            room.on(ev.LocalTrackUnpublished, sync);
            room.on(ev.TrackMuted, sync);
            room.on(ev.TrackUnmuted, sync);
            room.on(ev.ActiveSpeakersChanged, (speakers) => {
                if (speakers.length === this._speakers.size && speakers.every(p => this._speakers.has(p.identity))) return;
                this._speakers = new Set(speakers.map(p => p.identity));
            });
            room.on(ev.Reconnecting, () => { this._reconnecting = true; });
            room.on(ev.Reconnected, () => {
                this._reconnecting = false;
                sync();
            });
            room.on(ev.Disconnected, () => this._onRoomDisconnected());

            await room.connect(tokenResult.livekit_url, tokenResult.token);
            if (connectRequestId !== this._roomConnectRequestId) return;
            // Комната connected — звонок состоялся. Локальные медиа включаем фоном:
            // getUserMedia может ждать permission-prompt бесконечно, и отказ/зависание
            // медиа не должны убивать звонок или держать его в «Connecting…».
            this._connectedAt = Date.now();
            this._status = 'active';
            this._syncParticipants();
            void this._statusOp.run({ call_id: this.callId });
            if (_canUseMediaDevices()) {
                void this._enableLocalMedia(room);
            } else {
                this.toast('composer.voice_insecure_context', { type: 'warning' });
            }
        } catch (err) {
            if (connectRequestId !== this._roomConnectRequestId) return;
            this._status = 'error';
            this._error = errorMessage(err) ?? this.t('call_overlay.err_connect_failed');
            this._disconnectRoom();
        }
    }

    private _reportMediaFailure(error: unknown) {
        if (error instanceof DOMException && error.name === 'NotAllowedError') {
            this.toast('composer.voice_permission_denied', { type: 'warning' });
        } else {
            this.toast('call_overlay.media_unavailable', { type: 'warning' });
        }
    }

    async _enableLocalMedia(room: LkRoom) {
        const camera = this.callType !== 'audio' && this._prefsSel.value?.cameraEnabled !== false;
        this._micBusy = true;
        this._camBusy = camera;
        try {
            if (camera) await room.localParticipant.enableCameraAndMicrophone();
            else await room.localParticipant.setMicrophoneEnabled(true);
        } catch (error) {
            if (this._room === room) this._reportMediaFailure(error);
        } finally {
            if (this._room === room) {
                this._micBusy = false;
                this._camBusy = false;
                this._syncParticipants();
            }
        }
        if (this._room === room) await this._loadDeviceLists();
    }

    _disconnectRoom() {
        this._roomConnectRequestId += 1;
        this._unregisterSharePipMediaSession();
        this._removePipFallbackVideo();
        this._closeSharePipDocumentWindow();
        for (const [el, track] of this._video) track.detach(el);
        for (const [track, el] of this._audio) track.detach(el);
        this._video.clear();
        this._audio.clear();
        const room = this._room;
        this._room = null;
        if (room) {
            room.removeAllListeners();
            void room.disconnect().catch((error: unknown) => {
                this.toast('call_overlay_modal.toast_disconnect_failed', {
                    type: 'error', vars: { error: String(error) },
                });
            });
        }
        this._lk = null;
        this._speakers = new Set();
    }

    _onRoomDisconnected() {
        if (this._status === 'ended' || this._status === 'error') return;
        this._disconnectRoom();
        this._status = 'ended';
        this._callUi.closeOverlay(null);
        super.close();
    }

    async _loadDeviceLists() {
        if (!navigator.mediaDevices || typeof navigator.mediaDevices.enumerateDevices !== 'function') {
            this._deviceLists = { audioinput: [], videoinput: [], audiooutput: [] };
            return;
        }
        const all = await navigator.mediaDevices.enumerateDevices().catch((error: unknown) => {
            if (this._room) this._reportMediaFailure(error);
            return [];
        });
        const lists: DeviceLists = { audioinput: [], videoinput: [], audiooutput: [] };
        for (const d of all) {
            if (d.kind === 'audioinput' || d.kind === 'videoinput' || d.kind === 'audiooutput') {
                lists[d.kind].push({ deviceId: d.deviceId, label: d.label });
            }
        }
        this._deviceLists = lists;
    }

    _allMediaInputsEmpty() {
        if (!_canUseMediaDevices()) return false;
        const l = this._deviceLists;
        return l.audioinput.length === 0 && l.videoinput.length === 0;
    }

    _syncParticipants() {
        if (!this._room || !this._lk) return;
        const Track = this._lk.Track;
        const me = this._room.localParticipant;
        this._tiles = [me, ...this._room.remoteParticipants.values()].map(participant => {
            const isLocal = participant === me;
            let track: LkTrack | null = null;
            for (const pub of participant.videoTrackPublications.values()) {
                if (!pub.track || pub.isMuted || (!isLocal && !pub.isSubscribed)) continue;
                track = pub.track;
                if (pub.source === Track.Source.ScreenShare) break;
            }
            return {
                participantIdentity: participant.identity,
                employee: employeeState(participant.metadata, this.callId),
                isLocal,
                track,
                isScreen: track?.source === Track.Source.ScreenShare,
                micMuted: !participant.isMicrophoneEnabled,
            };
        });
        if (this._screenOn && !me.isScreenShareEnabled) {
            this._unregisterSharePipMediaSession();
            this._closeSharePipDocumentWindow();
            this._sharePipDismissed = false;
        }
        this._screenOn = me.isScreenShareEnabled;
        this._micMuted = !me.isMicrophoneEnabled;
        this._camOff = !me.isCameraEnabled;
    }

    override updated(changed: PropertyValues<this>): void {
        super.updated(changed);
        this.toggleAttribute('data-minimized', this._callUiSel.value?.overlayMinimized === true);
        if (!this._room) return;
        if (changed.has('_tiles')) this._bindMedia(this._room);
        if (changed.has('_tiles') || changed.has('_sharePipDismissed') || changed.has('_camOff')) {
            this._attachLocalSharePipVideo();
        }
    }

    private _bindMedia(room: LkRoom) {
        const elements = this.renderRoot.querySelectorAll('.tile');
        const next = new Map<HTMLVideoElement, Track>();
        this._tiles.forEach(({ track }, index) => {
            const video = elements[index]?.querySelector('video');
            if (video && track) next.set(video, track);
        });
        for (const [video, track] of this._video) {
            if (next.get(video) === track) continue;
            track.detach(video);
            video.classList.remove('playing');
            this._video.delete(video);
        }
        for (const [video, track] of next) {
            if (this._video.has(video)) continue;
            track.attach(video);
            this._video.set(video, track);
        }
        const audio = new Set<Track>();
        for (const remote of room.remoteParticipants.values()) {
            for (const pub of remote.audioTrackPublications.values()) {
                if (pub.isSubscribed && pub.track) audio.add(pub.track);
            }
        }
        for (const [track, el] of this._audio) {
            if (audio.has(track)) continue;
            track.detach(el);
            this._audio.delete(track);
        }
        for (const track of audio) {
            if (!this._audio.has(track)) this._audio.set(track, track.attach());
        }
    }

    _onDocumentPointerDown(e: Event) {
        if (!this._employeesOpen && !this._devicesMenuOpen && !this._moreMenuOpen && this._participantMenuParticipantIdentity == null) return;
        const path = typeof e.composedPath === 'function' ? e.composedPath() : [];
        const insideMenu = path.some((n) => n instanceof Element && (
            n.classList?.contains('menu')
            || n.classList?.contains('employee-picker')
            || n.classList?.contains('tile-action-menu')
            || (n.classList?.contains('ctrl') && n.closest('.controls'))
        ));
        if (insideMenu) return;
        this._closeMenus();
    }

    _onDocumentKeydown(e: KeyboardEvent) {
        if (e.key === 'Escape') {
            if (this._employeesOpen || this._devicesMenuOpen || this._moreMenuOpen || this._participantMenuParticipantIdentity != null) {
                this._closeMenus();
                e.stopPropagation();
            }
        }
    }

    _closeMenus() {
        this._employeesOpen = false;
        this._devicesMenuOpen = false;
        this._moreMenuOpen = false;
        this._participantMenuParticipantIdentity = null;
    }

    _onFullscreenChange() {
        if (!document.fullscreenElement && !('webkitFullscreenElement' in document && document.webkitFullscreenElement instanceof Element)) {
            this._fullscreenTileKey = null;
        }
    }

    _toggleTileFullscreen(tileKey: string, ev: Event) {
        ev.stopPropagation();
        const tileEls = this.renderRoot.querySelectorAll('.tile');
        const idx = this._tiles.findIndex((t: CallOverlayTile) => t.participantIdentity === tileKey);
        if (idx === -1) return;
        const el = tileEls[idx];
        if (!el) return;
        if (this._fullscreenTileKey === tileKey) {
            if (typeof document.exitFullscreen === 'function') {
                void document.exitFullscreen();
            } else if ('webkitExitFullscreen' in document && typeof document.webkitExitFullscreen === 'function') {
                document.webkitExitFullscreen.call(document);
            }
            this._fullscreenTileKey = null;
            return;
        }
        if (typeof el.requestFullscreen === 'function') {
            void el.requestFullscreen();
        } else if ('webkitRequestFullscreen' in el && typeof el.webkitRequestFullscreen === 'function') {
            el.webkitRequestFullscreen.call(el);
        }
        this._fullscreenTileKey = tileKey;
    }

    async _toggleMedia(camera: boolean) {
        const room = this._room;
        if (!room || (camera ? this._camBusy : this._micBusy)) return;
        if (!_canUseMediaDevices()) {
            this.toast('composer.voice_insecure_context', { type: 'warning' });
            return;
        }
        const me = room.localParticipant;
        if (camera) this._camBusy = true;
        else this._micBusy = true;
        try {
            if (camera) {
                await me.setCameraEnabled(!me.isCameraEnabled);
                if (this._room === room) this._callPrefs.setCamera({ value: me.isCameraEnabled });
            } else {
                await me.setMicrophoneEnabled(!me.isMicrophoneEnabled);
            }
        } catch (error) {
            if (this._room === room) this._reportMediaFailure(error);
        } finally {
            if (this._room === room) {
                if (camera) this._camBusy = false;
                else this._micBusy = false;
                this._syncParticipants();
            }
        }
    }

    _documentPipSupported() {
        const api = _documentPipApi();
        return api !== undefined
            && api !== null
            && typeof api.requestWindow === 'function';
    }

    _closeSharePipDocumentWindow() {
        const win = this._pipDocWindowRef;
        this._pipDocWindowRef = null;
        this._pipDocVideoEl = null;
        if (!win || win.closed) return;
        win.removeEventListener('pagehide', this._onPipDocPageHide);
        win.close();
    }

    _populateSharePipDocumentWindow(pipWin: Window) {
        if (pipWin === null || pipWin === undefined) {
            return;
        }
        if (this._pipDocWindowRef === pipWin && this._pipDocVideoEl !== null) {
            return;
        }
        if (this._pipDocWindowRef !== null && this._pipDocWindowRef !== pipWin) {
            this._closeSharePipDocumentWindow();
        }
        this._pipDocWindowRef = pipWin;
        pipWin.addEventListener('pagehide', this._onPipDocPageHide);
        const doc = pipWin.document;
        doc.body.style.margin = '0';
        doc.body.style.background = 'var(--sync-call-bg)';
        doc.body.style.color = 'var(--sync-call-text)';
        doc.body.style.padding = '8px';
        const sansStack = getComputedStyle(document.documentElement).getPropertyValue('--font-sans').trim();
        if (!sansStack) {
            throw new Error('--font-sans is required for call share PiP document');
        }
        doc.body.style.fontFamily = sansStack;
        doc.body.style.boxSizing = 'border-box';
        const wrap = doc.createElement('div');
        wrap.style.display = 'flex';
        wrap.style.flexDirection = 'column';
        wrap.style.gap = '8px';
        const video = doc.createElement('video');
        video.setAttribute('autoplay', '');
        video.setAttribute('playsinline', '');
        video.muted = true;
        video.style.width = '100%';
        video.style.aspectRatio = '16 / 9';
        video.style.borderRadius = '8px';
        video.style.background = 'var(--sync-call-tile-alt)';
        video.style.objectFit = 'cover';
        const actions = doc.createElement('div');
        actions.style.display = 'flex';
        actions.style.gap = '6px';
        actions.style.justifyContent = 'flex-end';
        actions.style.flexWrap = 'wrap';
        const btnStop = doc.createElement('button');
        btnStop.type = 'button';
        btnStop.textContent = this.t('call_overlay.share_pip_doc_stop');
        btnStop.style.cssText = 'padding:6px 10px;border-radius:8px;border:none;background:var(--sync-call-border);color:var(--sync-call-text);cursor:pointer;font-size:12px;';
        btnStop.addEventListener('click', () => {
            void this._toggleScreenShare();
        });
        const btnHide = doc.createElement('button');
        btnHide.type = 'button';
        btnHide.textContent = this.t('call_overlay.share_pip_doc_hide_panel');
        btnHide.style.cssText = 'padding:6px 10px;border-radius:8px;border:none;background:var(--sync-call-border);color:var(--sync-call-text);cursor:pointer;font-size:12px;';
        btnHide.addEventListener('click', () => {
            this._dismissSharePip();
        });
        actions.appendChild(btnStop);
        actions.appendChild(btnHide);
        wrap.appendChild(video);
        wrap.appendChild(actions);
        doc.body.appendChild(wrap);
        this._pipDocVideoEl = video;
    }

    _registerSharePipMediaSession() {
        if (!('mediaSession' in navigator)) {
            return;
        }
        if (typeof window.MediaMetadata === 'function') {
            try {
                const brand = getPlatformBrandBootstrap();
                if (!brand) {
                    throw new Error('sync-call-overlay: platform brand bootstrap required');
                }
                navigator.mediaSession.metadata = new window.MediaMetadata({
                    title: 'Sync',
                    artist: brand.platformName,
                });
            } catch (_e) {
                /* noop */
            }
        }
        try {
            const action = 'enterpictureinpicture';
            if (!isPictureInPictureAction(action)) {
                throw new Error('sync-call-overlay: enterpictureinpicture is not a media session action');
            }
            navigator.mediaSession.setActionHandler(action, this._onMediaSessionEnterPip);
        } catch (_e) {
            /* enterpictureinpicture не во всех сборках */
        }
    }

    _unregisterSharePipMediaSession() {
        if (!('mediaSession' in navigator)) {
            return;
        }
        try {
            const action = 'enterpictureinpicture';
            if (!isPictureInPictureAction(action)) {
                throw new Error('sync-call-overlay: enterpictureinpicture is not a media session action');
            }
            navigator.mediaSession.setActionHandler(action, null);
        } catch (_e) {
            /* noop */
        }
    }

    async _onMediaSessionEnterPip() {
        if (!this._room || !this._screenOn || this._sharePipDismissed || this.callType === 'audio') return;
        const api = _documentPipApi();
        if (!api || api.window) return;
        this._closeSharePipDocumentWindow();
        const room = this._room;
        let win: Window;
        try {
            win = await api.requestWindow(this._sharePipRequestOptions());
        } catch (error) {
            // Браузер может потребовать жест, тогда остаётся встроенное превью.
            if (!(error instanceof DOMException)) window.reportError(error);
            return;
        }
        if (this._room !== room || !this._screenOn || this._sharePipDismissed) {
            win.close();
            return;
        }
        this._populateSharePipDocumentWindow(win);
        this.requestUpdate();
        this._attachLocalSharePipVideo();
    }

    _ensurePipFallbackVideo(): LkVideoEl | null {
        if (typeof document === 'undefined') {
            return null;
        }
        const existing = document.getElementById('sync-call-media-pip-video');
        if (existing) {
            if (!isLkVideo(existing)) {
                throw new Error('sync-call-overlay: pip fallback is not a video element');
            }
            return existing;
        }
        const created = document.createElement('video');
        if (!isLkVideo(created)) {
            throw new Error('sync-call-overlay: pip fallback is not a video element');
        }
        const v = created;
        v.id = 'sync-call-media-pip-video';
        v.setAttribute('playsinline', '');
        v.setAttribute('autopictureinpicture', '');
        v.muted = true;
        v.autoplay = true;
        v.style.cssText = 'position:fixed;width:2px;height:2px;opacity:0.02;pointer-events:none;left:0;top:0;z-index:0;';
        document.body.appendChild(v);
        return v;
    }

    _removePipFallbackVideo() {
        const found = typeof document !== 'undefined' ? document.getElementById('sync-call-media-pip-video') : null;
        const v = isLkVideo(found) ? found : null;
        if (v !== null && v.parentNode) {
            v.srcObject = null;
            v.parentNode.removeChild(v);
        }
    }

    async _toggleScreenShare() {
        if (!this._room) return;
        if (!_canUseMediaDevices()) {
            this.toast('composer.voice_insecure_context', { type: 'warning' });
            return;
        }
        const lp = this._room.localParticipant;
        const next = !lp.isScreenShareEnabled;
        const callTypeResolved = typeof this.callType === 'string' && this.callType !== '' ? this.callType : 'video';
        try {
            if (next) {
                this._sharePipDismissed = false;
                await lp.setScreenShareEnabled(true, {
                    selfBrowserSurface: 'exclude',
                    surfaceSwitching: 'include',
                });
                if (this._room?.localParticipant !== lp) return;
                if (callTypeResolved !== 'audio' && this._documentPipSupported()) {
                    this._registerSharePipMediaSession();
                    await this._onMediaSessionEnterPip();
                }
            } else {
                await lp.setScreenShareEnabled(false);
            }
        } catch (err) {
            const name = isPlainRecord(err) ? err.name : undefined;
            if (name === 'NotAllowedError' || name === 'AbortError') return;
            this.toast('call_overlay.toast_screen_failed', { type: 'error' });
        }
    }

    _dismissSharePip() {
        this._sharePipDismissed = true;
        this._closeSharePipDocumentWindow();
    }

    async _restoreSharePip() {
        this._sharePipDismissed = false;
        await this._onMediaSessionEnterPip();
    }

    _localCameraTrackForPip() {
        if (!this._room || !this._lk) return null;
        const Track = this._lk.Track;
        const me = this._room.localParticipant;
        for (const pub of me.videoTrackPublications.values()) {
            if (pub.source === Track.Source.Camera && !pub.isMuted && pub.track) {
                return pub.track;
            }
        }
        return null;
    }

    _attachLocalSharePipVideo() {
        if (!this._room || !this._lk) {
            return;
        }
        if (!this._screenOn) {
            this._removePipFallbackVideo();
            return;
        }
        const camTrack = this._localCameraTrackForPip();
        const fallback = this._ensurePipFallbackVideo();
        if (fallback) {
            if (!camTrack) {
                fallback.srcObject = null;
            } else {
                const fid = camTrack.mediaStreamTrack.id;
                if (fallback._pipTrackId !== fid || !fallback.srcObject) {
                    fallback.srcObject = new MediaStream([camTrack.mediaStreamTrack]);
                    fallback._pipTrackId = fid;
                    this._playPipVideoElement(fallback);
                }
            }
        }
        const shareVideo = this.renderRoot.querySelector('.local-share-pip video');
        const pipVideo = this._pipDocVideoEl !== null ? this._pipDocVideoEl : (isLkVideo(shareVideo) ? shareVideo : null);
        if (!pipVideo) {
            return;
        }
        if (!camTrack) {
            pipVideo.srcObject = null;
            return;
        }
        const trackId = camTrack.mediaStreamTrack.id;
        if (pipVideo._pipTrackId === trackId && pipVideo.srcObject) {
            return;
        }
        pipVideo.srcObject = new MediaStream([camTrack.mediaStreamTrack]);
        pipVideo._pipTrackId = trackId;
        this._playPipVideoElement(pipVideo);
    }

    _playPipVideoElement(el: HTMLVideoElement | null | undefined) {
        if (!el || typeof el.play !== 'function') {
            return;
        }
        const p = el.play();
        if (p !== undefined && typeof p.catch === 'function') {
            p.catch(() => {});
        }
    }

    _toggleDevicesMenu(e: Event) {
        e.stopPropagation();
        if (!this._controlsCompact) {
            this._moreMenuOpen = false;
        }
        this._participantMenuParticipantIdentity = null;
        this._devicesMenuOpen = !this._devicesMenuOpen;
    }

    _toggleMoreMenu(e: Event) {
        e.stopPropagation();
        if (!this._controlsCompact) {
            this._devicesMenuOpen = false;
        }
        this._participantMenuParticipantIdentity = null;
        this._moreMenuOpen = !this._moreMenuOpen;
        if (!this._moreMenuOpen) {
            if (this._controlsCompact) {
                this._devicesMenuOpen = false;
            }
        }
    }

    _toggleParticipantMenu(participantIdentity: string, e: Event) {
        e.stopPropagation();
        this._participantMenuParticipantIdentity = this._participantMenuParticipantIdentity === participantIdentity
            ? null
            : participantIdentity;
    }

    async _onAudioInputChange(e: CustomEvent<{ value?: unknown }>) {
        if (!this._room) return;
        if (!_canUseMediaDevices()) {
            this.toast('composer.voice_insecure_context', { type: 'warning' });
            return;
        }
        const id = e.detail && typeof e.detail.value === 'string' ? e.detail.value : '';
        await this._room.switchActiveDevice('audioinput', id);
        this._callPrefs.setDeviceId({ kind: 'audioinput', id });
    }

    async _onVideoInputChange(e: CustomEvent<{ value?: unknown }>) {
        if (!this._room) return;
        if (!_canUseMediaDevices()) {
            this.toast('composer.voice_insecure_context', { type: 'warning' });
            return;
        }
        const id = e.detail && typeof e.detail.value === 'string' ? e.detail.value : '';
        await this._room.switchActiveDevice('videoinput', id);
        this._callPrefs.setDeviceId({ kind: 'videoinput', id });
    }

    async _onAudioOutputChange(e: CustomEvent<{ value?: unknown }>) {
        if (!this._room) return;
        const id = e.detail && typeof e.detail.value === 'string' ? e.detail.value : '';
        await this._room.switchActiveDevice('audiooutput', id);
        this._callPrefs.setDeviceId({ kind: 'audiooutput', id });
    }

    async _setNoiseSuppression(value: boolean) {
        this._callPrefs.setNoiseSuppression({ value });
        await this._reapplyAudioCapture();
    }

    async _setEchoCancellation(value: boolean) {
        this._callPrefs.setEchoCancellation({ value });
        await this._reapplyAudioCapture();
    }

    async _setAutoGain(value: boolean) {
        this._callPrefs.setAutoGain({ value });
        await this._reapplyAudioCapture();
    }

    private _audioOptions() {
        const prefs = this._prefsSel.value;
        if (!prefs) return {};
        return {
            noiseSuppression: prefs.noiseSuppression,
            echoCancellation: prefs.echoCancellation,
            autoGainControl: prefs.autoGainControl,
        };
    }

    async _reapplyAudioCapture() {
        if (!this._room || !this._lk) return;
        const me = this._room.localParticipant;
        const opts = this._audioOptions();
        const defaults = this._room.options.audioCaptureDefaults;
        if (defaults) Object.assign(defaults, opts);
        const mic = me.getTrackPublication(this._lk.Track.Source.Microphone)?.audioTrack;
        if (!mic) return;
        try {
            await mic.applyConstraints(opts);
        } catch (error) {
            this.toast('call_overlay.toast_audio_settings_failed', { type: 'error' });
        }
    }

    _activeDeviceId(kind: MediaDeviceKind) {
        if (!this._room) return '';
        const id = this._room.getActiveDevice(kind);
        return typeof id === 'string' ? id : '';
    }

    _adminUserId() {
        // admin_changed обновляет слайс уже после загрузки статуса. Для
        // входа по ссылке до первого события используем снимок подключения.
        const active = this._callUiSel.value?.activeCall;
        if (active?.call_id === this.callId && typeof active?.created_by_user_id === 'string') {
            return active.created_by_user_id;
        }
        const status = recordOrNull(this._statusOp.lastResult);
        return status?.call_id === this.callId && typeof status?.created_by_user_id === 'string'
            ? status.created_by_user_id : null;
    }

    _myUserId() {
        if (typeof this.participantIdentity === 'string' && this.participantIdentity !== '') {
            return this.participantIdentity;
        }
        const me = this._authUserSel.value;
        return me && typeof me.user_id === 'string' ? me.user_id : '';
    }

    _showLoginInCall() {
        return this._authStatusSel.value === 'unauthenticated';
    }

    _onOpenLogin() {
        const path = typeof window !== 'undefined' ? `${window.location.pathname}${window.location.search}` : '';
        this.openModal('auth.login', { returnPath: path });
    }

    _livekitDisplayNames(): Record<string, unknown> | null {
        const pref = this._prefetchedLiveKitBundle();
        if (pref !== null && pref.participant_names && typeof pref.participant_names === 'object') {
            return pref.participant_names;
        }
        const tr = recordOrNull(this._tokenOp.lastResult);
        const names = tr === null ? null : tr.participant_names;
        if (isPlainRecord(names)) {
            return names;
        }
        return null;
    }

    _isMeetingAdmin(userId: string) {
        const adminId = this._adminUserId();
        return typeof userId === 'string' && userId !== '' && userId === adminId;
    }

    _isLocalAdmin() {
        const me = this._myUserId();
        return me !== '' && me === this._adminUserId();
    }

    async _toggleRecording() {
        if (!this.callId) return;
        const sliceState = this._callUiSel.value;
        const status = sliceState ? sliceState.recordingStatus : 'idle';
        if (!this._isLocalAdmin()) {
            this.toast('call_overlay.toast_recording_admin_only', { type: 'error' });
            return;
        }
        if (status === 'recording') {
            this._callUi.setRecordingStatus({ status: 'stopping', error: null });
            try {
                await this._recordingStopOp.run({ call_id: this.callId });
            } catch (err) {
                this._callUi.setRecordingStatus({ status: 'recording', error: String(errorMessage(err) ?? err) });
            }
        } else {
            this._callUi.setRecordingStatus({ status: 'starting', error: null });
            try {
                await this._recordingStartOp.run({ call_id: this.callId });
            } catch (err) {
                this._callUi.setRecordingStatus({ status: 'idle', error: String(errorMessage(err) ?? err) });
            }
        }
    }

    _onRecordingPush(event: PlatformEvent, status: string) {
        const p = isPlainRecord(event.payload) ? event.payload : null;
        if (!p || p.call_id !== this.callId) return;
        const error = status === 'failed' && typeof p.error === 'string' ? p.error : null;
        this._callUi.setRecordingStatus({ status: status === 'failed' ? 'idle' : status, error });
    }

    async _assignAdmin(participantIdentity: string, e: Event) {
        e.stopPropagation();
        if (!this.callId || typeof participantIdentity !== 'string' || participantIdentity === '') return;
        await this._adminTransferOp.run({ call_id: this.callId, target_user_id: participantIdentity });
        if (this._adminTransferOp.lastResult === null) {
            const detail = this._adminTransferOp.error;
            this.toast('call_overlay.toast_admin_transfer_failed', {
                type: 'error',
                vars: { detail: typeof detail === 'string' ? detail : '' },
            });
        }
        this._participantMenuParticipantIdentity = null;
    }

    _onMinimize(e: Event) {
        if (e) {
            e.stopPropagation();
        }
        if (this._minimizeDeferTimer !== null) {
            return;
        }
        this._suppressHangupUntil = Date.now() + 450;
        this._minimizeDeferTimer = window.setTimeout(() => {
            this._minimizeDeferTimer = null;
            this._ensureActiveCallUi();
            this._callUi.minimizeOverlay({
                banner_hangup_guard_until: Date.now() + 750,
            });
        }, 0);
    }

    _onHangup() {
        if (Date.now() < this._suppressHangupUntil) {
            return;
        }
        this._disconnectRoom();
        if (this.callId) void this._hangupOp.run({ call_id: this.callId });
        this._callUi.closeOverlay(null);
        super.close();
    }

    _onCallEnded(event: PlatformEvent) {
        const p = isPlainRecord(event.payload) ? event.payload : null;
        if (!p || p.call_id !== this.callId) return;
        this._disconnectRoom();
        this._callUi.closeOverlay(null);
        super.close();
    }

    async _copyLink() {
        if (!this.callId || !this.channelId) return;
        try {
            await this._linkCreateOp.run({
                channel_id: this.channelId,
                call_type: 'video',
                call_id: this.callId,
            });
        } catch (_err) {
            this.toast('call_overlay.toast_copy_link_failed', { type: 'error' });
            return;
        }
        const link = recordOrNull(this._linkCreateOp.lastResult);
        const url = link && typeof link.join_url === 'string' ? link.join_url : '';
        if (url === '') {
            this.toast('call_overlay.toast_copy_link_failed', { type: 'error' });
            return;
        }
        this.copyToClipboard(url, {
            success_i18n_key: 'sync:call_overlay.toast_link_copied',
            error_i18n_key: 'sync:call_overlay.toast_copy_link_failed',
        });
        this._copyLinkFeedback = true;
        if (this._copyLinkTimer !== null) window.clearTimeout(this._copyLinkTimer);
        this._copyLinkTimer = window.setTimeout(() => {
            this._copyLinkFeedback = false;
            this._copyLinkTimer = null;
        }, COPY_LINK_FEEDBACK_MS);
    }

    _toggleChatPanel() {
        const slice = this._callUiSel.value;
        const open = !(slice && slice.overlayChatOpen === true);
        this._callUi.setOverlayChatOpen({ open });
    }

    _chatMessages() {
        if (!this.channelId) return [];
        const slice = this._messagesSel.value;
        if (!slice || !slice.byChannelId) return [];
        const channelData = slice.byChannelId[this.channelId];
        if (!channelData) return [];
        const items = Array.isArray(channelData.items) ? [...channelData.items] : [];
        const pendingMap = channelData.pendingByLocalId;
        if (isPlainRecord(pendingMap)) {
            for (const pending of Object.values(pendingMap)) {
                if (isPlainRecord(pending)) items.push(pending);
            }
        }
        items.sort((left, right) => {
            const leftAt = typeof left.sent_at === 'string' ? left.sent_at : '';
            const rightAt = typeof right.sent_at === 'string' ? right.sent_at : '';
            if (leftAt < rightAt) return -1;
            if (leftAt > rightAt) return 1;
            return 0;
        });
        return items;
    }

    _olderHistory(): { loading: boolean; error: string | null } {
        if (!this.channelId) return { loading: false, error: null };
        const slice = this._messagesSel.value;
        const channel = slice && slice.byChannelId ? slice.byChannelId[this.channelId] : null;
        if (!channel) return { loading: false, error: null };
        const error = typeof channel.olderError === 'string' && channel.olderError !== '' ? channel.olderError : null;
        return { loading: channel.loadingOlder === true, error };
    }

    async _onChatScroll(e: Event) {
        if (!this.channelId) return;
        const target = e.target;
        if (!(target instanceof HTMLElement)) return;
        if (target.scrollTop > SCROLL_TOP_THRESHOLD) return;
        const slice = this._messagesSel.value;
        const channelData = slice && slice.byChannelId && slice.byChannelId[this.channelId];
        if (!channelData || !channelData.pagination || channelData.pagination.hasOlder !== true) return;
        if (channelData.loadingOlder) return;
        const oldest = channelData.pagination.oldestCursor;
        if (typeof oldest !== 'string' || oldest === '') return;
        this._messagesStore.startOlder({ channelId: this.channelId });
        await this._loadOlderOp.run({
            channel_id: this.channelId,
            limit: 30,
            before: oldest,
            direction: 'older',
        });
        const result = recordOrNull(this._loadOlderOp.lastResult);
        if (!result || !Array.isArray(result.items)) {
            const error = this._loadOlderOp.error;
            if (error === null || error === '') {
                throw new Error('sync call: older page failure message required');
            }
            this._messagesStore.failOlder({ channelId: this.channelId, message: error });
            return;
        }
            const hasOlder = typeof result.has_older === 'boolean'
                ? result.has_older
                : (typeof result.prev_cursor === 'string' && result.prev_cursor !== '');
            const oldestCursorNext = typeof result.oldest_cursor === 'string'
                ? result.oldest_cursor
                : (typeof result.prev_cursor === 'string' ? result.prev_cursor : null);
            this._messagesStore.loadedOlder({
                channelId: this.channelId,
                items: result.items,
                hasOlder,
                oldestCursor: oldestCursorNext,
            });
    }

    async _sendChatMessage() {
        const text = this._chatInput.trim();
        if (text === '' || !this.channelId) return;
        const localId = `local_${Date.now().toString(36)}_${Math.floor(Math.random() * 0xffffff).toString(36)}`;
        const me = this._authUserSel.value;
        this._chatSending = true;
        this._chatInput = '';
        this._messagesStore.addOptimistic({
            channelId: this.channelId,
            item: {
                local_id: localId,
                message_id: localId,
                channel_id: this.channelId,
                contents: [{ type: 'text/plain', data: { body: text }, order: 0 }],
                sender: me ? { user_id: me.user_id, display_name: me.name } : null,
                sent_at: utcNow(),
                status: 'sending',
            },
        });
        await this._sendMessageOp.run({
            channel_id: this.channelId,
            body: {
                contents: [{ type: 'text/plain', data: { body: text }, order: 0 }],
                local_id: localId,
            },
        });
        this._chatSending = false;
    }

    _retryChatMessage(message: Record<string, unknown>) {
        if (!this.channelId) return;
        const localId = message.local_id;
        if (typeof localId !== 'string' || localId === '') {
            throw new Error('sync call: pending message local_id required');
        }
        this._messagesStore.resendOptimistic({ channelId: this.channelId, localId });
    }

    _onChatKeydown(e: KeyboardEvent) {
        if (e.key === 'Enter' && !e.shiftKey) {
            e.preventDefault();
            void this._sendChatMessage();
        }
    }

    _resolveDisplayName(participantIdentity: string) {
        if (typeof participantIdentity !== 'string' || participantIdentity === '') return '?';
        const names = this._livekitDisplayNames();
        const name = names?.[participantIdentity];
        if (typeof name === 'string' && name) return name;
        if (isGuestSenderId(participantIdentity)) {
            const guestName = guestDisplayNameFromSenderId(participantIdentity);
            if (guestName !== null) return guestName;
            return this.t('call_overlay.guest');
        }
        const participant = this._room?.getParticipantByIdentity(participantIdentity);
        return participant?.name || this.t('call_overlay.participant_fallback');
    }

    private _onPlaying(event: Event) {
        const el = event.currentTarget;
        if (el instanceof HTMLVideoElement && this._video.has(el)) el.classList.add('playing');
    }

    private _toggleEmployees() {
        const open = !this._employeesOpen;
        this._closeMenus();
        this._employeesOpen = open;
        if (open && !this._team.value.loading) this.dispatch(TEAM_EVENTS.MEMBERS_LOAD_REQUESTED, null);
    }

    private async _inviteEmployee(id: string) {
        if (this._invitingEmployees.has(id)) return;
        this._invitingEmployees.add(id);
        this.requestUpdate();
        try {
            await this._employeeInviteOp.run({ call_id: this.callId, employee_user_id: id });
        } finally {
            this._invitingEmployees.delete(id);
            this.requestUpdate();
        }
    }

    private _renderEmployees() {
        const present = new Set(this._tiles.map(tile => tile.participantIdentity));
        const items = this._team.value.members.filter(item => item.is_flow_employee === true);
        return html`
            <section class="menu employee-list motion-enter" aria-label=${this.t('call_overlay.employees')}>
                <strong>${this.t('call_overlay.employees')}</strong>
                <p>${this.t('call_overlay.employee_hint')}</p>
                ${this._team.value.loading && !items.length ? html`<platform-spinner></platform-spinner>`
                    : items.length === 0 ? html`<p>${this.t('call_overlay.employee_empty')}</p>`
                    : items.map(item => {
                        if (!isPlainRecord(item) || typeof item.user_id !== 'string' || typeof item.name !== 'string') return nothing;
                        const id = item.user_id;
                        const joined = present.has(id);
                        return html`
                            <div class="employee-row">
                                <platform-user-chip user-id=${id} size="sm" ?interactive=${false}></platform-user-chip>
                                ${joined ? html`<platform-icon name="check" size="20" title=${this.t('call_overlay.employee_here')}></platform-icon>`
                                    : html`<platform-button icon="plus" icon-only variant="secondary"
                                        title=${this.t('call_overlay.employee_invite', { name: item.name })}
                                        ?loading=${this._invitingEmployees.has(id)}
                                        @click=${() => this._inviteEmployee(id)}
                                    ></platform-button>`}
                            </div>
                        `;
                    })}
            </section>
        `;
    }

    private async _employeeCommand(id: string, command: 'start' | 'note' | 'send' | 'stop' | 'remove' | 'replay', state?: EmployeeState) {
        if (!this._room || !this._lk) return;
        const local = this._room.localParticipant;
        const mic = local.getTrackPublication(this._lk.Track.Source.Microphone);
        const capture = command === 'start' || command === 'note';
        if (capture && (this._micMuted || !mic?.trackSid)) {
            this.toast('call_overlay.employee_unmute', { type: 'info' });
            return;
        }
        try {
            const payload = JSON.stringify({
                action: command,
                reply_id: command === 'replay' ? state?.replyId : undefined,
                notes_id: capture ? state?.notesId : undefined,
                participant_sid: local.sid,
                track_sid: capture ? mic?.trackSid : undefined,
            });
            const result = await local.performRpc({
                destinationIdentity: id, method: 'sync.employee', payload, responseTimeout: 6000,
            });
            if (result === 'microphone_required') {
                this.toast('call_overlay.employee_unmute', { type: 'info' });
            } else if (result === 'notes_changed' || result === 'notes_full') {
                this.toast('call_overlay.employee_' + result, { type: 'info' });
            } else if (result === 'unavailable') {
                this.toast('call_overlay.employee_expired', { type: 'info' });
            } else if (result === 'busy') {
                this.toast('call_overlay.employee_busy', { type: 'info' });
            } else if (result !== 'ok') {
                this.toast('call_overlay.employee_error', { type: 'error' });
            }
        } catch {
            this.toast('call_overlay.employee_error', { type: 'error' });
        }
    }

    private _renderEmployee(tile: CallOverlayTile, state: EmployeeState, name: string, recording: boolean) {
        const id = tile.participantIdentity;
        const mine = this._myUserId() === state.speaker;
        const ready = ['idle', 'failed', 'undelivered', 'notes_full'].includes(state.phase);
        const canSpeak = !this._showLoginInCall() && !isGuestSenderId(this._myUserId());
        const voiceInput = state.phase === 'listening' || state.phase === 'transcribing';
        const send = mine && state.phase === 'listening';
        const replay = state.phase === 'undelivered' && state.requesterSid === this._room?.localParticipant.sid
            ? state.replyId : undefined;
        let status = this.t('call_overlay.employee_' + state.phase);
        if (replay) status = this.t('call_overlay.employee_ready_audio');
        else if (state.phase === 'listening') {
            if (!mine) status = this.t('call_overlay.employee_listener', { name: this._resolveDisplayName(state.speaker) });
            else if (state.takingNote) status = this.t('call_overlay.employee_noting');
        } else if (state.phase === 'idle' && state.notesCount) {
            status = this.t('call_overlay.employee_notes_count', { count: state.notesCount });
        }
        const receipt = state.createdCount
            ? this.t('call_overlay.employee_tasks_created', { count: state.createdCount }) : '';
        const feedback = receipt ? [receipt, status].join(' · ') : status;
        const sendLabel = state.takingNote ? 'call_overlay.employee_save_note' : 'call_overlay.employee_send';
        const action = this.t(send ? sendLabel : 'call_overlay.employee_ask', { name });
        const note = this.t('call_overlay.employee_note', { name });
        return html`
            <div class="employee-body">
                <div class="avatar" data-phase=${state.phase} aria-hidden="true">
                    <platform-icon name=${state.takingNote ? 'pin' : voiceInput ? 'mic' : 'sparkles'} size="24"></platform-icon>
                </div>
                <span class="employee-phase" role="status" aria-atomic="true" aria-label=${feedback} title=${feedback}>
                    ${receipt ? html`<span class="employee-receipt motion-enter">
                        <platform-icon name="check" size="14" aria-hidden="true"></platform-icon>${receipt}
                    </span>` : nothing}
                    <span>${status}</span>
                </span>
                <div class="employee-actions">
                    ${replay ? html`
                        <button type="button" class="ctrl employee-ask motion-enter" ?disabled=${recording}
                            aria-label=${this.t('call_overlay.employee_replay')} title=${this.t('call_overlay.employee_replay')}
                            @click=${() => this._employeeCommand(id, 'replay', state)}>
                            <platform-icon name="volume-up" size="18"></platform-icon>
                        </button>` : nothing}
                    ${ready && canSpeak && !state.replyId ? html`
                        <button type="button" class="ctrl employee-note" ?disabled=${recording}
                            ?data-filled=${state.notesCount > 0} aria-label=${note} title=${note}
                            @click=${() => this._employeeCommand(id, 'note', state)}>
                            <platform-icon name="pin" size="20"></platform-icon>
                        </button>` : nothing}
                    ${(ready || send) && canSpeak ? html`
                        <button type="button" class=${replay ? "ctrl" : "ctrl employee-ask"} ?disabled=${ready && recording}
                            aria-label=${action} title=${action}
                            @click=${() => this._employeeCommand(id, send ? 'send' : 'start', state)}>
                            <platform-icon name=${send ? (state.takingNote ? 'check' : 'send') : 'mic'} size="18"></platform-icon>
                        </button>` : nothing}
                    ${!ready && (mine || this._isLocalAdmin()) ? html`
                        <button type="button" class="ctrl" aria-label=${this.t('call_overlay.employee_stop')}
                            title=${this.t('call_overlay.employee_stop')}
                            @click=${() => this._employeeCommand(id, 'stop')}>
                            <platform-icon name="stop" size="18"></platform-icon>
                        </button>` : nothing}
                </div>
            </div>
        `;
    }

    _renderTile(tile: CallOverlayTile, idx: number, recording: boolean) {
        const name = this._resolveDisplayName(tile.participantIdentity);
        const display = tile.isLocal ? this.t('call_overlay.you') : name;
        const label = tile.isScreen ? this.t('call_overlay.screen_tile_suffix', { label: display }) : display;
        const tileClass = tile.isScreen ? 'tile screen' : 'tile';
        const isAdmin = this._isMeetingAdmin(tile.participantIdentity);
        const showActions = this._isLocalAdmin() && !tile.isLocal && !tile.isScreen
            && !isGuestSenderId(tile.participantIdentity);
        const menuOpen = this._participantMenuParticipantIdentity === tile.participantIdentity;
        const fsActive = this._fullscreenTileKey === tile.participantIdentity;
        const hueVar = syncAvatarHueVar(tile.participantIdentity || `tile-${idx}`);
        return html`
            <div class="${tileClass} motion-fade-in ${this._speakers.has(tile.participantIdentity) ? 'speaking' : ''}" style=${hueVar} data-idx=${idx} data-tile-key=${tile.participantIdentity}>
                ${showActions ? html`
                    <button
                        class="tile-btn tile-actions"
                        title=${this.t('call_overlay.participant_menu')}
                        @click=${(e: Event) => this._toggleParticipantMenu(tile.participantIdentity, e)}
                    ><platform-icon name="more-vertical" size="16"></platform-icon></button>
                    ${menuOpen ? html`
                        <div class="tile-action-menu motion-enter" @click=${(e: Event) => e.stopPropagation()}>
                            ${tile.employee ? html`
                                <button @click=${() => {
                                    this._closeMenus();
                                    void this._employeeCommand(tile.participantIdentity, 'remove');
                                }}>${this.t('call_overlay.employee_remove')}</button>
                            ` : isAdmin ? html`
                                <div style="padding:8px 10px;color:var(--sync-call-text-subtle);font-size:var(--text-xs);">
                                    ${this.t('call_overlay.participant_action_unavailable')}
                                </div>
                            ` : html`
                                <button @click=${(e: Event) => this._assignAdmin(tile.participantIdentity, e)}>
                                    ${this.t('call_overlay.promote_meeting_admin')}
                                </button>
                            `}
                        </div>
                    ` : ''}
                ` : ''}
                ${tile.employee ? this._renderEmployee(tile, tile.employee, name, recording) : tile.track
                    ? html`<video autoplay playsinline .muted=${tile.isLocal}
                        class=${tile.isLocal && !tile.isScreen ? 'self' : ''}
                        @playing=${this._onPlaying}></video>`
                    : html`<div class="avatar motion-enter">${initialsFromName(name)}</div>`}
                <span class="name">
                    ${tile.employee ? html`<strong class="ai-mark"><platform-icon name="sparkles" size="12"></platform-icon>${this.t('call_overlay.ai')}</strong>` : tile.micMuted ? html`<platform-icon name="mic-off" size="14" title=${this.t('call_overlay.mic_muted')}></platform-icon>` : nothing}
                    ${isAdmin ? html`<span class="crown" title=${this.t('call_overlay.meeting_admin')}><platform-icon name="zap" size="12"></platform-icon></span>` : ''}
                    <span class="participant-name" title=${label}>${label}</span>
                </span>
                ${tile.track ? html`
                    <button
                        class="tile-btn tile-fs ${fsActive ? 'active' : ''}"
                        title=${fsActive ? this.t('call_overlay.fullscreen_exit') : this.t('call_overlay.fullscreen_enter')}
                        @click=${(e: Event) => this._toggleTileFullscreen(tile.participantIdentity, e)}
                    ><platform-icon name=${fsActive ? 'minimize' : 'expand'} size="16"></platform-icon></button>
                ` : ''}
            </div>
        `;
    }

    _renderHeader() {
        const sliceState = this._callUiSel.value;
        const recordingStatus = sliceState ? sliceState.recordingStatus : 'idle';
        const showRec = recordingStatus === 'recording' || recordingStatus === 'starting' || recordingStatus === 'stopping';
        return html`
            <div class="header">
                <div class="header-left">
                    ${this._status === 'active' ? html`
                        ${this._reconnecting ? nothing : html`<span class="status-dot"></span>`}
                        <platform-elapsed-time .startedAt=${this._connectedAt}></platform-elapsed-time>
                    ` : nothing}
                </div>
                <div class="header-right">
                    ${showRec ? html`
                        <span class="recording-badge">
                            ${recordingStatus === 'recording' ? html`<span class="recording-dot"></span>` : ''}
                            REC
                        </span>
                    ` : ''}
                    ${this._tiles.length > 0 ? html`
                        <span class="people" title=${this.t('call_overlay.participants_abbr', { n: this._tiles.length })}>
                            <platform-icon name="users" size="16"></platform-icon>${this._tiles.length}
                        </span>
                    ` : nothing}
                    ${this._status === 'active' && this._isLocalAdmin() ? html`
                        <button type="button" class="ctrl header-icon-btn employee-picker" aria-label=${this.t('call_overlay.employees')}
                            title=${this.t('call_overlay.employees')} aria-expanded=${String(this._employeesOpen)}
                            @click=${this._toggleEmployees}>
                            <platform-icon name="sparkles" size="18"></platform-icon>
                        </button>
                        ${this._employeesOpen ? this._renderEmployees() : nothing}
                    ` : nothing}
                    ${this._showLoginInCall() ? html`
                        <button
                            type="button"
                            class="ctrl login-in-call"
                            title=${this.t('call_overlay.login_account_title')}
                            @click=${() => this._onOpenLogin()}
                        >${this.t('call_overlay.login_account')}</button>
                    ` : ''}
                    ${this.callId ? html`
                        <button type="button" class="ctrl header-icon-btn" title=${this.t('call_overlay.copy_link_title')} @click=${this._copyLink}>
                            ${this._copyLinkFeedback
                                ? html`<platform-icon name="check" size="16"></platform-icon>`
                                : html`<platform-icon name="copy" size="16"></platform-icon>`}
                        </button>
                    ` : ''}
                    <button
                        type="button"
                        class="ctrl header-icon-btn"
                        data-call-minimize
                        title=${this.t('call_overlay.minimize_title')}
                        @click=${(e: Event) => this._onMinimize(e)}
                    >
                        <platform-icon name="chevron-down" size="16"></platform-icon>
                    </button>
                </div>
            </div>
        `;
    }

    _deviceEnumConfig(listKey: keyof DeviceLists) {
        const list = this._deviceLists[listKey];
        if (!Array.isArray(list)) {
            throw new Error(`SyncCallOverlayModal._deviceEnumConfig: invalid list "${listKey}"`);
        }
        if (list.length === 0) {
            return { values: [{ value: '', label: this.t('call_overlay.no_devices') }] };
        }
        const values: { value: string; label: string }[] = [];
        let i = 0;
        for (const d of list) {
            if (!d || typeof d.deviceId !== 'string') {
                throw new Error('SyncCallOverlayModal._deviceEnumConfig: invalid device entry');
            }
            const label = typeof d.label === 'string' && d.label.length > 0
                ? d.label
                : this.t('call_overlay.device_fallback', { n: String(i + 1) });
            values.push({ value: d.deviceId, label });
            i += 1;
        }
        return { values };
    }

    _renderDevicesMenuFields() {
        return html`
            ${_canUseMediaDevices()
                ? (this._allMediaInputsEmpty()
                    ? html`<p class="menu-hint">${this.t('call_overlay.media_devices_empty_hint')}</p>`
                    : '')
                : html`<p class="menu-hint">${this.t('call_overlay.media_devices_insecure_hint')}</p>`}
            <div class="menu-section-title">${this.t('call_overlay.label_mic')}</div>
            <platform-field
                type="enum"
                mode="edit"
                pill-density="compact"
                .value=${this._activeDeviceId('audioinput')}
                .config=${this._deviceEnumConfig('audioinput')}
                @change=${this._onAudioInputChange}
            ></platform-field>
            ${this.callType !== 'audio' ? html`
                <div class="menu-section-title">${this.t('call_overlay.label_camera')}</div>
                <platform-field
                    type="enum"
                    mode="edit"
                    pill-density="compact"
                    .value=${this._activeDeviceId('videoinput')}
                    .config=${this._deviceEnumConfig('videoinput')}
                    @change=${this._onVideoInputChange}
                ></platform-field>
            ` : ''}
            ${this._audioOutputSupported ? html`
                <div class="menu-section-title">${this.t('call_overlay.label_speaker')}</div>
                <platform-field
                    type="enum"
                    mode="edit"
                    pill-density="compact"
                    .value=${this._activeDeviceId('audiooutput')}
                    .config=${this._deviceEnumConfig('audiooutput')}
                    @change=${this._onAudioOutputChange}
                ></platform-field>
            ` : ''}
        `;
    }

    _renderControls() {
        const prefs = this._prefsSel.value;
        const sliceState = this._callUiSel.value;
        const recordingStatus = sliceState ? sliceState.recordingStatus : 'idle';
        const recordingActive = recordingStatus === 'recording';
        const recordingBusy = recordingStatus === 'starting' || recordingStatus === 'stopping';
        const canRecord = this._isLocalAdmin();
        const chatOpen = !!(sliceState && sliceState.overlayChatOpen);
        const sfuReady = this._room && this._status === 'active';
        const compact = this._controlsCompact;
        const recordingMenuLabel = canRecord
            ? (recordingActive ? this.t('call_overlay.recording_stop') : this.t('call_overlay.recording_start_meeting'))
            : (recordingActive ? this.t('call_overlay.recording_tooltip_stop_denied') : this.t('call_overlay.recording_tooltip_start_denied'));
        return html`
            <div class="controls ${compact ? 'controls--compact' : ''}" @click=${(e: Event) => e.stopPropagation()}>
                <div class="slot-left">
                    ${!compact ? html`
                        <button class="ctrl" ?disabled=${!sfuReady} aria-expanded=${String(this._devicesMenuOpen)}
                            title=${this.t('call_overlay.devices_settings_title')} @click=${this._toggleDevicesMenu}>
                            <platform-icon name="settings" size="22"></platform-icon>
                        </button>
                        ${this._devicesMenuOpen ? html`
                            <div class="menu left motion-enter" @click=${(e: Event) => e.stopPropagation()}>
                                ${this._renderDevicesMenuFields()}
                            </div>
                        ` : ''}
                    ` : ''}
                </div>

                <div class="slot-center">
                    <button aria-pressed=${String(!this._micMuted)} class="ctrl ${this._micMuted ? '' : 'active'}" ?disabled=${!sfuReady || this._micBusy} @click=${() => this._toggleMedia(false)}
                        title=${this._micMuted ? this.t('call_overlay.mic_enable') : this.t('call_overlay.mic_disable')}>
                        <platform-icon name=${this._micMuted ? 'mic-off' : 'mic'} size="22"></platform-icon>
                    </button>
                    <button aria-pressed=${String(!this._camOff)} class="ctrl ${this._camOff ? '' : 'active'}" ?disabled=${!sfuReady || this._camBusy} @click=${() => this._toggleMedia(true)}
                        title=${this._camOff ? this.t('call_overlay.cam_enable') : this.t('call_overlay.cam_disable')}>
                        <platform-icon name=${this._camOff ? 'videocam-off' : 'videocam'} size="22"></platform-icon>
                    </button>
                    <button aria-pressed=${String(this._screenOn)} class="ctrl ${this._screenOn ? 'active' : ''}" ?disabled=${!sfuReady} @click=${this._toggleScreenShare}
                        title=${this._screenOn ? this.t('call_overlay.screen_share_stop') : this.t('call_overlay.screen_share_start')}>
                        <platform-icon name="screen-share" size="22"></platform-icon>
                    </button>
                    ${!compact ? html`
                        <button class="ctrl ${recordingActive ? 'recording-active' : ''}"
                            ?disabled=${!sfuReady || !canRecord || recordingBusy}
                            @click=${this._toggleRecording}
                            title=${recordingMenuLabel}>
                            <platform-icon name=${recordingActive ? 'stop' : 'fiber-manual-record'} size="22"></platform-icon>
                        </button>
                    ` : ''}
                    <button class="ctrl hangup" @click=${this._onHangup} title=${this.t('call_overlay.hangup_title')}>
                        <platform-icon name="phone-ended" size="22"></platform-icon>
                    </button>
                </div>

                <div class="slot-right">
                    <button aria-expanded=${String(chatOpen)} class="ctrl ${chatOpen ? 'chat-active' : ''}" @click=${this._toggleChatPanel}
                        title=${chatOpen ? this.t('call_overlay.chat_hide') : this.t('call_overlay.chat_show')}>
                        <platform-icon name="message-square" size="22"></platform-icon>
                    </button>
                    <button class="ctrl" ?disabled=${!sfuReady} aria-expanded=${String(this._moreMenuOpen)}
                        title=${this.t('call_overlay.more_menu')} @click=${this._toggleMoreMenu}>
                        <platform-icon name="more-vertical" size="22"></platform-icon>
                    </button>
                    ${this._moreMenuOpen ? html`
                        <div class="menu right motion-enter" @click=${(e: Event) => e.stopPropagation()}>
                            ${compact ? html`
                                <button type="button" class="menu-row-btn" @click=${this._toggleDevicesMenu}>
                                    <platform-icon name="settings" size="18"></platform-icon>
                                    <span>${this.t('call_overlay.devices_settings_title')}</span>
                                </button>
                                ${this._devicesMenuOpen ? html`
                                    <div class="menu-devices-inline">
                                        ${this._renderDevicesMenuFields()}
                                    </div>
                                ` : ''}
                                <div class="menu-section-title">${this.t('call_overlay.action_record')}</div>
                                <button
                                    type="button"
                                    class="menu-row-btn ${recordingActive ? 'recording-active' : ''}"
                                    ?disabled=${!sfuReady || !canRecord || recordingBusy}
                                    title=${recordingMenuLabel}
                                    @click=${(e: Event) => {
                                        e.stopPropagation();
                                        void this._toggleRecording();
                                    }}
                                >
                                    <platform-icon name=${recordingActive ? 'stop' : 'fiber-manual-record'} size="18"></platform-icon>
                                    <span>${recordingMenuLabel}</span>
                                </button>
                            ` : ''}
                            <div class="menu-section-title">${this.t('call_overlay.audio_quality')}</div>
                            <div class="menu-toggle-row">
                                <span class="menu-toggle-label">${this.t('call_overlay.noise_suppression')}</span>
                                <platform-switch aria-label=${this.t('call_overlay.noise_suppression')}
                                    size="sm"
                                    .checked=${prefs ? !!prefs.noiseSuppression : true}
                                    @change=${(e: CustomEvent<{ value?: unknown }>) => this._setNoiseSuppression(Boolean(e.detail && e.detail.value))}
                                ></platform-switch>
                            </div>
                            <div class="menu-toggle-row">
                                <span class="menu-toggle-label">${this.t('call_overlay.echo_cancellation')}</span>
                                <platform-switch aria-label=${this.t('call_overlay.echo_cancellation')}
                                    size="sm"
                                    .checked=${prefs ? !!prefs.echoCancellation : true}
                                    @change=${(e: CustomEvent<{ value?: unknown }>) => this._setEchoCancellation(Boolean(e.detail && e.detail.value))}
                                ></platform-switch>
                            </div>
                            <div class="menu-toggle-row">
                                <span class="menu-toggle-label">${this.t('call_overlay.auto_gain')}</span>
                                <platform-switch aria-label=${this.t('call_overlay.auto_gain')}
                                    size="sm"
                                    .checked=${prefs ? !!prefs.autoGainControl : true}
                                    @change=${(e: CustomEvent<{ value?: unknown }>) => this._setAutoGain(Boolean(e.detail && e.detail.value))}
                                ></platform-switch>
                            </div>
                        </div>
                    ` : ''}
                </div>
            </div>
        `;
    }

    _renderChatPanel() {
        const items = this._chatMessages();
        const me = this._myUserId();
        return html`
            <section class="chat-panel motion-enter" @click=${(e: Event) => e.stopPropagation()}>
                <div class="chat-header">
                    <span>${this.t('call_overlay.chat_panel_title')}</span>
                    <button class="chat-close" title=${this.t('call_overlay.chat_hide')} @click=${this._toggleChatPanel}>
                        <platform-icon name="close" size="14"></platform-icon>
                    </button>
                </div>
                <div class="chat-list" @scroll=${this._onChatScroll}>
                    ${(() => {
                        const older = this._olderHistory();
                        return html`
                            ${older.loading ? html`<p class="chat-older-status" role="status">${this.t('message_list.loading_history')}</p>` : ''}
                            ${older.error !== null ? html`<p class="chat-older-error" role="alert">${this.t('message_list.older_failed', { error: older.error })}</p>` : ''}
                        `;
                    })()}
                    ${items.length === 0 ? html`
                        <platform-empty-state icon="chat" title=${this.t('call_overlay.no_messages_yet')}></platform-empty-state>
                    ` : items.map((m: Record<string, unknown>) => {
                        const sender: Record<string, unknown> = isPlainRecord(m.sender) ? m.sender : {};
                        const senderName = typeof sender.display_name === 'string' && sender.display_name !== ''
                            ? sender.display_name
                            : (typeof sender.user_id === 'string' ? sender.user_id : this.t('call_overlay.participant_fallback'));
                        const isOwn = typeof sender.user_id === 'string' && sender.user_id === me;
                        const rawContents = m.contents;
                        if (rawContents !== undefined && rawContents !== null && !Array.isArray(rawContents)) {
                            throw new Error('sync call: message contents must be an array');
                        }
                        const text = (Array.isArray(rawContents) ? rawContents : [])
                            .filter((c: Record<string, unknown>) => c.type === 'text/plain' && isPlainRecord(c.data) && typeof c.data.body === 'string')
                            .map((c: Record<string, unknown>) => isPlainRecord(c.data) && typeof c.data.body === 'string' ? c.data.body : '')
                            .join('\n');
                        if (text === '') return nothing;
                        const time = typeof m.sent_at === 'string'
                            ? formatPlatformTime(m.sent_at, this.platformLocale)
                            : '';
                        const pending = m._pending === true;
                        const errorText = typeof m._error === 'string' && m._error !== '' ? m._error : null;
                        return html`
                            <article class="chat-item ${isOwn ? 'self' : ''}">
                                <div class="chat-meta">
                                    <span>${senderName}</span>
                                    <span>${time}</span>
                                </div>
                                <p class="chat-text">${text}</p>
                                ${pending ? html`<p class="chat-delivery" role="status">${this.t('message_bubble.send_pending')}</p>` : ''}
                                ${errorText !== null ? html`
                                    <div class="chat-delivery chat-delivery-failed" role="alert">
                                        <span>${this.t('message_bubble.send_failed_reason', { error: errorText })}</span>
                                        <button type="button" class="chat-retry" @click=${() => this._retryChatMessage(m)}>
                                            ${this.t('message_bubble.send_failed_action_resend')}
                                        </button>
                                    </div>
                                ` : ''}
                            </article>
                        `;
                    })}
                </div>
                <div class="chat-composer">
                    <textarea
                        class="chat-input"
                        data-canon="composer"
                        .value=${this._chatInput}
                        @input=${(e: Event) => {
                            const target = e.target;
                            if (!(target instanceof HTMLTextAreaElement)) return;
                            this._chatInput = target.value;
                        }}
                        @keydown=${this._onChatKeydown}
                        aria-label=${this.t('call_overlay.message_placeholder')}
                        placeholder=${this.t('call_overlay.message_placeholder')}
                        rows="1"
                    ></textarea>
                    <button class="chat-send"
                        ?disabled=${this._chatSending || this._chatInput.trim() === ''}
                        title=${this.t('call_overlay.send')}
                        aria-label=${this.t('call_overlay.send')}
                        @click=${() => void this._sendChatMessage()}>
                        ${this._chatSending
                            ? html`<platform-spinner size="18"></platform-spinner>`
                            : html`<platform-icon name="send" size="18"></platform-icon>`}
                    </button>
                </div>
            </section>
        `;
    }

    _renderLocalSharePip() {
        if (this._status !== 'active' || !this._screenOn || this._sharePipDismissed) {
            return nothing;
        }
        if (this.callType === 'audio') {
            return nothing;
        }
        if (this._pipDocVideoEl !== null) {
            return nothing;
        }
        const hasCam = this._localCameraTrackForPip();
        const actions = html`
            <div class="local-share-pip-actions">
                <button
                    type="button"
                    title=${this.t('call_overlay.share_pip_stop_screen')}
                    @click=${(e: Event) => {
                        e.stopPropagation();
                        void this._toggleScreenShare();
                    }}
                ><platform-icon name="screen-share" size="18"></platform-icon></button>
                <button
                    type="button"
                    title=${this.t('call_overlay.share_pip_hide')}
                    @click=${(e: Event) => {
                        e.stopPropagation();
                        this._dismissSharePip();
                    }}
                ><platform-icon name="close" size="18"></platform-icon></button>
            </div>
        `;
        if (!hasCam) {
            return html`
                <div class="local-share-pip local-share-pip--controls-only" @click=${(e: Event) => e.stopPropagation()}>
                    ${actions}
                </div>
            `;
        }
        return html`
            <div class="local-share-pip" @click=${(e: Event) => e.stopPropagation()}>
                <video autoplay playsinline muted></video>
                ${actions}
            </div>
        `;
    }

    _renderSharePipRestore() {
        if (this._status !== 'active' || !this._screenOn || !this._sharePipDismissed) {
            return nothing;
        }
        if (this.callType === 'audio') {
            return nothing;
        }
        return html`
            <button type="button" class="local-share-pip-restore" @click=${(e: Event) => {
                e.stopPropagation();
                void this._restoreSharePip();
            }}>${this.t('call_overlay.share_pip_show')}</button>
        `;
    }

    override render(): TemplateResult {
        const sliceState = this._callUiSel.value;
        if (this._status === 'error') {
            return html`
                ${this._renderHeader()}
                <div class="center-state motion-enter">
                    <platform-icon name="alert-circle" size="48"></platform-icon>
                    <div style="font-weight:600;color:var(--error);">${this.t('call_overlay.call_error_title')}</div>
                    <div style="opacity:0.65;max-width:380px;text-align:center;">${this._error === null ? '' : this._error}</div>
                    <button class="ctrl hangup" title=${this.t('call_overlay.hangup_title')} @click=${this._onHangup} style="margin-top:var(--space-3);">
                        <platform-icon name="close" size="20"></platform-icon>
                    </button>
                </div>
            `;
        }
        if (this._status === 'ended') {
            return html`<div class="center-state motion-enter"><platform-icon name="phone-ended" size="48"></platform-icon>
                <div>${this.t('call_overlay.call_ended')}</div></div>`;
        }
        const tiles = this._tiles;
        const me = this._myUserId();
        const recording = tiles.some(({ employee }) => employee?.speaker === me
            && (employee.phase === 'connecting' || employee.phase === 'listening'));
        const gridClass = ['empty', 'one', 'two', 'trio', 'four'][tiles.length] ?? 'many';
        const recError = sliceState && typeof sliceState.recordingError === 'string' ? sliceState.recordingError : '';
        const chatOpen = !!(sliceState && sliceState.overlayChatOpen);
        return html`
            ${this._renderHeader()}
            <div class="stage">
                ${this._status === 'connecting' ? html`
                    <div class="connecting motion-fade-in" role="status">
                        <div class="signal"><platform-icon name=${this.callType === 'audio' ? 'mic' : 'videocam'} size="28"></platform-icon></div>
                        ${this.t('call_overlay.connecting')}
                    </div>
                ` : nothing}
                ${this._reconnecting ? html`<div role="status" class="reconnecting motion-fade-in">${this.t('call_overlay.reconnecting')}</div>` : nothing}
                <div class="video-grid ${gridClass}">
                    ${repeat(tiles, tile => tile.participantIdentity, (tile, index) => this._renderTile(tile, index, recording))}
                </div>
                ${this._renderLocalSharePip()}
                ${this._renderSharePipRestore()}
                ${chatOpen ? this._renderChatPanel() : ''}
            </div>
            ${recError ? html`<div class="error-bar">${recError}</div>` : ''}
            ${this._renderControls()}
        `;
    }
}

customElements.define('sync-call-overlay-modal', SyncCallOverlayModal);
registerModalKind(SyncCallOverlayModal.modalKind, 'sync-call-overlay-modal');
