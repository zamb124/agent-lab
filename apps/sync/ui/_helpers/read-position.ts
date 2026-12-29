import {before} from '@platform/lib/utils/instant.js';
import type {ChannelRead} from '@platform/lib/events/wire/sync.gen.js';
import type {ReadPosition, SyncChannelsSlice} from '../events/sync.types.js';

/** The timeline, unread counts and read receipts share the server's (sent_at, message_id) order. */
export function covers(position: ReadPosition | undefined, at: string, id: string): boolean {
    if (!position || before(position.at, at)) return false;
    return position.id === null || before(at, position.at) || position.id >= id;
}

export function viewerPosition(channel: ChannelRead | undefined): ReadPosition | undefined {
    return channel?.last_read_at ? {at: channel.last_read_at, id: channel.last_read_message_id ?? null} : undefined;
}

export function peerPosition(channels: SyncChannelsSlice, channelId: string): ReadPosition | undefined {
    const channel = channels.items.find(item => item.channel_id === channelId);
    const live = channels.peerReadByChannel[channelId];
    if (!channel?.peer_last_read_at) return live;
    const saved = {at: channel.peer_last_read_at, id: channel.peer_last_read_message_id ?? null};
    return live?.id && !covers(saved, live.at, live.id) ? live : saved;
}
