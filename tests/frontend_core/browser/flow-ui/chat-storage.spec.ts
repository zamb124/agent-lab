import { expect } from '../helpers/render.js';
import { ChatStorage } from '@platform/lib/utils/chat-storage.js';
import { platformStorageKey } from '@platform/lib/utils/storage-keys.js';
import { flushChatStorage, prepareChatStorage, storageGet, storageRemove, storageSet } from '@platform/lib/utils/platform-storage.js';
import { chatProfileKey, persistLlmSelection, storedLlmSelection } from '@platform/lib/flow-ui/runtime/llm-selection.js';

describe('состояние диалога в IndexedDB', () => {
    const route = platformStorageKey('core', 'flow_ui.mobile_chat');
    const drafts = platformStorageKey('core', 'flow_ui.mobile_drafts');
    const deliveries = platformStorageKey('core', 'flow_ui.delivery');
    const delivery = deliveries + ':user:company:case';
    const other = platformStorageKey('core', 'theme');
    const models = platformStorageKey('core', 'flow_ui.llm_selection');

    it('переоткрывает записи после транзакции и не оживляет удалённое при старте', async () => {
        const previous = storageGet(other);
        const draft = JSON.stringify({ case: { text: 'Вопрос', count: 1, selection: 'local' } });
        storageSet(drafts, draft);
        storageSet(models, 'first');
        storageSet(other, 'dark');
        try {
            const first = await ChatStorage.open(localStorage);
            expect(first.owns(other)).to.equal(false);
            expect(first.keys('platform:core:unrelated')).to.equal(null);
            expect(storageGet(other)).to.equal('dark');
            expect(storageGet(drafts)).to.equal(null);
            expect(first.get(drafts)).to.equal(draft);
            expect(first.get(models)).to.equal('first');
            expect(storageGet(models)).to.equal(null);
            first.set(models, null);
            first.set(route, 'dialog');
            first.set(drafts, null);
            first.set(delivery, 'command');
            await first.flush();
            const second = await ChatStorage.open(localStorage);
            expect(second.get(route)).to.equal('dialog');
            expect(second.get(drafts)).to.equal(null);
            expect(second.keys(deliveries)).to.include(delivery);
            expect(second.get(delivery)).to.equal('command');
            second.set(delivery, null);
            second.set(route, null);
            await second.flush();
            storageSet(drafts, draft);
            storageSet(models, 'stale');
            const last = await ChatStorage.open(localStorage);
            expect(last.get(models)).to.equal(null);
            expect(storageGet(models)).to.equal(null);
            expect(last.get(drafts)).to.equal(null);
            expect(last.get(route)).to.equal(null);
            expect(last.get(delivery)).to.equal(null);
            expect(storageGet(drafts)).to.equal(null);
        } finally {
            storageRemove(drafts);
            storageRemove(models);
            if (previous === null) storageRemove(other);
            else storageSet(other, previous);
        }
    });

    it('обновляет v1 без возврата удалённых команд и сохраняет выбор для каждого диалога', async () => {
        const database = platformStorageKey('core', 'flow_ui.recovery');
        await new Promise<void>((resolve, reject) => {
            const remove = indexedDB.deleteDatabase(database);
            remove.onerror = () => reject(remove.error);
            remove.onblocked = () => reject(new Error('Open recovery database'));
            remove.onsuccess = () => resolve();
        });
        await new Promise<void>((resolve, reject) => {
            const request = indexedDB.open(database, 1);
            request.onupgradeneeded = () => {
                const rows = request.result.createObjectStore('records', { keyPath: 'key' });
                rows.put({ key: drafts, value: 'current' });
            };
            request.onerror = () => reject(request.error);
            request.onsuccess = () => {
                request.result.close();
                resolve();
            };
        });
        const a = chatProfileKey('a', 'company', 'user', 'lara', 'default', '1');
        const b = chatProfileKey('a', 'company', 'user', 'lara', 'default', '2');
        const choice = { provider: 'groq', model: 'openai/gpt-oss-20b' };
        storageSet(drafts, 'obsolete');
        storageSet(delivery, 'deleted');
        storageSet(models, JSON.stringify({ [a]: choice }));
        await prepareChatStorage();
        expect(storedLlmSelection(a)).to.deep.equal(choice);
        expect(storedLlmSelection(b)).to.equal(null);
        expect(storageGet(drafts)).to.equal('current');
        expect(storageGet(delivery)).to.equal(null);
        persistLlmSelection(b, choice);
        persistLlmSelection(a, null);
        await flushChatStorage();
        const reopened = await ChatStorage.open(localStorage);
        expect(reopened.get(models)).to.equal(JSON.stringify({ [b]: choice }));
        expect(reopened.get(drafts)).to.equal('current');
        expect(reopened.get(delivery)).to.equal(null);
        expect(Object.keys(localStorage)).not.to.include(models);
        persistLlmSelection(b, null);
        await flushChatStorage();
        expect((await ChatStorage.open(localStorage)).get(models)).to.equal(null);
    });
});
