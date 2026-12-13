/**
 * Компонентные контракты companion-shell: состояния окна против границы IPC.
 * Поведение ядра здесь не проверяется — оно покрыто L3/L4; здесь — то, что shell
 * рендерит правильные экраны, передаёт правильные props и отвечает на события окна.
 */

import { installFetchMock } from '../helpers/fake-fetch.js';
import { searchControl } from '../helpers/dom.js';
import { elementUpdated, expect, fixture, html, waitUntil } from '../helpers/render.js';
import '../../../../apps/frontend/ui/companion/companion-shell.js';
import type { CompanionShell } from '../../../../apps/frontend/ui/companion/companion-shell.js';
import { TauriIpcMock, agentFixture, credentialsFixture } from './tauri-ipc-mock.js';

function q(root: ParentNode, selector: string): Element | null {
    return root.querySelector(selector);
}

async function renderShell(): Promise<{ shell: CompanionShell; mock: TauriIpcMock }> {
    const mock = new TauriIpcMock();
    mock.respond('set_tray_labels', null);
    mock.respond('get_device_name', 'test-device');
    mock.respond('get_permission_mode', 'ask');
    mock.install();
    const shell = await fixture<CompanionShell>(html`<companion-shell></companion-shell>`);
    return { shell, mock };
}

function enterChat(mock: TauriIpcMock): void {
    mock.respond('get_session', credentialsFixture());
    mock.respond('get_workspace', null);
    mock.respond('list_agents', [
        agentFixture('lara', 'Lara', 'Ассистент'),
        agentFixture('workspace-agent', 'Workspace'),
    ]);
}

describe('companion-shell', () => {
    let catalog: ReturnType<typeof installFetchMock> | undefined;
    afterEach(() => {
        catalog?.uninstall();
        catalog = undefined;
        delete window.__TAURI__;
        window.localStorage.clear();
        delete document.documentElement.dataset.theme;
    });

    it('показывает экран входа без сессии и не трогает агентов', async () => {
        const { shell, mock } = await renderShell();
        mock.respond('get_session', null);
        await waitUntil(() => q(shell.renderRoot, 'button.cta') !== null, 'login screen did not render');
        expect(q(shell.renderRoot, 'platform-flow-ui')).to.equal(null);
        expect(mock.callsTo('set_tray_labels').length).to.equal(1);
        const tray = mock.callsTo('set_tray_labels')[0]!;
        expect(typeof tray.args.open).to.equal('string');
        expect((tray.args.open as string).length > 0).to.equal(true);
    });

    it('ошибка bootstrap — экран ошибки с повтором', async () => {
        const { shell, mock } = await renderShell();
        mock.respond('get_session', new Error('core unavailable'));
        await waitUntil(() => q(shell.renderRoot, '.error') !== null, 'error screen did not render');
        expect(q(shell.renderRoot, '.error')!.textContent).to.contain('core unavailable');
        mock.respond('get_session', null);
        (q(shell.renderRoot, '.error + .cta') as HTMLElement).click();
        await waitUntil(() => q(shell.renderRoot, 'button.cta') !== null, 'retry did not reach login screen');
    });

    it('сессия есть — чат открывается с Lara по умолчанию и пикером модели', async () => {
        const { shell, mock } = await renderShell();
        enterChat(mock);
        await waitUntil(() => q(shell.renderRoot, 'platform-flow-ui') !== null, 'chat did not open');
        const chat = q(shell.renderRoot, 'platform-flow-ui')!;
        expect(chat.getAttribute('flow-id')).to.equal('lara');
        // Инцидент-регрессия: выбор модели — пикер компонента, атрибут обязателен.
        expect(chat.hasAttribute('model-picker')).to.equal(true);
        expect(chat.getAttribute('platform-ui-origin')).to.equal('http://platform.test');
        expect(chat.getAttribute('base-url')).to.equal('http://platform.test/flows');
    });

    it('последний выбранный агент восстанавливается из storage', async () => {
        window.localStorage.setItem('platform:frontend:companion.agent', 'workspace-agent');
        const { shell, mock } = await renderShell();
        enterChat(mock);
        await waitUntil(() => q(shell.renderRoot, 'platform-flow-ui') !== null, 'chat did not open');
        expect(q(shell.renderRoot, 'platform-flow-ui')!.getAttribute('flow-id')).to.equal('workspace-agent');
    });

    it('пикер фильтрует агентов и открывает выбранного', async () => {
        const { shell, mock } = await renderShell();
        enterChat(mock);
        await waitUntil(() => q(shell.renderRoot, 'platform-flow-ui') !== null, 'chat did not open');
        (q(shell.renderRoot, '.bar .chip') as HTMLElement).click();
        await waitUntil(() => q(shell.renderRoot, '.agent') !== null, 'picker did not open');
        expect(shell.renderRoot.querySelectorAll('.agent').length).to.equal(2);
        const search = searchControl(shell.renderRoot.querySelector('platform-field.search'));
        if (!search) throw new Error('agent filter missing');
        search.value = 'worksp';
        search.dispatchEvent(new InputEvent('input', { bubbles: true, composed: true }));
        await elementUpdated(shell);
        expect(shell.renderRoot.querySelectorAll('.agent').length).to.equal(1);
        (q(shell.renderRoot, '.agent') as HTMLElement).click();
        await waitUntil(() => q(shell.renderRoot, 'platform-flow-ui') !== null, 'chat did not reopen');
        expect(q(shell.renderRoot, 'platform-flow-ui')!.getAttribute('flow-id')).to.equal('workspace-agent');
    });

    it('выбор рабочей папки обновляет подпись и полный путь в общей панели', async () => {
        catalog = installFetchMock();
        catalog.respondJson('GET', (url: string) => url.includes('/interface'), {
            flow_id: 'lara', branch_id: 'default', flow_identity: { title: 'Lara', image_url: null },
            viewer: { can_interact: true, can_share: false, auth_mode: 'platform' },
            capabilities: { cancel: false, voice: false, files: false }, look: null,
            document: { start_page_id: 'chat', pages: [{ page_id: 'chat', title: 'Lara', blocks: [
                { type: 'conversation', block_id: 'conversation', settings: {} },
            ] }] },
        });
        catalog.respondJson('GET', (url: string) => url.includes('/providers/values'), { items: [] });
        catalog.respondJson('POST', (url: string) => url.endsWith('/sessions/workspace'), {
            projects: [{ project_id: 'garden', name: 'Garden' }], active_project_id: 'garden',
            sessions: { items: [], offset: 0, limit: 30, total: 0 },
        });
        const { shell, mock } = await renderShell();
        enterChat(mock);
        const folder = () => shell.renderRoot.querySelector('flow-ui-workspace')?.shadowRoot?.querySelector<HTMLButtonElement>('.folder');
        await waitUntil(() => !!folder(), 'folder control missing');
        await waitUntil(() => mock.callsTo('get_workspace').some(call => call.args.projectId === 'garden') && !folder()?.disabled, 'project not activated');
        expect(folder()?.getAttribute('aria-description')).to.have.length.greaterThan(0);
        mock.respond('pick_workspace_folder', {
            workspace_folder: '/tmp/workspace',
            os_platform: 'macos',
            default_shell: 'zsh',
            git_branch: null,
            workspace_has_agents_md: false,
        });
        folder()?.click();
        await waitUntil(() => folder()?.title.startsWith('/tmp/workspace') === true, 'path did not update');
        expect(folder()?.textContent?.trim()).to.equal('workspace');
        expect(mock.callsTo('get_workspace').map(call => call.args.projectId)).to.deep.equal(['garden']);
        expect(mock.callsTo('pick_workspace_folder')[0]?.args.projectId).to.equal('garden');
        mock.respond('pick_workspace_folder', null);
        folder()?.click();
        await waitUntil(() => mock.callsTo('pick_workspace_folder').length === 2 && !folder()?.disabled, 'cancel');
        expect(folder()?.title).to.contain('/tmp/workspace');
    });

    it('logout очищает состояние и возвращает экран входа', async () => {
        const { shell, mock } = await renderShell();
        enterChat(mock);
        mock.respond('logout', null);
        await waitUntil(() => q(shell.renderRoot, 'platform-flow-ui') !== null, 'chat did not open');
        const logoutButton = [...shell.renderRoot.querySelectorAll('.bar .chip')].at(-1) as HTMLElement;
        logoutButton.click();
        await waitUntil(() => q(shell.renderRoot, 'button.cta') !== null, 'login screen did not return');
        expect(q(shell.renderRoot, 'platform-flow-ui')).to.equal(null);
        expect(mock.callsTo('logout').length).to.equal(1);
    });

    it('клик входа вызывает команду login и ведёт в чат', async () => {
        const { shell, mock } = await renderShell();
        mock.respond('get_session', null);
        await waitUntil(() => q(shell.renderRoot, 'button.cta') !== null, 'login screen did not render');
        mock.respond('login', credentialsFixture());
        mock.respond('get_workspace', null);
        mock.respond('list_agents', [agentFixture('lara', 'Lara')]);
        (q(shell.renderRoot, 'button.cta') as HTMLElement).click();
        await waitUntil(() => q(shell.renderRoot, 'platform-flow-ui') !== null, 'chat did not open after login');
        expect(mock.callsTo('login').length).to.equal(1);
    });

    it('отказ IPC unauthorized при bootstrap — вход с объяснением, не экран ошибки', async () => {
        const { shell, mock } = await renderShell();
        mock.respond('get_session', { kind: 'unauthorized', message: 'HTTP 401' });
        await waitUntil(() => q(shell.renderRoot, '[data-canon="session-expired"]') !== null,
            'session-expired explanation did not render');
        expect(q(shell.renderRoot, '.error')).to.equal(null);
    });

    it('событие session-expired выталкивает из чата во вход с объяснением', async () => {
        const { shell, mock } = await renderShell();
        enterChat(mock);
        await waitUntil(() => q(shell.renderRoot, 'platform-flow-ui') !== null, 'chat did not open');
        mock.emit('desktop://session-expired', null);
        await waitUntil(() => q(shell.renderRoot, '[data-canon="session-expired"]') !== null,
            'session-expired explanation did not render');
        expect(q(shell.renderRoot, 'platform-flow-ui')).to.equal(null);
        // Повторный вход сбрасывает объяснение — чистый экран для следующего протухания.
        mock.respond('login', credentialsFixture());
        (q(shell.renderRoot, 'button.cta') as HTMLElement).click();
        await waitUntil(() => q(shell.renderRoot, '[data-canon="session-expired"]') === null,
            'explanation did not clear after re-login');
    });

    it('несессионный отказ IPC — баннер, а не выталкивание во вход', async () => {
        const { shell, mock } = await renderShell();
        mock.respond('get_session', null);
        await waitUntil(() => q(shell.renderRoot, 'button.cta') !== null, 'login screen did not render');
        mock.respond('login', { kind: 'io', message: 'disk full' });
        (q(shell.renderRoot, 'button.cta') as HTMLElement).click();
        await waitUntil(() => q(shell.renderRoot, '.banner.notice') !== null, 'notice did not render');
        expect(q(shell.renderRoot, '.banner.notice')!.textContent).to.contain('disk full');
        expect(q(shell.renderRoot, '[data-canon="session-expired"]')).to.equal(null);
    });

    it('карточка подтверждения: approve резолвит и убирает карточку', async () => {
        const { shell, mock } = await renderShell();
        enterChat(mock);
        mock.respond('resolve_approval', null);
        await waitUntil(() => q(shell.renderRoot, 'platform-flow-ui') !== null, 'chat did not open');
        mock.emit('desktop://approval-request', {
            tool_call_id: 'call-1',
            name: 'local_shell',
            arguments: { command: 'rm -rf build' },
            preview: null,
        });
        await waitUntil(() => q(shell.renderRoot, '.approval .card') !== null, 'approval card missing');
        expect(q(shell.renderRoot, '.card pre')!.textContent).to.contain('rm -rf build');
        (q(shell.renderRoot, '.card .allow') as HTMLElement).click();
        await waitUntil(() => q(shell.renderRoot, '.approval') === null, 'card did not close');
        const resolves = mock.callsTo('resolve_approval');
        expect(resolves.length).to.equal(1);
        expect(resolves[0]!.args).to.deep.equal({ toolCallId: 'call-1', decision: 'approve' });
    });

    it('событие update-installed — баннер перезапуска с командой restart_app', async () => {
        const { shell, mock } = await renderShell();
        mock.respond('get_session', null);
        mock.respond('restart_app', null);
        await waitUntil(() => q(shell.renderRoot, 'button.cta') !== null, 'login screen did not render');
        mock.emit('desktop://update-installed', '1.2.3');
        await waitUntil(() => q(shell.renderRoot, '.banner.update') !== null, 'update banner missing');
        expect(q(shell.renderRoot, '.banner.update span')!.textContent).to.contain('1.2.3');
        (q(shell.renderRoot, '.banner.update .chip') as HTMLElement).click();
        await waitUntil(() => mock.callsTo('restart_app').length === 1, 'restart_app not invoked');
    });

    it('режим allow_all — баннер, клик возвращает ask', async () => {
        const { shell, mock } = await renderShell();
        mock.respond('get_session', null);
        mock.respond('set_permission_mode', null);
        await waitUntil(() => q(shell.renderRoot, 'button.cta') !== null, 'login screen did not render');
        mock.emit('desktop://permission-mode', 'allow_all');
        await waitUntil(() => q(shell.renderRoot, '.banner.mode') !== null, 'mode banner missing');
        (q(shell.renderRoot, '.banner.mode') as HTMLElement).click();
        await waitUntil(() => mock.callsTo('set_permission_mode').length === 1, 'mode reset not invoked');
        expect(mock.callsTo('set_permission_mode')[0]!.args).to.deep.equal({ mode: 'ask' });
    });

    it('тема по умолчанию системная и следует prefers-color-scheme', async () => {
        const { shell, mock } = await renderShell();
        mock.respond('get_session', null);
        await waitUntil(() => q(shell.renderRoot, 'button.cta') !== null, 'login screen did not render');
        const systemLight = window.matchMedia('(prefers-color-scheme: light)').matches;
        expect(document.documentElement.dataset.theme).to.equal(systemLight ? 'light' : 'dark');
        expect(window.localStorage.getItem('platform:frontend:companion.theme')).to.equal(null);
        expect(q(shell.renderRoot, '.chip.theme')!.textContent!.trim().length > 0).to.equal(true);
        expect(q(shell.renderRoot, '.chip.theme')!.getAttribute('aria-label')!.length > 0).to.equal(true);
        expect(q(shell.renderRoot, '.chip.theme svg svg')).to.not.equal(null);
    });

    it('цикл переключателя: системная → светлая → тёмная → системная, выбор персистентен', async () => {
        const { shell, mock } = await renderShell();
        mock.respond('get_session', null);
        await waitUntil(() => q(shell.renderRoot, '.chip.theme') !== null, 'theme toggle missing');
        const toggle = () => (q(shell.renderRoot, '.chip.theme') as HTMLElement).click();
        toggle();
        await waitUntil(() => document.documentElement.dataset.theme === 'light', 'light override did not apply');
        expect(window.localStorage.getItem('platform:frontend:companion.theme')).to.equal('light');
        // Иконка-режим: солнце в amber-заливке, без композита
        const lightIcon = q(shell.renderRoot, '.chip.theme > svg > path');
        expect(lightIcon?.getAttribute('fill')).to.equal('var(--warning)');
        expect(q(shell.renderRoot, '.chip.theme svg svg')).to.equal(null);
        toggle();
        await waitUntil(() => document.documentElement.dataset.theme === 'dark', 'dark override did not apply');
        expect(window.localStorage.getItem('platform:frontend:companion.theme')).to.equal('dark');
        const darkIcon = q(shell.renderRoot, '.chip.theme > svg > path');
        expect(darkIcon?.getAttribute('fill')).to.equal('var(--accent)');
        toggle();
        const systemLight = window.matchMedia('(prefers-color-scheme: light)').matches;
        await waitUntil(
            () => document.documentElement.dataset.theme === (systemLight ? 'light' : 'dark'),
            'system mode did not resume',
        );
        expect(window.localStorage.getItem('platform:frontend:companion.theme')).to.equal(null);
        // Системный режим — композит из двух nested svg: солнце за полумесяцем
        expect(q(shell.renderRoot, '.chip.theme svg svg')).to.not.equal(null);
    });

    it('сохранённая тёмная тема применяется при старте и доступна в чате', async () => {
        window.localStorage.setItem('platform:frontend:companion.theme', 'dark');
        const { shell, mock } = await renderShell();
        enterChat(mock);
        await waitUntil(() => q(shell.renderRoot, 'platform-flow-ui') !== null, 'chat did not open');
        expect(document.documentElement.dataset.theme).to.equal('dark');
        expect(q(shell.renderRoot, '.bar .chip.theme') !== null).to.equal(true);
    });
});
