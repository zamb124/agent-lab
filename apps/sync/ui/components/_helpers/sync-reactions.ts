import type { ControllerFor, OpController } from '@platform/lib/base/use-resource.js';
import { isPlainRecord } from '@platform/lib/events/payload.js';

export function myReaction(message: Record<string, unknown>, userId: string): string | undefined {
    if (!userId || !Array.isArray(message.reactions)) return;
    const own: unknown = message.reactions.find(r => isPlainRecord(r) && r.user_id === userId);
    return isPlainRecord(own) && typeof own.emoji === 'string' ? own.emoji : undefined;
}

/** All entry points use the same pending state and explicit removal contract. */
export async function toggleReaction(
    ui: ControllerFor<'sync/chat_ui'>, op: OpController, message: Record<string, unknown>, userId: string, emoji: string,
) {
    const {channel_id: channelId, message_id: messageId} = message;
    if (!userId || !emoji || typeof channelId !== 'string' || !channelId || typeof messageId !== 'string' || !messageId) {
        throw new Error('sync: reaction target required');
    }
    if (ui.value.reactionPending[messageId]) return;
    const remove = myReaction(message, userId) === emoji;
    ui.startReaction({messageId, emoji});
    const saved = await op.run({channel_id: channelId, message_id: messageId, emoji: remove ? null : emoji});
    if (saved !== null) {
        ui.finishReaction({messageId});
        return;
    }
    const error = op.error;
    if (!error) throw new Error('sync: reaction failure message required');
    ui.failReaction({messageId, message: error});
}
