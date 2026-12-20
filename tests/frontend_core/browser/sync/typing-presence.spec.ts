import { expect } from '../helpers/render.js';
import { bootstrapTestBus, resetPlatformState } from '../helpers/reset.js';
import { getPlatformBus } from '@platform/lib/events/index.js';
import { channelsResource } from '../../../../apps/sync/ui/events/resources/channels.resource.js';
import { presenceResource } from '../../../../apps/sync/ui/events/resources/presence.resource.js';
import { TYPING_TTL_MS } from '../../../../apps/sync/ui/_helpers/sync-typing.js';

describe('Sync typing indicators', () => {
    beforeEach(() => {
        resetPlatformState();
        bootstrapTestBus({ factories: [channelsResource, presenceResource] });
    });

    function typing(id: string, active: boolean) {
        getPlatformBus().dispatch('sync/channel/typing', {
            channel_id: id, user: { user_id: 'peer' }, typing: active,
        }, { source: 'system' });
    }

    it('keeps typing out of channel data and expires each peer independently', () => {
        const bus = getPlatformBus();
        const read = () => presenceResource.selectors.slice(bus.getState());
        const channels = bus.getState().syncChannels;
        const clock = Date.now;
        let now = clock();
        try {
            Date.now = () => now;
            expect(read().nextPruneAt).to.equal(null);
            typing('one', true);
            const first = now + TYPING_TTL_MS;
            now += 500;
            typing('two', true);
            expect(read().nextPruneAt).to.equal(first);
            expect(bus.getState().syncChannels).to.equal(channels);
            now = first;
            bus.dispatch(presenceResource.actions.pruneTyping, null);
            expect(Object.keys(read().typingByChannel)).to.deep.equal(['two']);
            expect(read().nextPruneAt).to.equal(first + 500);
            typing('two', false);
            expect(read().nextPruneAt).to.equal(null);
            typing('one', true);
            bus.dispatch('sync/context/company_cleared', null);
            expect(read().typingByChannel).to.deep.equal({});
            expect(read().nextPruneAt).to.equal(null);
        } finally {
            Date.now = clock;
        }
    });
});
