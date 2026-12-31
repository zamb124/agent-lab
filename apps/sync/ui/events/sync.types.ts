/**
 * Типы контроллеров и slice Sync UI.
 *
 * Динамические actions фабрик (`useSlice`/`useOp`/`useResource`) видны на
 * контроллере только через index-signature `[action: string]: unknown` —
 * не вызываемы без сужения. Здесь — типизированные интерфейсы контроллеров
 * и shape slice'ов, чтобы компоненты не размножали `Record<string, unknown>`-касты.
 */

import type {
    OpController,
    ResourceController,
    SliceController,
} from '@platform/lib/base/use-resource.js';
import type {
    ResourceCollectionSlice,
    ResourceItem,
} from '@platform/lib/events/factories/resource-collection.js';
import type { ChannelRead, SupportChangedPayload } from '@platform/lib/events/wire/sync.gen.js';

export type SyncAction = (payload?: unknown) => void;

/** Элементы sync-ресурсов (канал/сообщение/участник) — свободная форма payload. */
export type SyncItem = ResourceItem;

// ============================================================================
// sync/chat_ui (chat-ui.resource.ts)
// ============================================================================

export interface SyncChatUiSlice extends Record<string, unknown> {
    selectionMode: boolean;
    selectedMessageIds: readonly unknown[];
    deletingMessageIds: readonly unknown[];
    deleteErrors: Readonly<Record<string, string>>;
    reactionPending: Readonly<Record<string, string>>;
    reactionErrors: Readonly<Record<string, string>>;
    forwardModal: unknown;
    pinnedNavigateIndex: number;
    supportChatsOpen: boolean;
    inboxPosition: {userId: string; filter: string; offset: number; query: string; index: number; message: string} | null;
    sidebarSearchQuery: string;
    sidebarSearchScope: string;
}


// ============================================================================
// sync/messages_store (messages.resource.ts)
// ============================================================================

/** Данные ленты сообщений одного канала внутри messages_store. */
export interface SyncChannelMessagesData extends Record<string, unknown> {
    page: {
        id: string;
        older: boolean;
        changes: Readonly<Record<string, {created: boolean; patch: Record<string, unknown>} | null>>;
    } | null;
    loadedId: string | null;
    items: readonly Record<string, unknown>[];
    pendingByLocalId: Readonly<Record<string, Record<string, unknown>>>;
    earlySupport: readonly (Pick<SupportChangedPayload, 'channel_id' | 'message_id' | 'support_thread_id'>
        & Partial<SupportChangedPayload> & {thread_anchor?: boolean})[];
    olderError: string | null;
    error: string | null;
    pagination: {
        oldestCursor: string | null;
    };
}

export interface SyncDraft {
    readonly channelId: string;
    readonly text: string;
    readonly attachments: readonly Record<string, unknown>[];
    readonly callId: string;
}

export interface SyncMessagesStoreSlice extends Record<string, unknown> {
    drafts: Readonly<Record<string, SyncDraft>>;
    byChannelId: Readonly<Record<string, SyncChannelMessagesData>>;
    replyToMessageId: string | null;
    editMessageId: string | null;
    contextMenuTarget: unknown;
    flashMessageId: string | null;
    flashSeq: number;
}


// ============================================================================
// sync/call_ui (calls.resource.ts)
// ============================================================================

export type MediaRoute = Exclude<import('../_helpers/direct-call.js').DirectCall['route'], 'closed'> | 'reconnecting';

export interface SyncCallUiSlice extends Record<string, unknown> {
    activeCall: Record<string, unknown> | null;
    overlayMinimized: boolean;
    mediaRoute: MediaRoute;
    overlayChatOpen: boolean;
    recordingStatus: string;
    recordingId: string | null;
    recordingError: unknown;
    callsChangedDuringLoad: readonly string[] | null;
    activeCallChannels: Readonly<Record<string, { call_id: string; call_type: string }>>;
}


// ============================================================================
// sync/presence (presence.resource.ts)
// ============================================================================

export interface SyncPresenceSlice extends Record<string, unknown> {
    nextPruneAt: number | null;
    typingByChannel: Readonly<Record<string, Readonly<Record<string, { thread_id: string | null; ts: number }>>>>;
}

// ============================================================================
// sync/call_prefs (call-prefs.resource.ts)
// ============================================================================

export interface SyncCallPrefsSlice extends Record<string, unknown> {
    cameraEnabled: boolean;
    noiseSuppression: boolean;
    echoCancellation: boolean;
    autoGainControl: boolean;
    deviceIds: Readonly<{ audioinput: string; videoinput: string; audiooutput: string }>;
    hydrated: boolean;
}


// ============================================================================
// sync/threads (threads.resource.ts)
// ============================================================================

export interface SyncThreadsSlice extends ResourceCollectionSlice {
    selectedThreadId: string | null;
    selectedReplyId: string | null;
    byChannelId: Readonly<Record<string, readonly SyncItem[]>>;
}


// ============================================================================
// Общие alias для `useOp`/`useResource` без специальных actions.
// ============================================================================

// ============================================================================
// sync/channels (channels.resource.ts)
// ============================================================================

export interface ReadPosition {
    at: string;
    id: string | null;
}

export interface SyncChannelsSlice extends ResourceCollectionSlice<ChannelRead> {
    selectedChannelId: string | null;
    peerReadByChannel: Readonly<Record<string, ReadPosition>>;
    membersByChannel: Readonly<Record<string, readonly SyncItem[]>>;
}


