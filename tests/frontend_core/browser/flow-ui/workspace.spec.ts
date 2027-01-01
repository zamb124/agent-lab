import { executeServerCommand, setViewport } from '@web/test-runner-commands';
import { elementUpdated, expect, fixture, fixtureCleanup, html, waitUntil } from '../helpers/render.js';
import { ensureTokensLoaded, qs, searchControl, shadow } from '../helpers/dom.js';
import { bootstrapTestBus, resetPlatformState } from '../helpers/reset.js';
import '@platform/lib/components/flow-ui-workspace.js';
import type { FlowUiWorkspace } from '@platform/lib/components/flow-ui-workspace.js';
import type { RepositoryAction } from '@platform/lib/utils/desktop-ipc/RepositoryAction.js';
import '@platform/lib/components/platform-document-viewer-host.js';
import { blockElement } from '@platform/lib/flow-ui/editor/selection.js';
import { flowRecord } from '@platform/lib/flow-ui/components/platform-flow-ui-helpers.js';
import { PlatformFlowUI } from '@platform/lib/flow-ui/components/platform-flow-ui.js';

function key(target: Element, value: string, options: KeyboardEventInit = {}) {
    target.dispatchEvent(new KeyboardEvent('keydown', { key: value, bubbles: true, composed: true, ...options }));
}

describe('общая навигация по личным диалогам', () => {
    const fetchPage = window.fetch;
    const requests: { q: string; branch_id: string; flow_id: string; context_id: string }[] = [];

    beforeEach(async () => {
        resetPlatformState();
        bootstrapTestBus();
        await ensureTokensLoaded();
        await setViewport({ width: 1180, height: 760 });
        requests.length = 0;
        const projects: { project_id: string; name: string; revision: number; archived: boolean }[] = [];
        let sequence = 0;
        window.fetch = async (input, init) => {
            const url = new URL(input instanceof Request ? input.url : input, location.origin);
            if (url.pathname.endsWith('/sessions/projects')) {
                if (typeof init?.body !== 'string') throw new Error('missing name');
                const project = { project_id: 'p1', name: JSON.parse(init.body).name, revision: 1, archived: false };
                projects.push(project);
                return Response.json(project);
            }
            if (url.pathname.endsWith('/sessions/projects/change')) {
                if (typeof init?.body !== 'string') throw new Error('missing change');
                const { change } = JSON.parse(init.body);
                const project = projects[0]!;
                expect(change.project_id).to.equal(project.project_id);
                expect(change.revision).to.equal(project.revision);
                if (change.action === 'rename') project.name = change.name;
                else if (change.action === 'move') {
                    expect(change).to.include({ previous_project_id: null, flow_id: 'a', context_id: 'c0' });
                } else project.archived = change.action === 'archive';
                project.revision++;
                return Response.json(project);
            }
            if (url.pathname.endsWith('/sessions/project-chats')) {
                if (typeof init?.body !== 'string') throw new Error('missing project');
                expect(JSON.parse(init.body)).to.deep.equal({ project_id: 'p1', flow_id: 'a' });
                return Response.json({ context_id: 'reserved-' + (++sequence) });
            }
            if (url.pathname.endsWith('/sessions/workspace')) {
                if (init?.method !== 'POST' || typeof init.body !== 'string') throw new Error('Expected workspace request');
                const request = JSON.parse(init.body);
                requests.push(request);
                const active = request.context_id.startsWith('reserved-') ? 'p1' : null;
                if ((request.browse ? request.browse.project_id : active) === 'p1') {
                    return Response.json({ projects, active_project_id: active, sessions: { items: [], offset: 0, limit: 30, total: 0 } });
                }
                const items = ['дата;шт;итого\n2026-01-01;45;12000', 'Обзор поставок\nhttps://example.org/meeting\nЗапись'].map((text, index) => ({
                    user_id: 'me', flow_id: 'a', branch_id: request.q === 'other' ? 'other' : 'test', session_id: 'a:c' + index,
                    context_id: 'c' + index, first_message: text, last_activity: '2026-12-13T10:00:00Z',
                    flow_name: 'Garden', project_id: null, match_task_id: request.q ? 'turn-1' : null, snippet: request.q ? 'поставки за декабрь' : null,
                })).filter(row => !request.q || row.context_id === 'c1');
                return Response.json({ projects, active_project_id: active, sessions: { items, offset: 0, limit: 30, total: items.length } });
            }
            if (url.pathname.endsWith('/interface')) return Response.json({
                flow_id: 'a', branch_id: 'test', flow_identity: { title: 'A', image_url: null },
                viewer: { can_interact: true, can_share: false, auth_mode: 'platform' },
                capabilities: { cancel: false, voice: false, files: true }, look: null,
                document: { start_page_id: 'p', pages: [{ page_id: 'p', title: 'A', blocks: [
                    { type: 'conversation', block_id: 'conversation', settings: {} },
                ] }] },
            });
            return fetchPage(input, init);
        };
    });

    afterEach(() => {
        window.fetch = fetchPage;
        fixtureCleanup();
    });

    async function openWorkspace() {
        const workspace = await fixture<FlowUiWorkspace>(html`
            <flow-ui-workspace user-id="me" locale="ru" style="width:1100px;height:720px">
                <platform-flow-ui locale="ru" base-url="/flows" flow-id="a" branch-id="test" display="page"></platform-flow-ui>
            </flow-ui-workspace>
        `);
        const panel = shadow(workspace);
        await waitUntil(() => panel.querySelectorAll('.session').length === 2, 'no sessions');
        return { workspace, panel };
    }

    it('сворачивает инструменты по ширине чата и возвращает фокус после Escape', async () => {
        const { workspace, panel } = await openWorkspace();
        const chat = qs<PlatformFlowUI>(workspace, 'platform-flow-ui');
        workspace.workspace = { folder: 'Reports', branch: null, pick: async () => {} };
        workspace.style.width = '320px';
        await waitUntil(() => !!panel.querySelector('.tools'), 'chat tools');
        const button = qs(panel, '.tools');
        const bar = qs(shadow(chat), '.topbar');
        const visible = (el: Element) => el.getBoundingClientRect().height > 0;
        await waitUntil(() => visible(button) && !visible(bar), 'compact toolbar');
        expect(qs<HTMLImageElement>(button, 'img').src).to.include('/icons/more-vert.svg');
        expect(button.getAttribute('aria-expanded')).to.equal('false');
        button.click();
        await elementUpdated(workspace);
        expect(visible(bar)).to.equal(true);
        expect(button.getAttribute('aria-expanded')).to.equal('true');
        key(bar, 'Escape');
        await elementUpdated(workspace);
        expect(visible(bar)).to.equal(false);
        expect(button.matches(':focus-within')).to.equal(true);
        workspace.style.width = '1100px';
        await waitUntil(() => !visible(button) && visible(bar), 'inline toolbar');
        expect(qs(workspace, 'platform-flow-ui')).to.equal(chat);
    });

    it('переносит остановку в композер на время локальной команды и ждёт подтверждения отмены', async () => {
        const { workspace } = await openWorkspace();
        const chat = qs<PlatformFlowUI>(workspace, 'platform-flow-ui');
        const { store, contextId } = chat;
        if (!contextId || !store.interface) throw new Error('no chat');
        store.setInterface({
            ...store.interface, capabilities: { ...chat.capabilities, cancel: true },
            viewer: { ...flowRecord(store.interface.viewer), can_share: true },
        });
        const task = { id: 'local', contextId, status: { state: 'TASK_STATE_INPUT_REQUIRED' } };
        store.activeTaskId = task.id;
        store.applyFrame({ result: { task } });
        await elementUpdated(chat);
        const toolbar = shadow(qs(shadow(chat), 'flow-ui-task-controls'));
        await waitUntil(() => !!toolbar.querySelector('button'), 'waiting for user');
        const block = blockElement(chat, 'conversation');
        if (!block) throw new Error('no conversation');
        const root = shadow(qs(block, 'flow-ui-conversation'));
        store.setExecutingDevice('Mac');
        const control = () => root.querySelector('.composer flow-ui-task-controls')?.shadowRoot?.querySelector('button');
        await waitUntil(() => !!control(), 'local command');
        const stop = control()!;
        expect(toolbar.querySelector('button')).to.equal(null);
        expect(stop.disabled).to.equal(false);
        expect(stop.getBoundingClientRect().width).to.be.at.least(34);
        const sent: string[] = [];
        const confirm = new AbortController();
        const request = window.fetch;
        window.fetch = async (input, init) => {
            if (typeof init?.body !== 'string') return request(input, init);
            const { id, method, params } = JSON.parse(init.body);
            if (method !== 'CancelTask') return request(input, init);
            sent.push(params.id);
            await new Promise<void>(resolve => confirm.signal.addEventListener('abort', () => resolve(), { once: true }));
            return Response.json({ jsonrpc: '2.0', id, result: { ...task, status: { state: 'TASK_STATE_CANCELED' } } });
        };
        stop.click();
        await waitUntil(() => sent.length > 0 && stop.disabled, 'stop in progress');
        stop.click();
        store.setExecutingDevice(null);
        await waitUntil(() => !!toolbar.querySelector('button:disabled'), 'awaiting cancellation');
        expect(root.querySelector('.send:enabled')).to.equal(null);
        confirm.abort();
        await waitUntil(() => !store.taskCancellable, 'cancel confirmation');
        await waitUntil(() => !control() && !!root.querySelector('.composer .send'), 'next turn');
        expect(sent).to.deep.equal([task.id]);
        expect(toolbar.querySelector('button')).to.equal(null);
    });

    it('переносит один фрагмент и требует подтверждения для публикации, коммита и слияния', async () => {
        const { workspace, panel } = await openWorkspace();
        const actions: RepositoryAction[] = [];
        const head = 'a'.repeat(40), checkpoint = 'b'.repeat(40);
        const folder = '/workspaces/linnex';
        workspace.workspace = {
            folder, branch: 'feature/reports', pick: async () => {},
            repository: async action => {
                actions.push(action);
                const clean = action.kind === 'branch' && action.operation.kind !== 'publish';
                return {
                    head, alternate: '/workspaces/review', truncated: false, published: null,
                    branches: { targets: { main: 'target' }, destinations: ['github.com/team/app', 'gitverse.ru/team/app'],
                        digest: clean || action.kind === 'compare' ? null : 'reviewed', subject: 'Reports' },
                    base: action.kind === 'compare' ? checkpoint : head,
                    checkpoint: action.kind === 'inspect' ? null : checkpoint,
                    status: clean ? '' : ' M src/report.ts',
                    changes: clean ? [] : [{ label: 'src/report.ts', id: 'selected', editable: true,
                        header: '', hunks: ['@@ -1 +1 @@\n-const total = 12;\n+const total = 14;\n',
                            '@@ -20 +20 @@\n-old\n+new\n'] }],
                    workspace: { workspace_folder: folder, git_branch: 'feature/reports', has_git: true,
                        revision: 'version', default_shell: 'zsh', os_platform: 'macos', workspace_has_agents_md: false },
                };
            },
        };
        await elementUpdated(workspace);
        qs<HTMLElement>(panel, 'button.branch').click();
        await waitUntil(() => !!panel.querySelector('dialog.repository[open]'), 'open Git review');
        const dialog = qs<HTMLDialogElement>(panel, 'dialog.repository');
        const click = (kind: string) => qs<HTMLButtonElement>(dialog, `[data-action=repo-${kind}]`).click();
        await waitUntil(() => !!dialog.querySelector('.repo-file'), 'git review');
        const checkFileTools = () => {
            const row = qs(dialog, '.repo-file summary').getBoundingClientRect();
            const tools = qs(dialog, '.file-tools').getBoundingClientRect();
            const [restore, transfer] = dialog.querySelectorAll('.file-tools button');
            const left = restore!.getBoundingClientRect();
            const right = transfer!.getBoundingClientRect();
            expect(left.height).to.equal(row.height);
            expect(left.width).to.equal(left.height);
            expect(right.height).to.equal(left.height);
            expect(right.left - left.right).to.be.at.least(4);
            expect(tools.left - row.right).to.be.at.least(4);
        };
        checkFileTools();
        expect(qs(dialog, '.repo-heading .added').textContent).to.equal('+2');
        expect(qs(dialog, '.repo-heading .removed').textContent).to.equal('−2');
        click('checkpoint');
        await elementUpdated(workspace);
        expect(actions).to.deep.equal([{ kind: 'inspect' }]);
        click('confirm');
        await waitUntil(() => !!dialog.querySelector('[data-action=repo-compare]'), 'checkpoint');
        expect(actions.at(-1)).to.deep.equal({ kind: 'checkpoint', head, previous: null });
        click('compare');
        await waitUntil(() => !!dialog.querySelector('.repo-heading code'), 'compare');
        qs<HTMLElement>(dialog, '.repo-file summary').click();
        await setViewport({ width: 390, height: 740 });
        checkFileTools();
        expect(dialog.scrollWidth).to.be.at.most(dialog.clientWidth);
        for (const btn of dialog.querySelectorAll<HTMLButtonElement>('button[data-action]')) {
            expect(btn.getAttribute('aria-label')).to.equal(btn.title);
            expect(btn.title).not.to.equal('');
            expect(btn.querySelector('.fu-glyph')).not.to.equal(null);
            expect(btn.getBoundingClientRect().width).to.be.at.least(44);
        }
        expect(dialog.querySelector('pre .removed')?.textContent).to.include('12');
        qs<HTMLButtonElement>(dialog.querySelectorAll('.hunk-tools')[1]!, '[data-action=repo-transfer-hunk]').click();
        await elementUpdated(workspace);
        expect(actions.at(-1)).to.deep.equal({ kind: 'compare', checkpoint });
        expect(dialog.querySelector('[role=alert]')?.textContent).to.include('/workspaces/review');
        expect(qs(dialog, '[data-action=repo-confirm]').textContent).to.include('Перенести фрагмент');
        expect(dialog.scrollWidth).to.be.at.most(dialog.clientWidth);
        click('confirm');
        await waitUntil(() => !!dialog.querySelector('.repo-done'), 'transfer');
        expect(actions.at(-1)).to.deep.equal({ kind: 'transfer', id: 'selected', base: checkpoint, hunk: 1 });
        click('merge');
        await elementUpdated(workspace);
        expect(qs<HTMLButtonElement>(dialog, '[data-action=repo-confirm]').disabled).to.equal(true);
        click('cancel');
        await elementUpdated(workspace);
        click('publish');
        await elementUpdated(workspace);
        const count = actions.length;
        const destination = qs<HTMLElement>(dialog, '[data-field=destination]');
        destination.dispatchEvent(new CustomEvent('change', { detail: { value: 'gitverse.ru/team/app' } }));
        await elementUpdated(workspace);
        expect(dialog.textContent).to.include('GitVerse CLI');
        expect(actions.length).to.equal(count);
        click('confirm');
        await waitUntil(() => actions.length === count + 1, 'publish');
        expect(actions.at(-1)).to.deep.equal({ kind: 'branch', branch: 'feature/reports', head, operation: {
            kind: 'publish', target: 'main', destination: 'gitverse.ru/team/app', title: 'Reports',
        } });
        await waitUntil(() => !!dialog.querySelector('.repo-done'), 'published');
        click('commit');
        await elementUpdated(workspace);
        expect(qs<HTMLButtonElement>(dialog, '[data-action=repo-confirm]').disabled).to.equal(true);
        qs<HTMLElement>(dialog, '[data-field=message]').dispatchEvent(new CustomEvent('change', { detail: { value: 'Report' } }));
        await elementUpdated(workspace);
        click('confirm');
        await waitUntil(() => !!dialog.querySelector('.repo-done'), 'commit');
        expect(actions.at(-1)).to.deep.equal({ kind: 'branch', branch: 'feature/reports', head, operation: {
            kind: 'commit', digest: 'reviewed', title: 'Report',
        } });
        click('merge');
        await elementUpdated(workspace);
        expect(actions.length).to.equal(count + 2);
        click('confirm');
        await waitUntil(() => !!dialog.querySelector('.repo-done'), 'merge');
        expect(actions.at(-1)).to.deep.equal({ kind: 'branch', branch: 'feature/reports', head, operation: {
            kind: 'merge', source: 'main', tip: 'target',
        } });
        dialog.close();
    });

    it('запрашивает навыки по требованию и скрывает их за пределами личной сессии', async () => {
        const original = window.fetch;
        const urls: string[] = [];
        let authMode = 'platform';
        window.fetch = async (input, init) => {
            const url = new URL(input instanceof Request ? input.url : input, location.origin);
            if (url.searchParams.has('include_skills')) {
                urls.push(url.href);
                return Response.json({ skill_catalog: { desktop_online: false, missing: 1, skills: [
                    { name: 'desktop-workspace', actions: ['local_read', 'local_edit'], restricted: 0, unresolved: 0 },
                    { name: 'documents', actions: ['read_file'], restricted: 2, unresolved: 1 },
                ] } });
            }
            const response = await original(input, init);
            if (!url.pathname.endsWith('/interface')) return response;
            const body = await response.json();
            return Response.json({ ...body, viewer: { ...body.viewer, can_share: true, auth_mode: authMode } });
        };
        await setViewport({ width: 320, height: 610 });
        const mount = async () => {
            const chat = await fixture<PlatformFlowUI>(html`<platform-flow-ui locale="ru" profile="spa"
                base-url="/flows" flow-id="a" branch-id="test" display="page"></platform-flow-ui>`);
            await waitUntil(() => !!shadow(chat).querySelector('.top-actions'), 'chrome');
            return shadow(chat).querySelector('flow-ui-skills');
        };
        const control = await mount();
        if (!control) throw new Error('missing skills');
        const root = shadow(control);
        expect(urls).to.have.length(0);
        qs<HTMLButtonElement>(root, '.trigger').click();
        await waitUntil(() => root.querySelectorAll('details').length === 2, 'skill catalog');
        const [request] = urls;
        if (!request) throw new Error('skill request required');
        expect(new URL(request).searchParams.get('branch_id')).to.equal('test');
        expect(qs(root, '.desktop').textContent).to.include('Desktop');
        const dialog = qs<HTMLDialogElement>(root, 'dialog');
        expect(dialog.scrollWidth).to.equal(dialog.clientWidth);
        const chat = control.getRootNode();
        if (!(chat instanceof ShadowRoot) || !(chat.host instanceof HTMLElement)) throw new Error('chat host required');
        chat.host.style.setProperty('--flow-ui-tools-display', 'none');
        expect(dialog.getBoundingClientRect().height).to.be.greaterThan(0);
        qs<HTMLDetailsElement>(root, 'details').open = true;
        await elementUpdated(control);
        qs(root, 'platform-field').dispatchEvent(new CustomEvent('change', { detail: { value: 'READ_FILE' } }));
        await elementUpdated(control);
        expect(root.querySelectorAll('details')).to.have.length(1);
        expect(root.textContent).not.to.include('local_read');
        expect(qs<HTMLDetailsElement>(root, 'details').open).to.equal(true);
        expect(qs(root, 'code[data-match]').textContent).to.equal('read_file');
        expect(qs(root, 'summary small').textContent).to.include('Разрешено · 1');
        qs<HTMLButtonElement>(root, 'dialog header button').click();
        await waitUntil(() => urls.length === 2 && !!root.querySelector('code[data-match]'), 'refresh skills');
        expect(root.querySelectorAll('details')).to.have.length(1);
        dialog.close();
        await waitUntil(() => !root.querySelector('details'), 'clear skills');
        for (authMode of ['embed', 'share']) expect(await mount()).to.equal(null);
        expect(qs(chat, '.topbar').getBoundingClientRect().height).to.equal(0);
        expect(urls).to.have.length(2);
    });

    async function createProject(panel: ShadowRoot) {
        qs<HTMLButtonElement>(panel, '.add').click();
        await waitUntil(() => !!panel.querySelector('.name'), 'project input');
        const field = qs(panel, '.name');
        field.dispatchEvent(new CustomEvent('change', { detail: { value: '  Портал  ' } }));
        await waitUntil(() => !panel.querySelector<HTMLButtonElement>('.save')?.disabled, 'save');
        qs<HTMLButtonElement>(panel, '.save').click();
        await waitUntil(() => panel.querySelector('.project[aria-pressed=true]')?.textContent?.trim() === 'Портал', 'selection');
    }

    async function documentWorkspace(failFirst: boolean) {
        const { workspace, panel } = await openWorkspace();
        const host = qs<PlatformFlowUI>(workspace, 'platform-flow-ui');
        await host.startNewContext('c0');
        await waitUntil(() => !!panel.querySelector('.session[aria-current=page]'), 'active session');
        const fallback = window.fetch;
        const attempts: unknown[] = [];
        window.fetch = async (input, init) => {
            const path = new URL(input instanceof Request ? input.url : input, location.origin).pathname;
            if (path.endsWith('/editor-config')) return Response.json({
                file_id: 'report', handler: 'text', original_name: 'report.html', content_type: 'text/html',
                capabilities: { view: true, edit: true, sync_on_close: true, download: false, preview: true },
                text: {
                    stream_url: '/documents/api/v1/viewer-stream?file_id=report',
                    save_url: '/documents/api/v1/viewer-save?file_id=report',
                    content_type: 'text/html', presentation: 'html', edit_mode: true,
                    max_edit_bytes: 512000, default_view_mode: 'preview',
                },
            });
            if (path.endsWith('/viewer-stream')) return new Response('report');
            if (path.endsWith('/files/report/sync')) {
                attempts.push(JSON.parse(String(init?.body)));
                if (failFirst && attempts.length === 1) return Response.json({}, { status: 503 });
                return Response.json({ file_id: 'report', file_size: 6, checksum: 'saved-report' });
            }
            return fallback(input, init);
        };
        const open = async (dirty = false) => {
            host.dispatchEvent(new CustomEvent('platform-document-request', {
                bubbles: true, composed: true, cancelable: true, detail: { fileId: 'report', name: 'report.html' },
            }));
            await waitUntil(() => !!panel.querySelector('platform-document-viewer-host'), 'editor');
            qs(panel, 'platform-document-viewer-host').dispatchEvent(new CustomEvent('document-state', { detail: { dirty } }));
            await elementUpdated(workspace);
        };
        return { workspace, panel, open, attempts };
    }

    it('открывает один документ из вложения, ответа и списка файлов без права делиться сессией', async () => {
        const { workspace, panel } = await documentWorkspace(false);
        const chat = qs<PlatformFlowUI>(workspace, 'platform-flow-ui');
        const file = { file_id: 'report', original_name: 'report.html', file_size: 2048 };
        const card = { type: 'file_card', block_id: 'report-card', file: null, file_id: file.file_id };
        chat.store.applyFrame({ result: { task: {
            id: 'report-turn', contextId: chat.contextId, status: { state: 'TASK_STATE_COMPLETED' },
            history: [{ messageId: 'message', role: 'ROLE_USER', parts: [
                { text: 'Отчёт' },
                { url: '/flows/api/v1/files/download/report', filename: file.original_name, mediaType: 'text/html' },
            ] }],
            artifacts: [
                { artifactId: 'state', name: 'state', parts: [{ mediaType: 'application/json', data: { files: [file] } }] },
                { artifactId: 'ui', name: 'ui', parts: [{ mediaType: 'application/vnd.platform.ui+json',
                    data: { kind: 'render', slot_id: 'conversation', blocks: [card] } }] },
            ],
        } } });
        const root = shadow(chat);
        await elementUpdated(chat);
        expect(chat.getAttribute('data-chrome')).to.equal('minimal');
        expect(chat.store.state.files).to.deep.equal([file]);
        await waitUntil(() => !!root.querySelector('flow-ui-files-panel'), 'session files');
        expect(shadow(qs(root, 'flow-ui-share-menu')).querySelectorAll('summary')).to.have.length(0);
        const files = qs(root, 'flow-ui-files-panel');
        const trigger = qs(shadow(files), '.trigger');
        trigger.click();
        await elementUpdated(files);
        expect(shadow(files).querySelectorAll('.file-row')).to.have.length(1);
        const row = qs(shadow(files), '.file-row');
        row.focus();
        key(row, 'Escape');
        await elementUpdated(files);
        expect(trigger.matches(':focus')).to.equal(true);
        expect(trigger.getAttribute('aria-expanded')).to.equal('false');
        const block = blockElement(chat, 'conversation');
        if (!block) throw new Error('no conversation');
        const conversation = shadow(qs(block, 'flow-ui-conversation'));
        const link = qs(conversation, 'a.fu-file');
        expect(link.textContent?.trim()).to.equal(row.textContent?.trim());
        expect(link.hasAttribute('aria-current')).to.equal(false);
        link.click();
        await waitUntil(() => !!panel.querySelector('platform-document-viewer-host'), 'open from answer');
        await waitUntil(() => link.getAttribute('aria-current') === 'true', 'selected answer file');
        const viewer = qs(panel, 'platform-document-viewer-host');
        qs(conversation, '.files.user button.composer-file-chip').click();
        await elementUpdated(workspace);
        expect(panel.querySelector('platform-document-viewer-host') === viewer).to.equal(true);
        const close = qs(panel, '.document-close');
        expect(close.matches(':focus')).to.equal(true);
        const layout = qs(shadow(qs(panel, '.document-layout')), 'button');
        expect(layout.offsetHeight).to.equal(close.offsetHeight);
        expect(layout.offsetWidth).to.equal(close.offsetWidth);
        trigger.click();
        await elementUpdated(files);
        expect(qs(shadow(files), '.file-row').getAttribute('aria-current')).to.equal('true');
        qs(shadow(files), '.file-row').click();
        await elementUpdated(workspace);
        expect(panel.querySelector('platform-document-viewer-host') === viewer).to.equal(true);
        expect(trigger.getAttribute('aria-expanded')).to.equal('false');
        qs(panel, '.document-close').click();
        await waitUntil(() => !link.hasAttribute('aria-current'), 'clear file selection');
    });

    it('показывает источники текущего ответа по одному разу, учитывает видимость памяти', async () => {
        const { workspace } = await openWorkspace();
        const chat = qs<PlatformFlowUI>(workspace, 'platform-flow-ui');
        const { store, contextId } = chat;
        const href = 'https://example.org/orders#december';
        const task = { id: 'report', contextId, status: { state: 'TASK_STATE_COMPLETED' },
            history: [{ role: 'ROLE_USER', messageId: 'u', parts: [{ text: 'Что с заказами?' }] }],
            artifacts: [
                { artifactId: 'a', name: 'memory:recall:a', parts: [{ data: { hit_count: 7, top: [
                    { name: 'Журнал заказов', entity_id: 'a', source_url: href },
                    { name: 'Другая запись', entity_id: 'b', source_url: href },
                    { name: 'Копия', entity_id: 'a', source_url: 'https://example.org/other' },
                    { name: 'Без адреса' },
                    { name: 'Некорректный адрес', source_url: 'https://' },
                    { name: 'С паролем', source_url: 'https://user:pass@example.org' },
                    { name: 'Внутренний', source_url: 'file:///orders' },
                ] } }] },
                { artifactId: 'b', name: 'memory:retain:b', parts: [{ data: { written_count: 1,
                    top: [{ name: 'Новая запись', source_url: 'https://example.org/created' }] } }] },
                { artifactId: 'r', name: 'response', parts: [{ text: 'Доставлено 12 заказов.' }] },
            ] };
        store.applyFrame({ result: { task } });
        const block = blockElement(chat, 'conversation');
        if (!block) throw new Error('no conversation');
        const root = shadow(qs(block, 'flow-ui-conversation'));
        await waitUntil(() => !!root.querySelector('.memory-sources'), 'sources');
        const sources = qs<HTMLDetailsElement>(root, '.memory-sources');
        expect(sources.open).to.equal(false);
        expect(qs(sources, '.step-count').textContent).to.equal('1');
        qs(sources, 'summary').click();
        expect(sources.querySelectorAll('a')).to.have.length(1);
        expect(qs<HTMLAnchorElement>(sources, 'a').href).to.equal(href);
        expect(qs(sources, 'small').textContent).to.equal('example.org');
        const face = store.interface;
        if (!face) throw new Error('no interface');
        const settings = { show_memory: false };
        store.setInterface({ ...face, document: { start_page_id: 'p', pages: [{ page_id: 'p', title: 'A', blocks: [
            { type: 'conversation', block_id: 'conversation', settings },
        ] }] } });
        await waitUntil(() => !root.querySelector('.memory-sources, .fu-memory-chip'), 'hidden sources');
    });

    it('не выделяет совпавший контекст другой ветки в поиске', async () => {
        const { workspace, panel } = await openWorkspace();
        await qs<PlatformFlowUI>(workspace, 'platform-flow-ui').startNewContext('c1');
        await waitUntil(() => !!panel.querySelector('.session[aria-current]'), 'current session');
        expect(workspace.sessionTitle).to.equal('Обзор поставок');
        expect(qs(panel, '.session:not([aria-current])').getAttribute('title')).to.equal('2026-01-01 · дата;шт;итого');
        qs(panel, '.search').dispatchEvent(new CustomEvent('change', { detail: { value: 'other' } }));
        await waitUntil(() => !!panel.querySelector('.session .excerpt'), 'branch result');
        expect(qs(panel, '.source').textContent).to.contain('other');
        expect(panel.querySelectorAll('.session[aria-current]')).to.have.length(0);
        expect(workspace.sessionTitle).to.equal('Обзор поставок');
        await qs<PlatformFlowUI>(workspace, 'platform-flow-ui').startNewContext('fresh');
        await waitUntil(() => workspace.sessionTitle === '', 'reset session title');
    });

    it('оставляет историю рядом с файлом, измеряет свободное место и сохраняет редактор при сужении', async function () {
        this.timeout(10_000);
        const { workspace, panel, open } = await documentWorkspace(false);
        await setViewport({ width: 1500, height: 800 });
        workspace.style.width = '1440px';
        await open();
        const viewer = qs(panel, 'platform-document-viewer-host');
        const pane = qs(panel, '.workspace-document');
        const divider = qs(panel, '[role=separator]');
        await waitUntil(() => panel.querySelectorAll('aside').length === 1, 'wide layout after ResizeObserver');
        const available = workspace.clientWidth - qs(panel, 'aside').getBoundingClientRect().width;
        const percent = () => Number(divider.getAttribute('aria-valuenow'));
        const initial = percent();
        key(divider, 'ArrowLeft');
        await elementUpdated(workspace);
        expect(percent()).to.equal(initial + 2);
        expect(pane.getBoundingClientRect().width).to.be.closeTo(available * percent() / 100, 1);
        workspace.style.width = '900px';
        await waitUntil(() => !panel.querySelector('aside'), 'temporary collapse');
        for (let i = 0; i < 12; i++) {
            key(divider, 'ArrowLeft');
            await elementUpdated(workspace);
        }
        expect(qs(panel, 'section').clientWidth).to.be.at.least(420);
        expect(percent()).to.equal(Number(divider.getAttribute('aria-valuemax')));
        key(workspace, 'k', { code: 'KeyK', ctrlKey: true });
        await waitUntil(() => !!panel.querySelector('.overlay'), 'overlay');
        key(qs(panel, '.search'), 'Escape');
        await waitUntil(() => !panel.querySelector('aside'), 'overlay closes first');
        workspace.style.width = '390px';
        await waitUntil(() => pane.hasAttribute('data-cover'), 'phone document');
        expect(qs<HTMLElement>(panel, 'section').inert).to.equal(true);
        workspace.style.width = '1100px';
        await waitUntil(() => !pane.hasAttribute('data-cover'), 'split');
        expect(qs(panel, 'platform-document-viewer-host')).to.equal(viewer);
        qs<HTMLButtonElement>(panel, '.document-close').click();
        await waitUntil(() => !!panel.querySelector('aside'), 'restore history');
        qs<HTMLButtonElement>(panel, '.toggle').click();
        await elementUpdated(workspace);
        await open();
        workspace.style.width = '1440px';
        qs<HTMLButtonElement>(panel, '.document-close').click();
        await waitUntil(() => !panel.querySelector('.workspace-document'), 'close');
        expect(panel.querySelector('aside')).to.equal(null);
    });

    it('сохраняет активный документ при переходе к сообщению и блокирует уход до записи текста', async () => {
        const { workspace, panel, open, attempts } = await documentWorkspace(true);
        await open(true);
        const initial = requests.at(-1)?.context_id;
        expect(initial).to.equal('c0');
        qs<HTMLElement>(panel, '.toggle').click();
        await waitUntil(() => !!panel.querySelector('.session'), 'session list');
        qs<HTMLElement>(panel, '.session').click();
        await elementUpdated(workspace);
        expect(attempts).to.have.length(0);
        expect(panel.querySelector('.workspace-document')).not.to.equal(null);
        qs<HTMLElement>(panel, '[data-action=reset-context]').click();
        await waitUntil(() => !!panel.querySelector('.workspace-document [role=alert]'), 'unsaved text');
        expect(attempts).to.have.length(0);
        expect(requests.at(-1)?.context_id).to.equal(initial);
        qs(panel, 'platform-document-viewer-host').dispatchEvent(new CustomEvent('document-state', { detail: { dirty: false } }));
        await elementUpdated(workspace);
        qs<HTMLElement>(panel, '[data-action=reset-context]').click();
        await waitUntil(() => !!panel.querySelector('.workspace-document [role=alert]'), 'sync error');
        expect(requests.at(-1)?.context_id).to.equal(initial);
        expect(attempts[0]).to.include({ close: true, dirty: false });
        qs<HTMLElement>(panel, '[data-action=reset-context]').click();
        await waitUntil(() => requests.at(-1)?.context_id !== initial, 'new session');
        expect(panel.querySelector('.workspace-document')).to.equal(null);
    });

    it('синхронизирует документ при смене сессии и создании проекта', async () => {
        const { workspace, panel, open, attempts } = await documentWorkspace(false);
        await open();
        qs<HTMLElement>(panel, '.toggle').click();
        await waitUntil(() => panel.querySelectorAll('.session').length === 2, 'session list');
        let selected = false;
        workspace.addEventListener('flow-ui-session-select', () => { selected = true; });
        qs<HTMLElement>(panel, '.session:not([aria-current=page])').click();
        await waitUntil(() => selected, 'session change');
        expect(attempts).to.have.length(1);
        await open();
        qs<HTMLElement>(panel, '.toggle').click();
        await waitUntil(() => !!panel.querySelector('.add'), 'project list');
        await createProject(panel);
        expect(attempts).to.have.length(2);
        expect(requests.at(-1)?.context_id).to.equal('reserved-1');
        expect(panel.querySelector('.workspace-document')).to.equal(null);
    });

    it('создаёт проект, открывает новые диалоги в нём и возвращается к старым', async function () {
        this.timeout(10_000);
        const { panel } = await openWorkspace();
        await createProject(panel);
        expect(panel.querySelectorAll('.session')).to.have.length(0);
        expect(requests.at(-1)?.context_id).to.equal('reserved-1');
        qs<HTMLElement>(panel, '[data-action=reset-context]').click();
        await waitUntil(() => requests.at(-1)?.context_id === 'reserved-2', 'new context in project');
        qs<HTMLButtonElement>(panel, '.project:last-child').click();
        await waitUntil(() => panel.querySelectorAll('.session').length === 2, 'old chats');
        expect(requests.at(-1)).to.deep.include({ context_id: 'reserved-2', browse: { project_id: null } });
        for (let i = 0; i < 4; i++) {
            qs<HTMLButtonElement>(panel, '.project[title="Портал"]').click();
            await waitUntil(() => !panel.querySelector('.session'), 'list switched');
            qs<HTMLButtonElement>(panel, '.project:last-child').click();
            await waitUntil(() => panel.querySelectorAll('.session').length === 2, 'returned');
        }
        expect(requests.at(-1)?.context_id).to.equal('reserved-2');
        qs<HTMLButtonElement>(panel, '.move').click();
        await waitUntil(() => !!panel.querySelector('.actions small'), 'move hint');
        qs<HTMLButtonElement>(panel, '.actions button').click();
        await waitUntil(() => !panel.querySelector('.move'), 'moved');
        const options = async () => {
            qs<HTMLButtonElement>(panel, '.projects .options').click();
            await waitUntil(() => !!panel.querySelector('.archive'), 'project options');
        };
        await options();
        qs<HTMLButtonElement>(panel, '.rename').click();
        await waitUntil(() => !!panel.querySelector('.name'), 'rename');
        qs(panel, '.name').dispatchEvent(new CustomEvent('change', { detail: { value: 'Филиал' } }));
        qs<HTMLButtonElement>(panel, '.save').click();
        await waitUntil(() => !!panel.querySelector('[title="Филиал"]'), 'renamed');
        await options();
        qs<HTMLButtonElement>(panel, '.archive').click();
        await waitUntil(() => !!panel.querySelector('details'), 'archived');
        qs<HTMLDetailsElement>(panel, 'details').open = true;
        await options();
        qs<HTMLButtonElement>(panel, '.archive').click();
        await waitUntil(() => !panel.querySelector('details'), 'restored');
        expect(requests.at(-1)?.context_id).to.equal('reserved-2');
    });

    it('предлагает редактируемые запросы для обычных задач и меняет их после выбора файлов', async () => {
        const { workspace } = await openWorkspace();
        const host = workspace.querySelector('platform-flow-ui');
        if (!(host instanceof PlatformFlowUI)) throw new Error('chat missing');
        const conversation = () => blockElement(host, 'conversation')?.querySelector('flow-ui-conversation')?.shadowRoot;
        await waitUntil(() => !!conversation()?.querySelector('textarea'), 'composer');
        const root = conversation()!;
        const field = qs<HTMLTextAreaElement>(root, 'textarea');
        const prompts = () => Array.from(root.querySelectorAll<HTMLButtonElement>('.fu-prompts button'));
        let sent = 0;
        host.sendText = async () => { sent++; };
        await waitUntil(() => prompts().length === 3, 'starters');
        const letter = prompts()[0]!;
        expect(letter.textContent).to.contain('Написать письмо');
        letter.click();
        await waitUntil(() => field.value.includes('кому я пишу'), 'letter draft');
        expect(root.activeElement).to.equal(field);
        expect(prompts()).to.have.length(0);
        field.value = '';
        field.dispatchEvent(new InputEvent('input'));
        const files = qs<HTMLInputElement>(root, 'input[type=file]');
        let opened = false;
        files.onclick = event => { event.preventDefault(); opened = true; };
        qs<HTMLButtonElement>(root, 'button[aria-label="Прикрепить файлы"]').click();
        expect(opened).to.equal(true);
        const add = (name: string) => {
            const data = new DataTransfer();
            data.items.add(new File(['example'], name));
            files.files = data.files;
            files.dispatchEvent(new Event('change'));
        };
        add('Договор.pdf');
        await waitUntil(() => prompts()[2]?.textContent?.trim() === 'Что стоит уточнить', 'one file');
        await setViewport({ width: 390, height: 740 });
        workspace.style.width = '374px';
        add('Новый договор.pdf');
        await waitUntil(() => prompts()[2]?.textContent?.trim() === 'Сравнить файлы', 'two files');
        expect(root.querySelectorAll('.composer-file-chip')).to.have.length(2);
        for (const button of prompts()) expect(button.offsetHeight).to.be.at.least(44);
        prompts()[2]!.click();
        await waitUntil(() => field.value.includes('таблице'), 'compare draft');
        expect(sent).to.equal(0);
        expect(root.querySelectorAll('.composer-file-chip')).to.have.length(2);
        key(field, 'Enter', { isComposing: true });
        expect(sent).to.equal(0);
        key(field, 'Enter');
        expect(sent).to.equal(1);
    });

    it('возвращает текст и вложение только в исходный чат без записи файлов в storage', async () => {
        const { workspace } = await openWorkspace();
        const host = workspace.querySelector('platform-flow-ui');
        if (!(host instanceof PlatformFlowUI)) throw new Error('chat missing');
        const conversation = () => blockElement(host, 'conversation')?.querySelector('flow-ui-conversation')?.shadowRoot;
        const field = () => conversation()?.querySelector<HTMLTextAreaElement>('textarea');
        await waitUntil(() => !!field(), 'composer');
        const first = host.contextId;
        const input = field()!;
        input.value = 'Черновик A';
        input.dispatchEvent(new InputEvent('input', { bubbles: true }));
        const files = conversation()?.querySelector<HTMLInputElement>('input[type=file]');
        if (!files) throw new Error('file input missing');
        const data = new DataTransfer();
        data.items.add(new File(['hello'], 'report.txt', { type: 'text/plain' }));
        files.files = data.files;
        files.dispatchEvent(new Event('change', { bubbles: true }));
        await waitUntil(() => !!conversation()?.querySelector('.composer-file-chip'), 'file');
        await host.startNewContext('other');
        await waitUntil(() => field()?.value === '' && !conversation()?.querySelector('.composer-file-chip'), 'clean draft');
        await host.startNewContext(first);
        await waitUntil(() => field()?.value === 'Черновик A', 'draft restored');
        expect(conversation()?.querySelector('.composer-file-chip')?.textContent).to.include('report.txt');
    });

    it('открывает историю при расширении чата без ошибки изменения размера HTML-блока', async () => {
        const { workspace, panel } = await openWorkspace();
        workspace.style.width = '390px';
        await waitUntil(() => !panel.querySelector('aside'), 'compact mode');
        const block = document.createElement('flow-ui-html-block');
        Object.assign(block, { block: { type: 'html', block_id: 'test', source: '<p>Test</p>', height: 'auto' } });
        workspace.append(block);
        await waitUntil(() => (block.shadowRoot?.querySelector('iframe')?.offsetHeight ?? 0) > 24, 'frame ready');
        workspace.style.width = '1100px';
        await waitUntil(() => !!panel.querySelector('aside'), 'desktop history');
        await elementUpdated(workspace);
        expect(shadow(block).querySelector('.error')).to.equal(null);
    });

    it('на телефоне сохраняет порядок уточнения, показывает работу и сворачивает историю действий', async function () {
        this.timeout(10_000);
        const { workspace, panel } = await openWorkspace();
        const chat = qs<PlatformFlowUI>(workspace, 'platform-flow-ui');
        const store = chat.store;
        const contextId = chat.contextId;
        if (!contextId) throw new Error('no context');
        const settings = { show_reasoning: true, show_memory: true, tool_calls: 'detailed' };
        const face = {
            ...chat.interface, flow_identity: { title: 'Lara' }, memory_banks: [{ name: 'Проекты', namespace: 'projects' }],
            viewer: { can_interact: true, can_share: true, auth_mode: 'platform' },
            capabilities: { cancel: true, files: true, voice: false },
            document: { start_page_id: 'p', pages: [{ page_id: 'p', title: 'Lara', blocks: [
                { type: 'agent_identity', block_id: 'identity', title: 'Lara' },
                { type: 'conversation', block_id: 'conversation', settings },
            ] }] },
        };
        const title = document.createElement('strong');
        title.slot = 'toolbar';
        title.style.textAlign = 'center';
        title.textContent = 'Lara';
        workspace.append(title);
        document.body.style.margin = '0';
        document.body.style.background = 'var(--bg-primary)';
        workspace.style.cssText = 'width:100vw;height:100dvh';
        await setViewport({ width: 390, height: 844 });
        await waitUntil(() => !panel.querySelector('aside'), 'mobile layout');
        store.setInterface(face);
        store.setStreaming(true);
        const submit = () => chat.dispatchEvent(new CustomEvent('flow-ui-submit-start', { bubbles: true, composed: true }));
        const input = { messageId: 'u1', role: 'ROLE_USER', parts: [{ text: 'Помоги составить план отпуска.' }] };
        const intro = 'Начнём с дат. Затем подберём маршрут и рассчитаем бюджет.';
        const question = 'Когда вы хотите поехать и на сколько дней?';
        const answer = 'В июле на две недели';
        const call = { id: 'a', name: 'ask_user', arguments: { question } };
        const artifacts = [
            { artifactId: 'm', name: 'memory:recall:m', parts: [{ data: { hit_count: 2, namespace: 'projects', namespaces: ['projects'] } }] },
            { artifactId: 'r', name: 'response', parts: [{ text: intro }] },
            { artifactId: 'a', name: 'tool_call:a', parts: [{ data: { tool: 'ask_user', tool_call_id: 'a', args: call.arguments } }] },
        ];
        const task = { id: 'turn', contextId, history: [input], artifacts,
            status: { state: 'TASK_STATE_INPUT_REQUIRED', message: { parts: [{ text: question }] } } };
        store.activeTaskId = task.id;
        store.applyFrame({ result: { task } });
        store.setStreaming(false);
        submit();
        await waitUntil(() => !!blockElement(chat, 'identity'), 'identity');
        const block = blockElement(chat, 'conversation');
        if (!block) throw new Error('no conversation');
        const root = shadow(qs(block, 'flow-ui-conversation'));
        const messages = () => [...root.querySelectorAll('.bubble')].map(el => el.textContent?.trim());
        await waitUntil(() => messages().includes(question), 'first question');
        expect(messages()).to.deep.equal([input.parts[0]?.text, intro, question]);
        expect(blockElement(chat, 'identity')?.getBoundingClientRect().height).to.equal(0);
        expect(root.querySelector('.typing')).to.equal(null);
        expect(panel.querySelector('.resume-session')).to.equal(null);
        const bar = shadow(chat);
        for (const tag of ['flow-ui-skills', 'flow-ui-task-controls', 'flow-ui-memory-brains', 'flow-ui-share-menu']) {
            const rect = qs(shadow(qs(bar, tag)), '.chrome-icon-btn').getBoundingClientRect();
            expect([rect.width, rect.height], tag).to.deep.equal([48, 48]);
        }
        store.setStreaming(true);
        store.setPending({ text: answer, messageId: 'u2', files: [] });
        await waitUntil(() => !!root.querySelector('[data-pending] .typing'), 'pending');
        const history = [input, { role: 'ROLE_AGENT', parts: [{ text: intro }], metadata: { tool_calls: [call] } },
            { role: 'ROLE_USER', messageId: 'u2', parts: [{ text: answer }] }];
        store.applyFrame({ result: { task: { ...task, history } } });
        await waitUntil(() => !root.querySelector('[data-pending]'), 'ack');
        expect(messages()).to.deep.equal([input.parts[0]?.text, intro, question, answer]);
        expect(qs(root, '.typing').textContent).to.contain('Думаю');
        const send = (artifactId: string, name: string, part: object) => store.applyFrame({ result: {
            artifactUpdate: { taskId: task.id, contextId, artifact: { artifactId, name, parts: [part] } },
        } });
        send('thought', 'reasoning', { text: 'Сопоставляю даты поездки с доступными вариантами.' });
        send('m2', 'memory:recall:m2', { data: { hit_count: 1, namespace: 'projects', namespaces: ['projects'] } });
        send('t', 'tool_call:t', { data: { tool: 'search', tool_call_id: 't', args: { query: 'июль' } } });
        await waitUntil(() => !!root.querySelector('[data-kind="tool"][open]'), 'detailed tool');
        expect(qs<HTMLDetailsElement>(root, '.fu-activity').open).to.equal(false);
        expect(qs(root, '[data-kind="tool"] .typing').textContent).to.contain('Поиск');
        expect(qs(root, '[data-kind="tool"] pre').textContent).to.contain('июль');
        send('res', 'tool_result:t', { data: { tool: 'search', tool_call_id: 't', outcome: 'ok', result: 'Готово' } });
        await waitUntil(() => !!root.querySelector('.fu-activity:not([open]) [data-kind="tool"][data-status="done"]'), 'collapsed');
        const field = qs<HTMLTextAreaElement>(root, 'textarea');
        field.focus();
        const composer = qs(root, '.composer');
        await Promise.allSettled(composer.getAnimations().map(animation => animation.finished));
        expect(getComputedStyle(composer).boxShadow).to.contain('2px');
        for (const width of [320, 390, 430]) {
            await setViewport({ width, height: 844 });
            const feed = qs(root, '.task-feed');
            expect(feed.scrollWidth).to.be.at.most(feed.clientWidth);
            expect(composer.scrollWidth).to.be.at.most(composer.clientWidth);
            expect(bar.querySelector('.top-actions')?.getBoundingClientRect().width).to.be.at.most(width);
            if (width === 390) await executeServerCommand('review-screenshot', { path: '/tmp/flows-mobile-thinking.png' });
        }
        qs<HTMLElement>(root, '.fu-activity > summary').click();
        qs<HTMLElement>(root, '[data-kind="reasoning"] summary').click();
        send('r2', 'response', { text: 'Предлагаю два варианта маршрута.' });
        await waitUntil(() => qs(root, '.typing').textContent?.includes('Пишу ответ') === true, 'writing');
        expect(qs<HTMLDetailsElement>(root, '[data-kind="reasoning"]').open).to.equal(true);
        send('failed', 'node_error_lookup', { data: { error: 'internal details' } });
        await waitUntil(() => !!root.querySelector('.fu-activity[data-error]'), 'failed step');
        const summary = qs(root, '.fu-activity[data-error] > summary');
        expect(summary.textContent).to.contain('Не удалось выполнить запрос');
        expect(summary.textContent).not.to.contain('internal details');
        expect(root.querySelectorAll('.typing')).to.have.length(1);
        expect(qs(root, '.typing').textContent).to.contain('Пишу ответ');
        store.applyFrame({ result: { statusUpdate: { taskId: task.id, contextId, status: { state: 'TASK_STATE_COMPLETED' } } } });
        store.setStreaming(false);
        await waitUntil(() => !root.querySelector('.typing'), 'finished');
        expect(messages().at(-1)).to.equal('Предлагаю два варианта маршрута.');
        await executeServerCommand('review-screenshot', { path: '/tmp/flows-mobile-steps.png' });
        settings.show_memory = settings.show_reasoning = false;
        store.setInterface(face);
        await waitUntil(() => !bar.querySelector('flow-ui-memory-brains'), 'hidden banks');
        expect(root.querySelector('[data-kind="memory"], [data-kind="reasoning"]')).to.equal(null);
    });

    it('при ширине 320px оставляет доступ к списку, поиску и папке с клавиатуры', async () => {
        const { workspace, panel } = await openWorkspace();
        await setViewport({ width: 320, height: 560 });
        workspace.style.width = '320px';
        workspace.style.height = '540px';
        Object.assign(workspace, { workspace: {
            folder: '/work/' + 'Заявки отдела документооборота'.repeat(4), branch: 'feature/2026',
            repository: async () => { throw new Error('No repository'); },
            pick: async () => {},
            access: { title: 'Доступ', options: [{ label: 'Спрашивать', active: true, hint: 'Режим', select: async () => {} }] },
        } });
        await waitUntil(() => !panel.querySelector('aside') && !!panel.querySelector('.folder'), 'compact mode');
        const bar = qs<HTMLElement>(panel, '.context');
        expect(bar.scrollWidth).to.be.at.most(bar.clientWidth);
        for (const selector of ['.folder', '.toggle', '.access', 'button.branch']) {
            const control = qs<HTMLElement>(panel, selector);
            expect(control.offsetHeight).to.be.at.least(44);
            expect(control.offsetWidth).to.be.at.least(44);
        }
        key(workspace, 'k', { code: 'KeyK', ctrlKey: true });
        await waitUntil(() => !!panel.querySelector('.overlay .session'), 'missing mobile history');
        const search = searchControl(qs(panel, '.search'));
        if (!search) throw new Error('search missing');
        await waitUntil(() => search.matches(':focus'), 'focus missing');
        expect(qs<HTMLElement>(panel, 'section').inert).to.equal(true);
        const overlay = qs<HTMLElement>(panel, '.overlay');
        if (!matchMedia('(prefers-reduced-motion: reduce)').matches) {
            expect(getComputedStyle(overlay).transitionProperty).to.equal('transform');
        }
        key(search, 'ArrowDown');
        const first = qs<HTMLElement>(panel, '.session');
        expect(first.matches(':focus')).to.equal(true);
        key(first, 'Escape');
        await waitUntil(() => !panel.querySelector('aside'), 'overlay still open');
        expect(qs<HTMLElement>(panel, 'section').inert).to.equal(false);
        expect(qs<HTMLElement>(panel, '.toggle').matches(':focus')).to.equal(true);
    });

    it('ищет по серверной истории и открывает результат с клавиатуры', async () => {
        const { workspace, panel } = await openWorkspace();
        expect(requests[0]).to.include({ flow_id: 'a', branch_id: 'test', q: '' });
        expect(requests[0]?.context_id).to.be.a('string').and.not.empty;
        expect(panel.querySelector('.folder')).to.equal(null);
        const selected: string[] = [];
        workspace.addEventListener('flow-ui-session-select', event => {
            if (event instanceof CustomEvent) selected.push(event.detail.session_id);
        });
        key(workspace, 'k', { code: 'KeyK', ctrlKey: true });
        const search = searchControl(qs(panel, 'platform-field'));
        if (!search) throw new Error('search field missing');
        await waitUntil(() => search.matches(':focus'), 'search not focused');
        search.value = 'ПОСТАВ';
        search.dispatchEvent(new InputEvent('input', { bubbles: true, composed: true }));
        await waitUntil(() => panel.querySelectorAll('.session').length === 1, 'filter not applied');
        expect(requests.at(-1)?.q).to.equal('ПОСТАВ');
        key(search, 'Enter');
        expect(selected).to.deep.equal(['a:c1']);
        const host = workspace.querySelector('platform-flow-ui');
        if (!(host instanceof PlatformFlowUI)) throw new Error('chat missing');
        await host.startNewContext('c1');
        await waitUntil(() => !!panel.querySelector('.session[aria-current=page] .excerpt'), 'lost search results');
        expect(requests.at(-1)).to.include({ q: 'ПОСТАВ', context_id: 'c1' });
        expect(search.value).to.equal('ПОСТАВ');
        key(search, 'Escape');
        await elementUpdated(workspace);
        await waitUntil(() => panel.querySelectorAll('.session').length === 2, 'search not cleared');
        key(search, 'Escape');
        await elementUpdated(workspace);
        expect(panel.querySelector('aside')).to.equal(null);
    });
});
