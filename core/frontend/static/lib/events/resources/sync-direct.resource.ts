import type {ControllerFor} from '../../base/use-resource.js';
import {CoreEvents, createAsyncOp} from '../index.js';
import type {ChannelRead} from '../wire/sync.gen.js';

/** Sync resolves an existing conversation for this pair before creating one. */
export const syncDirectOp = createAsyncOp<ChannelRead>({
    name: 'sync/direct',
    transport: 'ws',
    wsTimeoutMs: 8_000,
    commandType: 'sync/channels/create_requested',
    restMirror: {method: 'POST', path: '/sync/api/v1/channels/'},
    silent: true,
});

declare module '@platform/lib/events/factory-registry.js' {
    interface PlatformFactoryRegistry {
        'sync/direct': typeof syncDirectOp;
    }
}

export async function resolveDirectChannel(op: ControllerFor<'sync/direct'>, peerId: string) {
    if (!peerId || op.busy) return null;
    const auth = op.bus.getState().auth;
    const channel = await op.run({type: 'direct', member_ids: [peerId]});
    const current = op.bus.getState().auth;
    if (current.activeCompanyId !== auth.activeCompanyId || current.user?.user_id !== auth.user?.user_id) return null;
    if (channel?.type === 'direct' && channel.peer?.user_id === peerId && channel.channel_id) return channel.channel_id;
    op.bus.dispatch(CoreEvents.UI_TOAST_SHOW, {type: 'error', i18n_key: 'platform:user_info_modal.direct_failed'});
    return null;
}
