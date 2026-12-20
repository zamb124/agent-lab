import { demoLoginTarget, loginReturnPath, mobileLauncherTarget, mobileSessionRedirect } from '@platform/lib/utils/auth-redirect.js';
import { EventBus } from '@platform/lib/events/bus.js';
import { CoreEvents } from '@platform/lib/events/contract.js';
import { createRouterEffect } from '@platform/lib/events/effects/router.effect.js';
import { EventLog } from '@platform/lib/events/log.js';
import { buildPlatformReducer } from '@platform/lib/events/reducers/index.js';
import { expect, waitUntil } from '../helpers/render.js';
import { forgetMobileChat, mobileChatFor, rememberMobileChat } from '@platform/lib/utils/mobile-chat.js';
import { storageGet, storageGetJson, storageSet, storageSetJson } from '@platform/lib/utils/platform-storage.js';
import { platformStorageKey } from '@platform/lib/utils/storage-keys.js';
import { chatSessionRoute } from '../../../../apps/flows/ui/_helpers/chat-route.js';

describe('Холодный запуск мобильного диалога', () => {
    const key = platformStorageKey('core', 'flow_ui.mobile_chat');
    const chat = { userId: 'user', companyId: 'team', flowId: 'refund', branchId: 'review', contextId: 'ctx-1' };
    beforeEach(forgetMobileChat);
    afterEach(forgetMobileChat);

    const login = new URL('https://team.example.test/login#linnex-resume');
    const flows = '/flows/#linnex-resume';

    it('после демовхода открывает чаты в Agents и рабочий стол в Linnex, всегда в компании с сервера', () => {
        const entry = new URL('https://lvh.me:19483/login#linnex-resume');
        const dashboard = 'https://demo.lvh.me:19483/dashboard';
        expect(demoLoginTarget(entry, dashboard)).to.equal(dashboard);
        entry.searchParams.set('redirect_uri', entry.origin + '/flows/');
        expect(demoLoginTarget(entry, dashboard)).to.equal('https://demo.lvh.me:19483' + flows);
        for (const uri of ['https://other.lvh.me:19483/flows/', entry.origin + '/flows/private', 'invalid']) {
            entry.searchParams.set('redirect_uri', uri);
            expect(demoLoginTarget(entry, dashboard)).to.equal(dashboard);
        }
    });

    it('пропускает открытие хранилища только при запуске с иконки на общем домене', () => {
        rememberMobileChat(chat);
        const entry = new URL('https://lvh.me:19483/login#linnex-resume');
        expect(mobileLauncherTarget(entry)).to.equal('/dashboard#linnex-resume');
        entry.searchParams.set('redirect_uri', entry.origin + '/flows/');
        expect(mobileLauncherTarget(entry)).to.equal(flows);
        for (const path of ['/login', '/dashboard#linnex-resume', flows, '/login?redirect_uri=invalid#linnex-resume',
            'https://team.lvh.me:19483/login#linnex-resume']) {
            expect(mobileLauncherTarget(new URL(path, entry))).to.equal(null);
        }
        for (const url of [entry.origin + '/flows/a/session/b', 'https://other.lvh.me:19483/flows/']) {
            entry.searchParams.set('redirect_uri', url);
            expect(mobileLauncherTarget(entry)).to.equal(null);
        }
        expect(mobileChatFor('user', 'team')).to.deep.equal(chat);
    });

    it('при запуске обоих приложений сразу выбирает Flows и не зацикливает сам Flows', () => {
        rememberMobileChat(chat);
        const agents = new URL(login);
        agents.searchParams.set('redirect_uri', login.origin + '/flows/');
        for (const page of [login, agents, new URL('/dashboard#linnex-resume', login)]) {
            expect(mobileSessionRedirect(page, 'user', 'team')).to.equal(flows);
        }
        expect(mobileSessionRedirect(new URL(flows, login), 'user', 'team')).to.equal(null);
        forgetMobileChat();
        expect(mobileSessionRedirect(agents, 'user', 'team')).to.equal(flows);
    });

    it('сохраняет намерение при смене домена, но не раскрывает диалог другой компании или пользователя', () => {
        rememberMobileChat(chat);
        const dashboard = '/dashboard#linnex-resume';
        for (const [user, company] of [['other', 'team'], ['user', 'other'], ['', 'team'], ['user', '']]) {
            expect(mobileSessionRedirect(login, user, company)).to.equal(dashboard);
            expect(mobileSessionRedirect(new URL(dashboard, login), user, company)).to.equal(null);
        }
        expect(mobileSessionRedirect(new URL('/login', login), 'user', 'team')).to.equal('/dashboard');
        expect(mobileSessionRedirect(new URL('/dashboard', login), 'user', 'team')).to.equal(null);
    });

    it('открывает явную ссылку без подмены сохранённым диалогом', () => {
        rememberMobileChat(chat);
        const explicit = new URL(login);
        const path = '/flows/other/session/id?view=files';
        explicit.searchParams.set('redirect_uri', login.origin + path);
        expect(loginReturnPath(explicit)).to.equal(path);
        expect(mobileSessionRedirect(explicit, 'user', 'team')).to.equal(path);
        expect(mobileSessionRedirect(new URL(path, login), 'user', 'team')).to.equal(null);
    });

    it('отклоняет внешний адрес, переход на тот же вход и неоднозначные пути', () => {
        rememberMobileChat(chat);
        for (const raw of ['invalid', 'https://other.test/', login.href, login.origin + '//other.test',
            'https://name@team.example.test/flows/', 'https://team.example.test:8443/flows/']) {
            const page = new URL(login);
            page.searchParams.set('redirect_uri', raw);
            expect(loginReturnPath(page)).to.equal(null);
            expect(mobileSessionRedirect(page, 'user', 'team')).to.equal('/dashboard');
        }
    });

    it('передаёт оболочке признак замены временного маршрута и сохраняет длину истории', async () => {
        const original = location.href;
        const state = history.state;
        const length = history.length;
        const bus = new EventBus({ ...buildPlatformReducer({}), log: new EventLog({ devMode: false }) });
        const changes: unknown[] = [];
        const stop = bus.subscribeType(CoreEvents.ROUTER_ROUTE_CHANGED, event => changes.push(event.payload));
        const unregister = bus.registerEffect(createRouterEffect({
            baseUrl: '/flows', routes: [{ key: 'session', path: ':flow/session/:id' }],
        }));
        try {
            const params = { flow: 'refund', id: 'ctx-1' };
            bus.dispatch(CoreEvents.ROUTER_NAVIGATE_REQUESTED, { routeKey: 'session', params, replace: true });
            await waitUntil(() => changes.length > 0);
            const pathname = '/flows/refund/session/ctx-1';
            expect(location.pathname).to.equal(pathname);
            expect(history.length).to.equal(length);
            expect(changes).to.deep.equal([{ routeKey: 'session', params, pathname, search: '', replace: true }]);
        } finally {
            stop();
            unregister();
            history.replaceState(state, '', original);
        }
    });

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
