/** File previews follow their source channel even if the viewer is minimized or the chat changes. */
export function syncFileScope(channelId: unknown): string {
    if (typeof channelId !== 'string' || !channelId) throw new Error('Sync file requires a channel');
    return `sync_channel:${channelId}`;
}
