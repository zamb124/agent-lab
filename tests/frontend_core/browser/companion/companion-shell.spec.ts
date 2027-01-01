/**
 * Компонентные контракты companion-shell: состояния окна против границы IPC.
 * Поведение ядра здесь не проверяется — оно покрыто L3/L4; здесь — то, что shell
 * рендерит правильные экраны, передаёт правильные props и отвечает на события окна.
 */

import { blockElement } from '@platform/lib/flow-ui/editor/selection.js';
import type { Credentials } from '@platform/lib/utils/tauri-desktop-bridge.js';
import type { PlatformFlowUI } from '@platform/lib/flow-ui/components/platform-flow-ui.js';
import { installFetchMock } from '../helpers/fake-fetch.js';
import { qs, searchControl, shadow } from '../helpers/dom.js';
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
    mock.respond('mcp_clients', []);
    mock.respond('get_permission_mode', 'ask');
    mock.install();
    const shell = await fixture<CompanionShell>(html`<companion-shell></companion-shell>`);
    return { shell, mock };
}

const folderInfo = {
    git_branch: 'main', workspace_folder: '/tmp/workspace', has_git: true,
    revision: '6f7cd927-f23e-4b3d-b180-a743fde06d48', os_platform: 'macos',
    default_shell: 'zsh', workspace_has_agents_md: false,
};

function enterChat(mock: TauriIpcMock, credentials: Credentials = credentialsFixture()): void {
    mock.respond('get_session', credentials);
    mock.respond('get_workspace', null);
    mock.respond('list_agents', [
        agentFixture('lara', 'Lara', 'Ассистент'),
        agentFixture('workspace-agent', 'Workspace'),
    ]);
}

async function openAccount(shell: CompanionShell) {
    await waitUntil(() => q(shell.renderRoot, 'platform-flow-ui') !== null, 'chat did not open');
    const workspace = qs(shell.renderRoot, 'flow-ui-workspace');
    await elementUpdated(workspace);
    const toggle = qs(shadow(workspace), '.toggle');
    if (toggle.getAttribute('aria-expanded') === 'false') {
        toggle.click();
        await elementUpdated(workspace);
    }
    const account = qs(shell.renderRoot, '.account[slot="account"]');
    expect(account.assignedSlot).to.equal(qs(shadow(workspace), 'aside slot[name="account"]'));
    return account;
}

describe('companion-shell', () => {
    let catalog: ReturnType<typeof installFetchMock> | undefined;
    afterEach(() => {
        catalog?.uninstall();
        catalog = undefined;
        delete window.__TAURI__;
        window.localStorage.clear();
        delete document.documentElement.dataset.theme;
        document.documentElement.style.removeProperty('color-scheme');
        document.documentElement.style.removeProperty('background-color');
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

    it('показывает обложки из FLOWS на сервере текущей сессии и сохраняет абсолютный адрес', async () => {
        const { shell, mock } = await renderShell();
        mock.respond('get_session', credentialsFixture());
        mock.respond('list_agents', [
            { ...agentFixture('a', 'A'), store_card_image_url: '/flows/api/v1/files/download/card' },
            { ...agentFixture('b', 'B'), store_card_image_url: 'https://cdn.test/card.png' },
        ]);
        await waitUntil(() => !!q(shell.renderRoot, '.agent .avatar img'), 'picker');
        const cards = Array.from(shell.renderRoot.querySelectorAll<HTMLImageElement>('.agent .avatar img'));
        expect(cards.map(card => card.src)).to.deep.equal([
            'http://platform.test/flows/api/v1/files/download/card', 'https://cdn.test/card.png',
        ]);
    });

    it('последний выбранный агент восстанавливается из storage', async () => {
        window.localStorage.setItem('platform:frontend:companion.contexts', JSON.stringify({
            [JSON.stringify(['http://platform.test', 'company-test', 'user-test'])]: 'workspace-agent',
        }));
        const { shell, mock } = await renderShell();
        enterChat(mock);
        await waitUntil(() => q(shell.renderRoot, 'platform-flow-ui') !== null, 'chat did not open');
        expect(q(shell.renderRoot, 'platform-flow-ui')!.getAttribute('flow-id')).to.equal('workspace-agent');
    });

    it('не подставляет контекст соседнего сервера, компании и ветки', async () => {
        const scope = ['http://platform.test', 'company-test', 'user-test', 'lara'];
        window.localStorage.setItem('platform:frontend:companion.contexts', JSON.stringify({
            [JSON.stringify(scope)]: 'dev',
            [JSON.stringify([...scope, 'default'])]: 'other-branch',
            [JSON.stringify(['https://other.test', ...scope.slice(1), 'dev'])]: 'other-host',
            [JSON.stringify([scope[0], 'other', ...scope.slice(2), 'dev'])]: 'other-company',
            'user-test/lara': 'no-owner',
        }));
        const { shell, mock } = await renderShell();
        enterChat(mock);
        await waitUntil(() => !!q(shell.renderRoot, 'platform-flow-ui'), 'chat');
        const chat = q(shell.renderRoot, 'platform-flow-ui')!;
        expect(chat.getAttribute('branch-id')).to.equal('dev');
        expect(chat.getAttribute('context-id')).to.equal('');
    });

    it('создаёт агента через общую форму и открывает его в текущей компании', async () => {
        const { shell, mock } = await renderShell();
        enterChat(mock);
        await waitUntil(() => !!q(shell.renderRoot, '.agent-switch'), 'no agent');
        shell.renderRoot.querySelector<HTMLElement>('.agent-switch')!.click();
        await elementUpdated(shell);
        shell.renderRoot.querySelector<HTMLElement>('[data-action=new-assistant]')!.click();
        await elementUpdated(shell);
        const form = q(shell.renderRoot, 'flow-ui-assistant-create')!;
        const root = form.shadowRoot!;
        const submit = root.querySelector<HTMLElement>('[data-action=create]')!;
        expect(submit.hasAttribute('disabled')).to.equal(true);
        for (const [key, value] of [['name', '  Forecast '], ['instructions', ' Compare sales ']]) {
            q(root, '[data-field=' + key + ']')!.dispatchEvent(new CustomEvent('change', { detail: { value } }));
        }
        await elementUpdated(form);
        catalog = installFetchMock();
        const url = new URL('/flows/api/v1/flows/assistants', credentialsFixture().host).href;
        catalog.respondJson('POST', url, { flow_id: 'agent_forecast', name: 'Forecast', description: 'Compare sales' });
        submit.click();
        submit.click();
        await waitUntil(() => !!q(shell.renderRoot, 'platform-flow-ui[flow-id="agent_forecast"]'), 'created chat');
        const calls = catalog.calls.filter(call => call.url === url);
        expect(calls).to.have.length(1);
        expect(JSON.parse(String(calls[0]!.init.body))).to.deep.equal({name: 'Forecast', instructions: 'Compare sales'});
        expect(calls[0]!.init.credentials).to.equal('omit');
        expect(calls[0]!.init.redirect).to.equal('error');
    });

    it('возвращает в тот же диалог через Escape, кнопку и активного агента без повторного открытия папки', async () => {
        serveProjectCatalog();
        const { shell, mock } = await renderShell();
        enterChat(mock);
        const root = shell.renderRoot;
        await waitUntil(() => !!q(root, '.agent-switch'), 'no agent');
        const workspace = qs(root, 'flow-ui-workspace');
        const chat = qs<PlatformFlowUI>(workspace, 'platform-flow-ui');
        const composer = () => blockElement(chat, 'conversation')?.querySelector('flow-ui-conversation')
            ?.shadowRoot?.querySelector<HTMLTextAreaElement>('.composer textarea');
        await waitUntil(() => !!composer() && !!q(shadow(workspace), '.folder'), 'chat ready');
        const input = composer();
        if (!input) throw new Error('no composer');
        input.value = 'Запрос с черновиком';
        input.dispatchEvent(new InputEvent('input', { bubbles: true, composed: true }));
        const requests = mock.callsTo('get_workspace').length;
        for (const action of ['Escape', '.back', '.agent[aria-current]']) {
            qs(root, '.agent-switch').click();
            await waitUntil(() => !!q(root, '.picker'), 'picker');
            expect(workspace.inert).to.equal(true);
            expect(root.querySelectorAll('.agent[aria-current]')).to.have.length(1);
            const search = searchControl(q(root, 'platform-field.search'));
            if (!search) throw new Error('agent filter missing');
            expect(search.value).to.equal('');
            if (action === 'Escape') {
                const escape = () => search.dispatchEvent(new KeyboardEvent('keydown', {
                    key: 'Escape', bubbles: true, composed: true, cancelable: true,
                }));
                search.value = 'unlisted';
                search.dispatchEvent(new InputEvent('input', { bubbles: true, composed: true }));
                await waitUntil(() => !!q(root, '.empty'), 'no results');
                escape();
                await waitUntil(() => !!q(root, '.agent'), 'clear search before closing');
                escape();
            } else qs(root, action).click();
            await waitUntil(() => !workspace.inert, 'back');
            expect(q(root, 'platform-flow-ui')).to.equal(chat);
            expect(composer()).to.equal(input);
            expect(input.value).to.equal('Запрос с черновиком');
            expect(q(root, '.picker')).to.equal(null);
            expect(mock.callsTo('get_workspace')).to.have.length(requests);
        }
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
        await waitUntil(() => !q(shell.renderRoot, '.picker'), 'chat did not reopen');
        expect(q(shell.renderRoot, 'platform-flow-ui')!.getAttribute('flow-id')).to.equal('workspace-agent');
    });

    function serveProjectCatalog(canEditFlow = false): void {
        catalog = installFetchMock();
        catalog.respondJson('GET', (url: string) => url.includes('/interface'), {
            flow_id: 'lara', branch_id: 'default', flow_identity: { title: 'Lara', image_url: null },
            viewer: { can_interact: true, can_edit_flow: canEditFlow, can_share: false, auth_mode: 'platform' },
            capabilities: { cancel: false, voice: false, files: false, model_selection: true }, look: null,
            document: { start_page_id: 'chat', pages: [{ page_id: 'chat', title: 'Lara', blocks: [
                { type: 'conversation', block_id: 'conversation', settings: {} },
            ] }] },
        });
        catalog.respondJson('GET', (url: string) => url.includes('/providers/values'), { items: [] });
        catalog.respondJson('POST', (url: string) => url.endsWith('/sessions/workspace'), {
            projects: [{ project_id: 'garden', name: 'Garden' }], active_project_id: 'garden',
            sessions: { items: [], offset: 0, limit: 30, total: 0 },
        });
    }

    it('Настроить провайдеров ведёт прямо в компанию Desktop, API остаётся на сервере профиля', async () => {
        serveProjectCatalog();
        const { shell, mock } = await renderShell();
        const profile = credentialsFixture('https://example.test:9443');
        enterChat(mock, { ...profile, account: { ...profile.account, company_subdomain: 'team' } });
        await openAccount(shell);
        const chat = qs<PlatformFlowUI>(shell.renderRoot, 'platform-flow-ui');
        const picker = () => blockElement(chat, 'conversation')?.querySelector('flow-ui-conversation')
            ?.shadowRoot?.querySelector('flow-ui-model-picker');
        await waitUntil(() => !!picker(), 'model picker');
        const menu = picker();
        if (!menu) throw new Error('model picker missing');
        const root = shadow(menu);
        qs(root, '.trigger').click();
        await waitUntil(() => !!root.querySelector('provider-settings-link'), 'provider settings');
        const link = qs<HTMLAnchorElement>(shadow(qs(root, 'provider-settings-link')), 'a');
        expect(link.href).to.equal('https://team.example.test:9443/ai-router/providers?capability=llm_chat');
        expect(link.target).to.equal('_blank');
        expect(chat.getAttribute('base-url')).to.equal(profile.host + '/flows');
    });

    it('открывает трассировку и логи выбранного ответа на сервере текущего профиля', async () => {
        serveProjectCatalog(true);
        const { shell, mock } = await renderShell();
        const profile = credentialsFixture('https://example.test');
        const credentials = { ...profile, account: { ...profile.account, company_subdomain: 'team' } };
        enterChat(mock, credentials);
        await openAccount(shell);
        const chat = qs<PlatformFlowUI>(shell.renderRoot, 'platform-flow-ui');
        const conversation = () => blockElement(chat, 'conversation')?.querySelector('flow-ui-conversation')?.shadowRoot;
        await waitUntil(() => !!conversation() && !!chat.contextId, 'chat ready');
        for (const id of ['first+1&2', 'latest']) {
            chat.store.applyFrame({ result: { task: {
                id, contextId: chat.contextId, status: { state: 'TASK_STATE_COMPLETED' },
                history: [{ role: 'ROLE_USER', taskId: id, parts: [{ text: 'Question' }] }],
                artifacts: [{ artifactId: 'response', name: 'response', parts: [{ text: 'Answer' }] }],
            } } });
        }
        await waitUntil(() => conversation()?.querySelectorAll('.tracing-btn').length === 4, 'two actions per reply');
        const root = conversation();
        if (!root) throw new Error('conversation missing');
        const urls: URL[] = [];
        const open = window.open;
        try {
            window.open = (url, target, features) => {
                expect(target).to.equal('_blank');
                expect(features).to.equal('noopener,noreferrer');
                urls.push(new URL(String(url)));
                return null;
            };
            for (const kind of ['tracing', 'logs']) {
                const button = qs<HTMLButtonElement>(root, `.tracing-btn[data-kind="${kind}"]`);
                expect(button.title).to.match(/браузере|browser/);
                button.click();
            }
        } finally {
            window.open = open;
        }
        expect(urls.map(url => url.searchParams.get('inspect'))).to.deep.equal(['tracing', 'logs']);
        for (const url of urls) {
            expect(url.origin).to.equal('https://team.example.test');
            expect(decodeURIComponent(url.pathname)).to.equal('/flows/lara/session/lara:' + chat.contextId);
            expect(url.searchParams.get('task_id')).to.equal('first+1&2');
            expect(url.href).not.to.contain(credentials.account.api_key);
        }
        expect(chat.isConnected).to.equal(true);
    });

    it('выбор рабочей папки обновляет подпись и полный путь в общей панели', async () => {
        serveProjectCatalog();
        const { shell, mock } = await renderShell();
        enterChat(mock);
        // An incomplete binding after reload must not break chat or grant local access.
        mock.respond('get_workspace', { revision: 'missing-path' });
        const folder = () => shell.renderRoot.querySelector('flow-ui-workspace')?.shadowRoot?.querySelector<HTMLButtonElement>('.folder');
        await waitUntil(() => !!folder(), 'folder control missing');
        await waitUntil(() => mock.callsTo('get_workspace').some(call => call.args.projectId === 'garden') && !folder()?.disabled, 'project not activated');
        await waitUntil(() => !!q(shell.renderRoot, '.notice[role=alert]'), 'invalid folder notice');
        const currentChat = q(shell.renderRoot, 'platform-flow-ui') as PlatformFlowUI;
        expect(currentChat.clientToolsHandler?.workspaceRevision?.()).to.equal('unbound');
        expect(folder()?.getAttribute('aria-description')).to.have.length.greaterThan(0);
        mock.respond('pick_workspace_folder', { ...folderInfo, git_branch: null });
        folder()?.click();
        await waitUntil(() => folder()?.title.startsWith('/tmp/workspace') === true, 'path did not update');
        expect(folder()?.textContent?.trim()).to.equal('workspace');
        const chat = shell.renderRoot.querySelector<PlatformFlowUI>('platform-flow-ui')!;
        const variables = chat.getExtraMetadataVariables?.();
        expect(variables).to.include({ workspace_folder: '.' });
        expect(chat.clientToolsHandler?.workspaceRevision?.()).to.equal('6f7cd927-f23e-4b3d-b180-a743fde06d48');
        expect(JSON.stringify(variables)).not.to.contain('/tmp/workspace');
        expect(mock.callsTo('get_workspace').map(call => call.args.projectId)).to.deep.equal(['garden']);
        expect(mock.callsTo('pick_workspace_folder')[0]?.args.projectId).to.equal('garden');
        mock.respond('pick_workspace_folder', null);
        folder()?.click();
        await waitUntil(() => mock.callsTo('pick_workspace_folder').length === 2 && !folder()?.disabled, 'cancel');
        expect(folder()?.title).to.contain('/tmp/workspace');
        const root = shell.renderRoot.querySelector('flow-ui-workspace')!.shadowRoot!;
        mock.respond('set_permission_mode', null);
        await waitUntil(() => !!root.querySelector('.access:enabled'), 'access disabled');
        root.querySelector<HTMLButtonElement>('.access')!.click();
        const dialog = root.querySelector<HTMLDialogElement>('.access-panel')!;
        expect(dialog.open).to.equal(true);
        expect(dialog.textContent).to.contain('Garden · /tmp/workspace');
        dialog.querySelectorAll<HTMLButtonElement>('button[aria-pressed]')[1]!.click();
        await waitUntil(() => mock.callsTo('set_permission_mode').length === 1, 'mode not selected');
        expect(mock.callsTo('set_permission_mode')[0]!.args).to.deep.equal({ mode: 'auto_edit', projectId: 'garden' });
        expect(dialog.open).to.equal(false);
        const git = root.querySelector<HTMLButtonElement>('button.branch')!;
        expect(root.querySelector('.repository')).to.equal(null);
        expect(mock.callsTo('workspace_repository')).to.have.length(0);
        mock.respond('workspace_repository', new Error('git unavailable'));
        git.click();
        await waitUntil(() => !!root.querySelector('.repository[open] [role=alert]'), 'Git error');
        const review = root.querySelector<HTMLDialogElement>('.repository')!;
        const head = 'a'.repeat(40);
        const source = { workspace: folderInfo, status: ' M file.txt', head, alternate: null,
            truncated: false, base: head, checkpoint: null, published: null,
            branches: { targets: {}, destinations: [], subject: '', digest: null },
            changes: [{ label: 'file.txt', id: 'diff-id', editable: true, header: '', hunks: ['+<b>Local only</b>'] }] };
        mock.respond('workspace_repository', source);
        review.querySelector<HTMLButtonElement>('button')!.click();
        const change = () => review.querySelector<HTMLElement>('[data-action=repo-change]');
        await waitUntil(() => !!change(), 'inspection');
        expect(review.textContent).to.include('+<b>Local only</b>');
        expect(review.querySelector('b')).to.equal(null);
        expect(JSON.stringify(chat.getExtraMetadataVariables?.())).not.to.include('Local only');
        const action = (kind: string) => review.querySelector<HTMLButtonElement>(`[data-action=repo-${kind}]`);
        review.querySelector<HTMLElement>('.repo-file summary')!.click();
        expect(review.querySelector('.added')?.textContent).to.equal('+1');
        action('restore')?.click();
        await waitUntil(() => !!action('confirm'), 'review restoration');
        expect(mock.callsTo('workspace_repository').at(-1)?.args.action).to.deep.equal({ kind: 'inspect' });
        mock.respond('workspace_repository', { ...source, changes: [], status: '' });
        action('confirm')?.click();
        await waitUntil(() => !!review.querySelector('.repo-done'), 'restored');
        expect(mock.callsTo('workspace_repository').at(-1)?.args.action).to.deep.equal({ kind: 'restore', base: head, id: 'diff-id', hunk: null });
        const copy = { ...folderInfo, git_branch: 'linnex/copy', workspace_folder: '/tmp/copy',
            revision: '9284972d-b892-43d0-8037-12aeb4339d66' };
        mock.respond('workspace_repository', { ...source, workspace: copy, alternate: folderInfo.workspace_folder, changes: [], status: '' });
        change()?.click();
        await waitUntil(() => folder()?.title.startsWith('/tmp/copy') === true && !review.querySelector('pre'), 'isolation');
        expect(mock.callsTo('workspace_repository').at(-1)?.args).to.deep.equal({
            action: { kind: 'isolate', base: head }, projectId: 'garden', revision: folderInfo.revision,
        });
        expect(chat.clientToolsHandler?.workspaceRevision?.()).to.equal(copy.revision);
        mock.respond('workspace_repository', { ...source, alternate: copy.workspace_folder });
        change()?.click();
        await waitUntil(() => folder()?.title.startsWith('/tmp/workspace') === true, 'switch');
        expect(mock.callsTo('workspace_repository').at(-1)?.args).to.deep.equal({
            action: { kind: 'switch' }, projectId: 'garden', revision: copy.revision,
        });
        review.close();
        await waitUntil(() => !review.querySelector('pre'), 'patch discarded');
    });

    it('отзыв сохраняет доступ при ошибке, очищает контекст после успеха и учитывает смену проекта', async () => {
        serveProjectCatalog();
        const { shell, mock } = await renderShell();
        enterChat(mock);
        mock.respond('get_workspace', folderInfo);
        await waitUntil(() => !!q(shell.renderRoot, 'flow-ui-workspace'), 'workspace');
        const panel = q(shell.renderRoot, 'flow-ui-workspace')!;
        const chat = q(shell.renderRoot, 'platform-flow-ui') as PlatformFlowUI;
        const select = (projectId: string) => panel.dispatchEvent(new CustomEvent('flow-ui-project-change', {
            detail: { projectId },
        }));
        const root = panel.shadowRoot!;
        const folder = () => root.querySelector<HTMLButtonElement>('.folder');
        await waitUntil(() => !!root.querySelector('.access:enabled'), 'missing access');
        mock.respond('revoke_workspace', new Error('failed'));
        const revoke = () => {
            root.querySelector<HTMLButtonElement>('.access')!.click();
            root.querySelector<HTMLButtonElement>('.access-panel[open] .revoke')!.click();
        };
        revoke();
        await waitUntil(() => shell.renderRoot.querySelector('.notice')?.textContent?.includes('failed') && !folder()?.disabled, 'failed revoke');
        expect(chat.clientToolsHandler?.workspaceRevision?.()).to.equal(folderInfo.revision);
        mock.respond('revoke_workspace', null);
        revoke();
        await waitUntil(() => !root.querySelector('.access') && !folder()?.disabled, 'access remained');
        expect(mock.callsTo('revoke_workspace').at(-1)?.args).to.deep.equal({ projectId: 'garden', revision: folderInfo.revision });
        expect(chat.clientToolsHandler?.workspaceRevision?.()).to.equal('unbound');
        expect(chat.getExtraMetadataVariables?.()).to.equal(null);
        expect(root.activeElement).to.equal(folder());
        expect(root.querySelector('.repository')).to.equal(null);

        select('first');
        await waitUntil(() => !!root.querySelector('.access:enabled'), 'first project');
        let complete!: () => void;
        const pending = new Promise<void>(resolve => { complete = resolve; });
        mock.respond('revoke_workspace', pending);
        revoke();
        await waitUntil(() => folder()?.disabled === true, 'revoke pending');
        mock.respond('get_workspace', { ...folderInfo, revision: 'second', workspace_folder: '/tmp/second' });
        select('second');
        await waitUntil(() => chat.clientToolsHandler?.workspaceRevision?.() === 'second', 'second project');
        complete();
        await waitUntil(() => !folder()?.disabled, 'stale response pending');
        expect(folder()?.title).to.contain('/tmp/second');
        expect(mock.callsTo('revoke_workspace').at(-1)?.args.projectId).to.equal('first');
    });

    it('logout очищает состояние и возвращает экран входа', async () => {
        const { shell, mock } = await renderShell();
        enterChat(mock);
        mock.respond('logout', null);
        const account = await openAccount(shell);
        qs(account, 'button.logout').click();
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

    it('ошибка входа подсказывает следующий шаг и исчезает после повтора', async () => {
        const { shell, mock } = await renderShell();
        mock.respond('get_session', null);
        await waitUntil(() => q(shell.renderRoot, 'button.cta') !== null, 'login');
        mock.respond('login', { kind: 'login', message: 'platform host unreachable: http://internal' });
        const login = q(shell.renderRoot, 'button.cta') as HTMLButtonElement;
        login.click();
        await waitUntil(() => q(shell.renderRoot, '[role="alert"]') !== null, 'notice');
        const notice = q(shell.renderRoot, '[role="alert"]')!;
        expect(notice.textContent).to.match(/Check your connection|Проверьте подключение/);
        expect(notice.textContent).not.to.contain('internal');
        expect(login.disabled).to.equal(false);
        mock.respond('login', credentialsFixture());
        mock.respond('list_agents', []);
        login.click();
        await waitUntil(() => q(shell.renderRoot, '.banner.notice') === null, 'notice cleared');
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
            approval_id: 'decision-1', one_time: true,
            origin: { project_id: 'project-a', folder: '/work/a', session_id: 'session-a', task_id: 'task-a' },
            tool_call_id: 'call-1',
            name: 'local_shell',
            arguments: { command: 'rm -rf build' },
            preview: null,
        });
        await waitUntil(() => q(shell.renderRoot, '.approval .card') !== null, 'approval card missing');
        expect(q(shell.renderRoot, '.card .always')).to.equal(null);
        expect(q(shell.renderRoot, '.card .allow')!.textContent).to.match(/один раз|once/i);
        expect(q(shell.renderRoot, '.card .stop-task')).to.equal(null);
        const origin = q(shell.renderRoot, '.card .origin')!.textContent;
        for (const part of ['project-a', '/work/a', 'session-a', 'task-a']) expect(origin).to.contain(part);
        mock.emit('desktop://approval-request', {
            approval_id: 'decision-2', one_time: false, tool_call_id: 'call-1', name: 'local_shell',
            arguments: { command: 'pwd' }, preview: null,
            origin: { project_id: 'project-b', folder: '/work/b', session_id: 'session-b', task_id: 'task-b' },
        });
        expect(q(shell.renderRoot, '.card pre')!.textContent).to.contain('rm -rf build');
        const details = q(shell.renderRoot, '.origin details') as HTMLDetailsElement;
        expect(details.open).to.equal(false);
        expect(q(shell.renderRoot, '.card h3')!.textContent).to.match(/команду|command/i);
        details.open = true;
        (q(shell.renderRoot, '.card .allow') as HTMLElement).click();
        await waitUntil(() => !!q(shell.renderRoot, '.card .origin')?.textContent?.includes('project-b'), 'next card');
        expect((q(shell.renderRoot, '.origin details') as HTMLDetailsElement).open).to.equal(false);
        expect(q(shell.renderRoot, '.card .deny:focus')).to.exist;
        expect(q(shell.renderRoot, '.card .always')).to.exist;
        mock.emit('desktop://approval-expired', 'decision-2');
        await waitUntil(() => q(shell.renderRoot, '.approval') === null, 'card did not close');
        const resolves = mock.callsTo('resolve_approval');
        expect(resolves.length).to.equal(1);
        expect(resolves[0]!.args).to.deep.equal({ approvalId: 'decision-1', decision: 'approve' });
    });

    it('отделяет заголовки сравнения от содержимого и сохраняет полный текст в подробностях', async () => {
        const { shell, mock } = await renderShell();
        enterChat(mock);
        await waitUntil(() => !!q(shell.renderRoot, 'platform-flow-ui'), 'chat did not open');
        const diff = '--- a/file\n+++ b/file\n@@ -1 +1 @@\n--- a/test\n+++ b/test\n\\ No newline at end of file\n';
        mock.emit('desktop://approval-request', {
            approval_id: 'edit', one_time: true, tool_call_id: 'call', name: 'local_edit',
            arguments: { path: 'file' }, origin: null,
            preview: { path: 'file', 'old_text': '-- a/test\n', 'new_text': '++ b/test', unified_diff: diff },
        });
        await waitUntil(() => !!q(shell.renderRoot, '.card .diff'), 'missing diff');
        const preview = q(shell.renderRoot, '.card .diff')!;
        expect(preview.textContent).not.to.contain('@@');
        expect(preview.textContent).not.to.contain('a/file');
        expect(preview.textContent).to.match(/переноса|line break/i);
        expect(preview.querySelector('[data-kind=added]')?.textContent).to.equal('+++ b/test\n');
        expect(preview.querySelector('[data-kind=removed]')?.textContent).to.equal('--- a/test\n');
        expect(q(shell.renderRoot, '.origin details code')?.textContent).to.equal(diff);
    });

    it('перенос папки в корзину всегда требует отдельного решения', async () => {
        const { shell, mock } = await renderShell();
        enterChat(mock);
        mock.respond('resolve_approval', null);
        await waitUntil(() => !!q(shell.renderRoot, 'platform-flow-ui'), 'chat did not open');
        mock.emit('desktop://approval-request', {
            approval_id: 'recycle', one_time: true, tool_call_id: 'file', name: 'local_delete',
            arguments: { path: 'reports', recursive: true }, preview: null,
        });
        await waitUntil(() => !!q(shell.renderRoot, 'dialog[open]'), 'dialog did not open');
        const dialog = q(shell.renderRoot, 'dialog')!;
        expect(dialog.textContent).to.match(/содержимым|contents/i);
        expect(dialog.querySelector('.target')?.textContent).to.equal('reports');
        expect(dialog.querySelector('pre')).to.equal(null);
        expect(dialog.querySelector('.always')).to.equal(null);
        (dialog.querySelector('.deny') as HTMLButtonElement).click();
        await waitUntil(() => mock.callsTo('resolve_approval').length === 1, 'missing decision');
        expect(mock.callsTo('resolve_approval')[0]!.args.decision).to.equal('reject');
    });

    it('загрузка в Files показывает получателя и требует отдельного решения', async () => {
        const { shell, mock } = await renderShell();
        enterChat(mock);
        mock.respond('resolve_approval', null);
        await waitUntil(() => !!q(shell.renderRoot, 'platform-flow-ui'), 'chat did not open');
        mock.emit('desktop://approval-request', {
            approval_id: 'upload-1', one_time: true, tool_call_id: 'file-1', name: 'local_upload_file',
            arguments: { path: 'docs/report.pdf' }, preview: null,
            origin: { server: 'https://example.org', flow_id: 'lara', project_id: 'a',
                folder: '/work/a', session_id: 'session-a', task_id: 't' },
        });
        await waitUntil(() => !!q(shell.renderRoot, 'dialog[open]'), 'dialog did not open');
        const dialog = q(shell.renderRoot, 'dialog')!;
        for (const part of ['Files', 'docs/report.pdf', 'session-a', 'lara', 'https://example.org']) {
            expect(dialog.textContent).to.contain(part);
        }
        expect(dialog.querySelector('.always')).to.equal(null);
        expect(dialog.querySelector('.deny:focus')).to.exist;
        dialog.dispatchEvent(new Event('cancel', { cancelable: true }));
        await waitUntil(() => mock.callsTo('resolve_approval').length === 1, 'missing decision');
        expect(mock.callsTo('resolve_approval')[0]!.args).to.deep.equal({ approvalId: 'upload-1', decision: 'reject' });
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
        enterChat(mock);
        mock.respond('set_permission_mode', null);
        mock.respond('get_permission_mode', 'allow_all');
        await waitUntil(() => !!q(shell.renderRoot, 'flow-ui-workspace'), 'workspace');
        q(shell.renderRoot, 'flow-ui-workspace')!.dispatchEvent(new CustomEvent('flow-ui-project-change', {
            detail: { projectId: 'a' },
        }));
        await waitUntil(() => q(shell.renderRoot, '.banner.mode') !== null, 'mode banner missing');
        (q(shell.renderRoot, '.banner.mode') as HTMLElement).click();
        await waitUntil(() => mock.callsTo('set_permission_mode').length === 1, 'mode reset not invoked');
        expect(mock.callsTo('set_permission_mode')[0]!.args).to.deep.equal({ mode: 'ask', projectId: 'a' });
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

    it('прокрутка истории и подключений следует сохранённой, системной и выбранной теме', async () => {
        window.localStorage.setItem('platform:frontend:companion.theme', 'dark');
        const { shell, mock } = await renderShell();
        enterChat(mock);
        const account = await openAccount(shell);
        const workspace = qs(shell.renderRoot, 'flow-ui-workspace');
        const history = qs(shadow(workspace), 'aside .list');
        const integrations = qs(shell.renderRoot, '.integrations');
        function checkScheme(theme: string) {
            expect(document.documentElement.dataset.theme).to.equal(theme);
            for (const region of [history, integrations]) {
                const style = getComputedStyle(region);
                expect(style.colorScheme).to.equal(theme);
                expect(style.getPropertyValue('scrollbar-width')).to.equal('thin');
            }
        }
        checkScheme('dark');
        qs(account, 'button.theme').click();
        await elementUpdated(shell);
        expect(window.localStorage.getItem('platform:frontend:companion.theme')).to.equal(null);
        checkScheme(window.matchMedia('(prefers-color-scheme: light)').matches ? 'light' : 'dark');
        qs(account, 'button.theme').click();
        await elementUpdated(shell);
        checkScheme('light');
    });

    for (const width of [420, 960]) {
        it(`тема и выход помещаются рядом с длинным именем в панели профиля (${width}px)`, async () => {
            const { shell, mock } = await renderShell();
            shell.style.width = `${width}px`;
            const credentials = credentialsFixture();
            credentials.account.user_name = 'Пользователь'.repeat(12);
            credentials.account.company_name = 'Компания'.repeat(12);
            enterChat(mock, credentials);
            const account = await openAccount(shell);
            const { left, right } = account.getBoundingClientRect();
            let edge = left;
            for (const selector of [':scope > img', 'div', 'button.theme', 'button.logout']) {
                const box = qs(account, selector).getBoundingClientRect();
                expect(box.width).to.be.greaterThan(0);
                expect(box.left).to.be.at.least(edge);
                edge = box.right;
            }
            expect(edge).to.be.at.most(right);
            expect(shell.renderRoot.querySelectorAll('button.theme, button.logout')).to.have.length(2);
            expect(q(shell.renderRoot, '.bar .agent-switch')).to.not.equal(null);
        });
    }
});
