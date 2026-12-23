import { randomUuid } from '@platform/lib/utils/uuid.js';
import { expect } from '../helpers/render.js';
import { buildUserMessage } from '@platform/lib/a2a/a2a-codec.js';
import { confirmsTurn, historyHasUserMessage } from '@platform/lib/a2a/a2a-task-queries.js';
import { A2aDeliveries, clearDeliveries } from '@platform/lib/a2a/a2a-delivery.js';
import { chatProfileKey } from '@platform/lib/components/llm/llm-selection.js';
import { storageGetJson, storageGroupKeys } from '@platform/lib/utils/platform-storage.js';
import { platformStorageKey } from '@platform/lib/utils/storage-keys.js';
import { FlowUIStore } from '@platform/lib/flow-ui/runtime/flow-ui-store.js';

describe('подтверждение отправки сообщения', () => {
    const profile = chatProfileKey('/flows', 'company', 'owner', 'support', 'default');
    const group = platformStorageKey('core', 'flow_ui.delivery');
    const turn = () => buildUserMessage({ contextId: randomUuid(), taskId: randomUuid(), text: 'private text' });
    beforeEach(clearDeliveries);
    afterEach(clearDeliveries);

    it('сохраняет только идентификаторы и время и не переносит команду между профилями', () => {
        const message = turn();
        const saved = new A2aDeliveries(profile).begin(message);
        const keys = storageGroupKeys(group);
        expect(keys).to.have.length(1);
        for (const key of keys) {
            expect(storageGetJson(key)).to.have.all.keys('contextId', 'taskId', 'messageId', 'started');
            expect(key).not.to.contain('private text');
        }
        const restored = new A2aDeliveries(profile);
        expect(restored.pending(null)).to.include(saved);
        expect(restored.pending(saved.contextId)).to.include(saved);
        expect(restored.pending('another')).to.equal(null);
        for (const other of [
            chatProfileKey('/other', 'company', 'owner', 'support', 'default'),
            chatProfileKey('/flows', 'other', 'owner', 'support', 'default'),
            chatProfileKey('/flows', 'company', 'other', 'support', 'default'),
            chatProfileKey('/flows', 'company', 'owner', 'other', 'default'),
            chatProfileKey('/flows', 'company', 'owner', 'support', 'other'),
        ]) expect(new A2aDeliveries(other).pending(null)).to.equal(null);
        restored.finish(saved);
        expect(storageGroupKeys(group)).to.deep.equal([]);
    });

    it('позднее завершение первого хода не стирает второй ход той же задачи', () => {
        const current = new A2aDeliveries(profile);
        const next = new A2aDeliveries(profile);
        const message = turn();
        const saved = current.begin(message);
        expect(() => next.begin(message)).to.throw('already pending');
        next.finish(saved);
        const newer = next.begin({ ...message, messageId: randomUuid() });
        current.finish(saved);
        expect(next.pending(saved.contextId)).to.include(newer);
        expect(next.pending('unrelated')).to.equal(null);
    });

    it('выход отзывает все ожидания и запрещает запись старому клиенту', () => {
        const first = new A2aDeliveries(profile);
        const saved = first.begin(turn());
        const another = first.begin(turn());
        expect(first.pending(saved.contextId)).to.include(saved);
        expect(first.pending(another.contextId)).to.include(another);
        clearDeliveries();
        expect(storageGroupKeys(group)).to.have.length(0);
        expect(() => first.begin(turn())).to.throw('inactive delivery');
        const second = new A2aDeliveries(profile);
        const current = second.begin(turn());
        expect(first.pending(null)).to.equal(null);
        expect(second.pending(null)).to.include(current);
    });

    it('для продолжения задачи нужны исходные контекст, задача, роль и идентификатор хода', () => {
        const message = turn();
        const task = { id: message.taskId, contextId: message.contextId, history: [message] };
        expect(confirmsTurn(task, message)).to.equal(true);
        expect(confirmsTurn({ ...task, id: randomUuid() }, message)).to.equal(false);
        expect(confirmsTurn({ ...task, contextId: randomUuid() }, message)).to.equal(false);
        expect(confirmsTurn({ ...task, history: [{ ...message, role: 'ROLE_AGENT' }] }, message)).to.equal(false);
        expect(confirmsTurn(task, { ...message, messageId: randomUuid() })).to.equal(false);
    });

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
