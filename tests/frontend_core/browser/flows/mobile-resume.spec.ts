import { expect } from '../helpers/render.js';
import { forgetMobileChat, mobileChatFor, rememberMobileChat } from '@platform/lib/utils/mobile-chat.js';
import { storageGet, storageGetJson, storageSet, storageSetJson } from '@platform/lib/utils/platform-storage.js';
import { platformStorageKey } from '@platform/lib/utils/storage-keys.js';
import { chatSessionRoute } from '../../../../apps/flows/ui/_helpers/chat-route.js';

describe('Холодный запуск мобильного диалога', () => {
    const key = platformStorageKey('core', 'flow_ui.mobile_chat');
    const chat = { userId: 'user', companyId: 'team', flowId: 'refund', branchId: 'review', contextId: 'ctx-1' };
    beforeEach(forgetMobileChat);
    afterEach(forgetMobileChat);

    it('оставляет только координаты последнего диалога, без текста, файлов и полномочий', () => {
        rememberMobileChat(chat);
        const current = { ...chat, contextId: 'ctx-2' };
        const sensitive = { ...current, token: 'secret', files: [new File(['secret'], 'note')], text: 'private' };
        rememberMobileChat(sensitive);
        expect(storageGetJson(key)).to.deep.equal(current);
        expect(mobileChatFor('user', 'team')).to.deep.equal(current);
    });

    it('изолирует пользователя и компанию, забывает диалог при выходе', () => {
        rememberMobileChat(chat);
        for (const [user, company] of [['other', 'team'], ['user', 'other'], ['', 'team'], ['user', '']]) {
            expect(mobileChatFor(user, company)).to.equal(null);
        }
        expect(mobileChatFor('user', 'team')).to.deep.equal(chat);
        forgetMobileChat();
        expect(mobileChatFor('user', 'team')).to.equal(null);
        expect(storageGetJson(key)).to.equal(null);
    });

    it('повреждённая запись не блокирует запуск и следующий диалог', () => {
        storageSet(key, '{"flowId":');
        expect(mobileChatFor('user', 'team')).to.equal(null);
        expect(storageGet(key)).to.equal(null);
        rememberMobileChat(chat);
        expect(mobileChatFor('user', 'team')).to.deep.equal(chat);
    });

    it('не превращает хранилище в источник внешних ссылок или переходов в другой раздел', () => {
        for (const part of ['flowId', 'branchId', 'contextId']) {
            for (const bad of ['.', '..', 'https://elsewhere.test/', '//host', 'x%2Fy', 'x?next', 'x#y', '', null, 1]) {
                storageSetJson(key, { ...chat, [part]: bad });
                expect(mobileChatFor('user', 'team')).to.equal(null);
            }
        }
    });

    it('навигация и восстановление сохраняют ту же сессию в нужной ветке', () => {
        const params = { flowId: 'refund', sessionId: 'refund:ctx-1' };
        expect(chatSessionRoute('refund', 'default', params.sessionId)).to.deep.equal({ route: 'flow_chat_session', params });
        expect(chatSessionRoute('refund', 'review', params.sessionId)).to.deep.equal({
            route: 'flow_chat_branch_session', params: { ...params, branchId: 'review' },
        });
    });
});
