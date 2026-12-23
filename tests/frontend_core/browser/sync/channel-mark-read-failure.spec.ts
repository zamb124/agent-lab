/**
 * Отметка прочтения не сдвигает ленту. Под шапкой видна только ошибка.
 */

import { useChannel } from './channel-fixture.js';
import { shot } from '../helpers/screenshot.js';
import { expect, elementUpdated, waitUntil } from '../helpers/render.js';
import { getPlatformBus } from '@platform/lib/events/index.js';
import { SYNC_MESSAGE_CREATED } from '../../../../apps/sync/ui/events/types.js';
import { channelMarkReadOp } from '../../../../apps/sync/ui/events/resources/channels.resource.js';
import { q, qs, shadow } from '../helpers/dom.js';

const SHOT_PENDING = '/tmp/sync-mark-read-pending.png';
const SHOT_FAILED = '/tmp/sync-mark-read-failed.png';
const CHANNEL_ID = 'ch-read';
const FAILURE = 'read cursor rejected';

const MESSAGE = {
    message_id: 'm-read',
    channel_id: CHANNEL_ID,
    contents: [{ type: 'text/plain', data: { body: 'Нужно посмотреть' }, order: 0 }],
    sender: { user_id: 'user-other', display_name: 'Аня' },
    sent_at: '2026-11-28T12:00:00Z',
    status: 'delivered',
};

describe('sync channel mark read', () => {
    const channel = useChannel({
        channelId: CHANNEL_ID, failure: FAILURE, pending: 'read', unread: 2, messages: [MESSAGE],
    });

    it('при открытии и новом сообщении лента не сдвигается, при отказе видна ошибка', async () => {
        const { stage, root, page, list } = await channel.mount();
        const composer = qs(root, 'sync-message-composer');
        const bus = getPlatformBus();
        const marking = () => channelMarkReadOp.selectors.busy(bus.getState());
        const layout = () => {
            const { top, height } = list.getBoundingClientRect();
            return { top, height, composerTop: composer.getBoundingClientRect().top };
        };
        await waitUntil(() => marking() && q(shadow(list), 'sync-message-bubble') !== null);
        await elementUpdated(page);
        expect(q(root, '[role="status"]')).to.equal(null);
        const initial = layout();
        expect(initial.height).to.be.greaterThan(0);
        channel.confirm();
        await waitUntil(() => !marking());
        await elementUpdated(page);
        expect(layout()).to.deep.equal(initial);

        bus.dispatch(SYNC_MESSAGE_CREATED, {
            ...MESSAGE,
            message_id: 'm-sent',
            sender: { user_id: 'user-me', display_name: 'Я' },
            contents: [{ type: 'text/plain', data: { body: 'Смотрю' }, order: 0 }],
        }, { source: 'ws' });
        await waitUntil(marking);
        await elementUpdated(page);
        expect(q(root, '[role="status"]')).to.equal(null);
        expect(layout()).to.deep.equal(initial);
        await shot(stage, SHOT_PENDING);
        await channel.reject();
        await waitUntil(() => {
            const alert = q(root, '[role="alert"]');
            return alert !== null && (alert.textContent ?? '').includes('Could not mark as read: read cursor rejected');
        });
        const bubble = qs(shadow(list), 'sync-message-bubble');
        expect(shadow(bubble).textContent).to.include('Нужно посмотреть');
        await shot(stage, SHOT_FAILED);
    });
});
