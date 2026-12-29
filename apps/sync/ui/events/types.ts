/**
 * Sync domain push event-type constants (slash-канон).
 *
 * Pages/modals импортируют отсюда; литералы вне
 * `events/resources` / `events/types` запрещены CI.
 */

export const SYNC_OVERLAY_OPENED = 'sync/call_ui/overlay_opened';
export const SYNC_HANGUP_REQUESTED = 'sync/call_ui/hangup_requested';
export const SYNC_CALL_INCOMING = 'sync/call/incoming';
export const SYNC_CALL_ENDED = 'sync/call/ended';
export const SYNC_GIT_RESOURCE_UPSERTED = 'sync/git_resource/upserted';
export const SYNC_CHANNELS_CREATED = 'sync/channels/created';
