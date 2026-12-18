import { expect } from '../helpers/render.js';
import { buildUserMessage, randomUuid } from '@platform/lib/a2a/a2a-codec.js';
import { historyHasUserMessage } from '@platform/lib/a2a/a2a-task-queries.js';
import { FlowUIStore } from '@platform/lib/flow-ui/runtime/flow-ui-store.js';

describe('подтверждение отправки сообщения', () => {
    it('не принимает одинаковый текст, чужую роль и другой идентификатор за подтверждение', () => {
        const turn = { contextId: randomUuid(), taskId: randomUuid(), text: 'Проверить возврат' };
        const first = buildUserMessage(turn);
        const second = buildUserMessage(turn);
        expect(second.messageId).not.to.equal(first.messageId);
        expect(historyHasUserMessage([first], second.messageId)).to.equal(false);
        expect(historyHasUserMessage([{ ...second, role: 'ROLE_AGENT' }], second.messageId)).to.equal(false);
        expect(historyHasUserMessage([first, second], second.messageId)).to.equal(true);
    });

    it('не возобновляет отменённый ход при возвращении сети', async () => {
        const store = new FlowUIStore();
        const previous = new AbortController();
        const current = new AbortController();
        const resumed: string[] = [];
        store.setOffline(true);
        const canceledWait = store.whenOnline(previous.signal).then(() => resumed.push('canceled'), (error: unknown) => error);
        const live = store.whenOnline(current.signal).then(() => resumed.push('live'));
        previous.abort();
        store.emitChange();
        expect(await canceledWait).to.equal(previous.signal.reason);
        expect(resumed).to.deep.equal([]);
        store.setOffline(false);
        await live;
        expect(resumed).to.deep.equal(['live']);
        await store.whenOnline(current.signal);
        expect(await store.whenOnline(previous.signal).catch((error: unknown) => error)).to.equal(previous.signal.reason);
    });
});
