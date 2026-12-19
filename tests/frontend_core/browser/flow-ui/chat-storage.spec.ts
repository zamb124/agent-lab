import { expect } from '../helpers/render.js';
import { ChatStorage } from '@platform/lib/utils/chat-storage.js';
import { platformStorageKey } from '@platform/lib/utils/storage-keys.js';
import { storageGet, storageRemove, storageSet } from '@platform/lib/utils/platform-storage.js';

describe('состояние диалога в IndexedDB', () => {
    const route = platformStorageKey('core', 'flow_ui.mobile_chat');
    const drafts = platformStorageKey('core', 'flow_ui.mobile_drafts');
    const deliveries = platformStorageKey('core', 'flow_ui.delivery');
    const delivery = deliveries + ':user:company:case';
    const other = platformStorageKey('core', 'theme');

    it('переоткрывает записи после транзакции и не оживляет удалённое при старте', async () => {
        const previous = storageGet(other);
        const draft = JSON.stringify({ case: { text: 'Вопрос', count: 1, selection: 'local' } });
        storageSet(drafts, draft);
        storageSet(other, 'dark');
        try {
            const first = await ChatStorage.open(localStorage);
            expect(first.owns(other)).to.equal(false);
            expect(first.keys('platform:core:unrelated')).to.equal(null);
            expect(storageGet(other)).to.equal('dark');
            expect(storageGet(drafts)).to.equal(null);
            expect(first.get(drafts)).to.equal(draft);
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
            const last = await ChatStorage.open(localStorage);
            expect(last.get(drafts)).to.equal(null);
            expect(last.get(route)).to.equal(null);
            expect(last.get(delivery)).to.equal(null);
            expect(storageGet(drafts)).to.equal(null);
        } finally {
            storageRemove(drafts);
            if (previous === null) storageRemove(other);
            else storageSet(other, previous);
        }
    });
});
