/**
 * Рождение заметки — нулевой шаг захвата памяти агента: пользователь пишет
 * новую заметку о встрече с клиентом и сохраняет её. Для обычного человека
 * это просто «записать, что было на встрече».
 *
 * Что доказывает тест на уровне wire:
 *   - рождение заметки — это ОБЫЧНОЕ создание сущности графа NetWorkle:
 *     уходит networkle/entities/create_requested с entity_type=note и namespace
 *     банка памяти — никакого memory-only пути записи не существует даже
 *     в самом первом действии пользователя;
 *   - форма — тот же редактор карточки, которым правятся клиенты и сделки.
 */
import { shot } from '../helpers/screenshot.js';
import { fixture, fixtureCleanup, html, expect, elementUpdated, waitUntil } from '../helpers/render.js';
import { bootstrapLocalizedTestBus } from '../helpers/reset.js';
import { seedCompanyNamespaceSelection } from '../helpers/namespace-selection.js';
import { CoreEvents, getPlatformBus } from '@platform/lib/events/index.js';
import { platformWs, WsTransportError } from '@platform/lib/events/effects/ws.effect.js';
import type { PlatformMarkdownEditor } from '@platform/lib/components/platform-markdown-editor.js';
import { executeServerCommand, sendKeys, sendMouse, setViewport } from '@web/test-runner-commands';
import { notebookViewports, seedNetworkle } from './notebook-fixture.js';
import {
    entitiesResource,
    entityCardOp,
    entityUpdateOp,
    entitySearchOp,
} from '../../../../apps/networkle/ui/events/resources/entities.resource.js';
import { entityTypesResource } from '../../../../apps/networkle/ui/events/resources/entity-types.resource.js';
import { namespacesResource } from '../../../../apps/networkle/ui/events/resources/namespaces.resource.js';
import {
    attachmentUploadOp,
    attachmentDeleteOp,
} from '../../../../apps/networkle/ui/events/resources/attachments.resource.js';
import { graphViewSlice } from '../../../../apps/networkle/ui/events/resources/graph-view.resource.js';
import { noteComposeSlice } from '../../../../apps/networkle/ui/events/resources/note-compose.resource.js';
import { platformFileCreateOp } from '@platform/lib/events/factories/platform-file-create.js';
import { tasksResource } from '../../../../apps/networkle/ui/events/resources/tasks.resource.js';
import { relationshipTypesResource } from '../../../../apps/networkle/ui/events/resources/relationship-types.resource.js';
import { relationshipsResource } from '../../../../apps/networkle/ui/events/resources/relationships.resource.js';
import { noteAnalyzeStartOp, noteMarkdownFormatOp } from '../../../../apps/networkle/ui/events/resources/notes.resource.js';
import '../../../../apps/networkle/ui/pages/note-page.js';
import '@platform/lib/components/platform-modal-stack.js';
import '../../../../apps/networkle/ui/modals/entity-delete-modal.js';
import { ensureTokensLoaded, qs, shadow, type TestEl } from '../helpers/dom.js';

const SHOT = '/tmp/networkle-note-create-memory.png';
const realRequest = platformWs.request;
const createPayloads: Array<Record<string, unknown>> = [];

describe('networkle note create — memory capture zero step', function () {
    this.timeout(20_000);

    beforeEach(async () => {
        createPayloads.length = 0;
        platformWs.request = (opts) => {
            const type = opts.type;
            if (type === 'networkle/entities/create_requested') {
                createPayloads.push((opts.payload ?? {}) as Record<string, unknown>);
                return Promise.resolve({
                    entity_id: 'note-new-1',
                    entity_type: 'note',
                    namespace: 'agent-brain',
                    name: (opts.payload as { name?: string }).name ?? '',
                });
            }
            if (type === 'networkle/namespaces/list_requested') {
                return Promise.resolve({
                    items: [
                        { namespace: 'agent-brain', name: 'Agent brain', networkle_settings: { agent_memory_bank: true } },
                    ],
                    total: 1,
                    limit: 100,
                    offset: 0,
                });
            }
            if (type === 'networkle/entities/query_requested') {
                const q = String((opts.payload as { query?: string } | undefined)?.query ?? '');
                if (q.toLowerCase().includes('ivan')) {
                    return Promise.resolve({
                        items: [
                            { entity_id: 'person-ivan-s', name: 'Ivan Sokolov', entity_type: 'person', namespace: 'agent-brain' },
                            { entity_id: 'person-ivan', name: 'Ivan Petrov', entity_type: 'person', namespace: 'agent-brain' },
                        ],
                        total: 2,
                        limit: 10,
                        offset: 0,
                    });
                }
                return Promise.resolve({ items: [], total: 0, limit: 100, offset: 0 });
            }
            return Promise.resolve({ items: [], total: 0, limit: 100, offset: 0 });
        };
        await bootstrapLocalizedTestBus('networkle', {
            factories: [
                entitiesResource,
                entityCardOp,
                relationshipsResource,
                relationshipTypesResource,
                tasksResource,
                noteAnalyzeStartOp,
                noteMarkdownFormatOp,
                entityTypesResource,
                namespacesResource,
                entityUpdateOp,
                entitySearchOp,
                attachmentUploadOp,
                attachmentDeleteOp,
                platformFileCreateOp,
                graphViewSlice,
                noteComposeSlice,
            ],
        }, 'en');
        seedCompanyNamespaceSelection('c-test', 'agent-brain');
        await ensureTokensLoaded();
        await setViewport({ width: 1400, height: 950 });
        document.body.style.margin = '0';
        document.body.style.background = 'var(--bg-primary)';
    });

    afterEach(() => {
        delete document.documentElement.dataset.theme;
        platformWs.request = realRequest;
        fixtureCleanup();
        // Модали порталятся в document.body ВНЕ дерева fixture — переживают
        // cleanup и протекают в кадры следующих тестов (поймано скриншотным
        // ревью: модаль забывания с wiped-стейтом видна в кадре правки).
        // Уносим явно — harness обязан быть честным о своих границах
        for (const modal of Array.from(document.querySelectorAll('networkle-entity-delete-modal'))) {
            modal.remove();
        }
    });

    const deepQuery = (root: ParentNode, selector: string): Element | null => {
        const direct = root.querySelector(selector);
        if (direct !== null) return direct;
        for (const el of root.querySelectorAll('*')) {
            if (el instanceof HTMLElement && el.shadowRoot) {
                const found = deepQuery(el.shadowRoot, selector);
                if (found !== null) return found;
            }
        }
        return null;
    };

    const existing = {
        entity_id: 'note-edit', entity_type: 'note', namespace: 'agent-brain',
        name: 'Пробный тираж', description: 'Печать в пятницу.\n\n**Фотоальбом** уже в мастерской.',
        note_date: '2026-12-24', tags: ['печать'], attachment_ids: [],
    };

    async function openNote(attachments: Record<string, unknown>[] = []) {
        seedNetworkle('ru');
        const view = await fixture<HTMLElement>(html`
            <networkle-note-card-view mode="view" .note=${existing} .card=${{ attachments }}
                style="display:block;height:100dvh;padding:var(--space-3);box-sizing:border-box;background:var(--bg-primary)"
            ></networkle-note-card-view>
        `);
        await elementUpdated(view);
        return shadow(view);
    }

    for (const width of [320, 390, 1440]) {
        it(`changes a day and tags in the reading surface at ${width}px without opening the editor`, async () => {
            const height = width === 320 ? 640 : 844;
            await setViewport({ width, height });
            const theme = width === 390 ? 'dark' : 'light';
            document.documentElement.dataset.theme = theme;
            const writes: unknown[] = [];
            const original = platformWs.request;
            const root = await openNote();
            const updated = { ...existing, note_date: '2026-12-10', tags: ['печать', 'Альбом'] };
            platformWs.request = async opts => {
                if (opts.type !== 'networkle/entities/update_requested') return original(opts);
                writes.push(opts.payload);
                Object.assign(root.host, { note: updated });
                return updated;
            };
            await document.fonts.ready;
            const trigger = deepQuery(root, 'button.trigger');
            if (!(trigger instanceof HTMLButtonElement)) throw new Error('Missing calendar trigger');
            const tags = deepQuery(root, 'input.tag-input');
            if (!(tags instanceof HTMLInputElement)) throw new Error('Missing tag input');
            expect(Math.abs(tags.getBoundingClientRect().y - trigger.getBoundingClientRect().y)).to.be.lessThan(15);
            const touch = matchMedia('(pointer: coarse)').matches;
            const press = async (control: HTMLButtonElement) => {
                const { left, top, width, height } = control.getBoundingClientRect();
                const x = Math.round(left + width / 2);
                const y = Math.round(top + height / 2);
                if (touch) await executeServerCommand('tap-control', { x, y });
                else await sendMouse({ type: 'click', position: [x, y] });
            };
            if (touch) expect(trigger.getBoundingClientRect().height).to.be.at.least(48);
            await press(trigger);
            const day = 'button[data-date="2026-12-10"]';
            await waitUntil(() => Boolean(deepQuery(root, day)?.getBoundingClientRect().height));
            const button = deepQuery(root, day);
            if (!(button instanceof HTMLButtonElement)) throw new Error('Missing calendar day');
            const popup = deepQuery(root, 'platform-popover:popover-open');
            if (!(popup instanceof HTMLElement)) throw new Error('Missing open date picker');
            await waitUntil(() => getComputedStyle(popup).opacity === '1');
            expect(popup.querySelectorAll('.footer-actions button').length).to.equal(1);
            expect(popup.getBoundingClientRect().right).to.be.at.most(width);
            expect(popup.getBoundingClientRect().bottom).to.be.at.most(height);
            await executeServerCommand('review-screenshot', {
                path: `/tmp/networkle-inline-calendar-${width}-${theme}.png`, x: 0, y: 0, width, height,
            });
            await press(button);
            await waitUntil(() => !deepQuery(root, day));
            tags.focus();
            tags.value = 'Альбом';
            tags.dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter', bubbles: true, composed: true }));
            await waitUntil(() => writes.length > 0, 'metadata autosaved', { timeout: 3500 });
            await elementUpdated(root.host);
            expect(writes).to.deep.equal([{ entity_id: existing.entity_id, note_date: updated.note_date, tags: updated.tags }]);
            expect(root.querySelector('.markdown strong')?.textContent).to.equal('Фотоальбом');
            expect(root.querySelector('.title-input, platform-markdown-editor, .note-properties')).to.equal(null);
            expect(trigger.textContent).to.contain('10.12.2026');
            expect(root.host.scrollWidth).to.be.at.most(width);
            tags.blur();
            await executeServerCommand('review-screenshot', {
                path: `/tmp/networkle-inline-tags-${width}-${theme}.png`, x: 0, y: 0, width, height,
            });
        });
    }

    it('replaces an untitled note in a single click without typing over the generated name', async () => {
        const root = await openNote();
        Object.assign(root.host, { note: { ...existing, name: 'Без названия' } });
        await elementUpdated(root.host);
        const original = platformWs.request;
        const writes: unknown[] = [];
        platformWs.request = async opts => {
            if (opts.type !== 'networkle/entities/update_requested') return original(opts);
            writes.push(opts.payload);
            return existing;
        };
        qs<HTMLElement>(root, '.title').click();
        await elementUpdated(root.host);
        const title = qs<HTMLTextAreaElement>(root, '.title-input');
        expect(title.value).to.equal('');
        expect(root.activeElement).to.equal(title);
        await sendKeys({ type: 'Album' });
        title.dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter', ctrlKey: true, bubbles: true }));
        await waitUntil(() => writes.length === 1);
        expect(writes).to.deep.equal([{ entity_id: existing.entity_id, name: 'Album' }]);
    });

    it('keeps unsaved tags through a failed write and sends only new changes when typing continues', async () => {
        const original = platformWs.request;
        const writes: unknown[] = [];
        const root = await openNote();
        platformWs.request = async opts => {
            if (opts.type !== 'networkle/entities/update_requested') return original(opts);
            writes.push(opts.payload);
            if (writes.length === 1) throw new WsTransportError('Сервис временно недоступен', 'unavailable');
            return { ...existing, tags: [], name: 'Тираж' };
        };
        const remove = deepQuery(root, 'button.tag-remove');
        if (!(remove instanceof HTMLButtonElement)) throw new Error('Missing remove tag action');
        remove.click();
        await waitUntil(() => Boolean(root.querySelector('.retry-write')), 'retry tag removal', { timeout: 3500 });
        expect(root.querySelector('.title-input')).to.equal(null);
        expect(deepQuery(root, 'button.tag-remove')).to.equal(null);
        qs<HTMLElement>(root, '.title').click();
        await elementUpdated(root.host);
        const title = qs<HTMLTextAreaElement>(root, '.title-input');
        title.value = 'Тираж';
        title.dispatchEvent(new Event('input'));
        qs<HTMLButtonElement>(root, '.retry-write').click();
        await waitUntil(() => writes.length === 2);
        expect(writes).to.deep.equal([
            { entity_id: existing.entity_id, tags: [] },
            { entity_id: existing.entity_id, tags: [], name: 'Тираж' },
        ]);
    });

    for (const { width, height, theme } of [...notebookViewports, { width: 320, height: 640, theme: 'light' }]) {
        it(`places the caret in visible prose and autosaves just the text at ${width} in ${theme}`, async () => {
            await setViewport({ width, height });
            document.documentElement.dataset.theme = theme;
            const writes: unknown[] = [];
            const original = platformWs.request;
            platformWs.request = async opts => {
                if (opts.type === 'networkle/entities/item_requested') return existing;
                if (opts.type === 'networkle/entities/card_requested') {
                    return { entity: existing, relationships: [], related_entities: [], linked_tasks: [] };
                }
                if (opts.type !== 'networkle/entities/update_requested') return original(opts);
                writes.push(opts.payload);
                return { ...existing, description: existing.description.replace('Фотоальбом', 'Фотокаталог и альбом') };
            };
            seedNetworkle('ru');
            const page = await fixture<HTMLElement>(html`
                <networkle-note-page .noteId=${existing.entity_id}
                    style="display:block;height:100dvh;padding:var(--space-3);box-sizing:border-box;background:var(--bg-primary)"
                ></networkle-note-page>
            `);
            await waitUntil(() => Boolean(shadow(page).querySelector('networkle-note-card-view')));
            const root = shadow(qs(shadow(page), 'networkle-note-card-view'));
            const text = qs(root, '.markdown strong').firstChild;
            if (!(text instanceof Text)) throw new Error('rendered bold text required');
            await document.fonts.ready;
            const range = document.createRange();
            range.setStart(text, 4);
            range.collapse(true);
            const { x, y, height: line } = range.getBoundingClientRect();
            await sendMouse({ type: 'click', position: [Math.round(x), Math.round(y + line / 2)] });
            await waitUntil(
                () => Boolean(root.querySelector('platform-markdown-editor')?.shadowRoot?.querySelector('.cm-focused')),
                'CodeMirror takes focus after the first click and lazy import', { timeout: 5000 },
            );
            const editor = qs<PlatformMarkdownEditor>(root, 'platform-markdown-editor');
            editor.insertTextAtCursor('каталог и ');
            if (width === 1440 && theme === 'light') {
                const save = new KeyboardEvent('keydown', {
                    key: 'ы', code: 'KeyS', ctrlKey: true, bubbles: true, composed: true, cancelable: true,
                });
                editor.dispatchEvent(save);
                expect(save.defaultPrevented).to.equal(true);
                expect(root.querySelector('platform-markdown-editor')).to.equal(editor);
            }
            await waitUntil(() => writes.length > 0, 'debounced write', { timeout: 3000 });
            expect(writes).to.deep.equal([{
                entity_id: existing.entity_id, description: existing.description.replace('Фотоальбом', 'Фотокаталог и альбом'),
            }]);
            await waitUntil(() => root.querySelector('[role=status]')?.textContent?.trim() === 'Сохранено');
            const done = qs<HTMLButtonElement>(root, 'button.pill-btn');
            expect(done.getBoundingClientRect().right).to.be.at.most(width);
            expect(done.getBoundingClientRect().height).to.be.at.least(40);
            expect(document.documentElement.scrollWidth).to.be.at.most(width);
            await executeServerCommand('review-screenshot', {
                path: `/tmp/networkle-inline-${width}-${theme}.png`, x: 0, y: 0, width, height,
            });
            done.click();
            await waitUntil(() => Boolean(root.querySelector('.markdown')?.textContent?.includes('Фотокаталог и альбом')));
            expect(writes.length).to.equal(1);
        });
    }

    for (const width of [320, 1440]) {
        it(`keeps files one tap away while writing at ${width}px`, async () => {
            const height = width === 320 ? 690 : 890;
            await setViewport({ width, height });
            document.documentElement.dataset.theme = width === 320 ? 'light' : 'dark';
            const requests: unknown[] = [];
            const original = platformWs.request;
            platformWs.request = async opts => {
                if (opts.type !== 'networkle/attachments/remove_requested') return original(opts);
                requests.push(opts.payload);
                return { removed: true };
            };
            const root = await openNote([{
                document_id: 'photo', filename: 'Макет фотоальбома — согласованная обложка.pdf', status: 'ready',
                metadata: { content_type: 'application/pdf', file_size: 211024 },
            }, {
                document_id: 'plan', filename: 'Тираж.xlsx', size_bytes: 4096,
            }]);
            expect(root.querySelectorAll('.field-pill-file-ref-open')).to.have.length(2);
            qs<HTMLElement>(root, '.title').click();
            await waitUntil(() => Boolean(root.querySelector('.title-input')));
            const input = qs<HTMLInputElement>(root, 'input[type=file]');
            let picked = 0;
            input.addEventListener('click', event => { event.preventDefault(); picked++; });
            qs<HTMLElement>(root, '.attach-files').click();
            expect(picked).to.equal(1);
            await document.fonts.ready;
            await executeServerCommand('review-screenshot', {
                path: `/tmp/networkle-files-${width}.png`, x: 0, y: 0, width, height,
            });
            for (const selector of ['.header-actions', '.networkle-files', '.field-pill-file-ref-row']) {
                const node = qs<HTMLElement>(root, selector);
                expect(node.scrollWidth, selector).to.be.at.most(node.clientWidth + 1);
            }
            let refreshed = 0;
            root.host.addEventListener('attachments-changed', () => refreshed++);
            qs<HTMLElement>(root, '.field-pill-file-ref-row platform-button').click();
            await waitUntil(() => refreshed === 1);
            expect(requests).to.deep.equal([{ entity_id: existing.entity_id, attachment_id: 'photo' }]);
            expect(root.querySelector('.title-input')).to.exist;
        });
    }

    it('restores a tab draft only in its workspace and drops it after confirmed creation', async () => {
        await setViewport({ width: 390, height: 844 });
        seedNetworkle('ru');
        const openComposer = async (ns: string) => {
            const card = await fixture<HTMLElement>(html`
                <networkle-note-card-view mode="edit" .defaultNamespace=${ns}
                    style="display:block;height:100dvh;padding:var(--space-3);box-sizing:border-box;background:var(--bg-primary)"
                ></networkle-note-card-view>
            `);
            const root = shadow(card);
            await waitUntil(() => Boolean(root.querySelector('platform-markdown-editor')?.shadowRoot?.querySelector('.cm-content')));
            return root;
        };
        const root = await openComposer('draft-proof');
        getPlatformBus().dispatch(platformFileCreateOp.events.SUCCEEDED, {
            result: { file_id: 'unrelated', original_name: 'Other.pdf' },
        });
        await elementUpdated(root.host);
        expect(root.querySelector('.field-pill-file-ref-open')).to.equal(null);
        const title = qs<HTMLTextAreaElement>(root, '.title-input');
        title.value = 'Пробный тираж';
        title.dispatchEvent(new Event('input'));
        qs<PlatformMarkdownEditor>(root, 'platform-markdown-editor').insertTextAtCursor('Разложить образцы по оттенкам.');
        await waitUntil(() => root.querySelector('.editor-footer')?.textContent?.includes('Черновик сохранён') === true);
        root.host.remove();
        const unrelated = await openComposer('other');
        expect(qs<HTMLTextAreaElement>(unrelated, '.title-input').value).to.equal('');
        unrelated.host.remove();
        seedCompanyNamespaceSelection('c-test', 'draft-proof', 'reader');
        const other = await openComposer('draft-proof');
        expect(qs<HTMLTextAreaElement>(other, '.title-input').value).to.equal('');
        other.host.remove();
        seedCompanyNamespaceSelection('c-test', 'draft-proof');
        const restored = await openComposer('draft-proof');
        expect(qs<HTMLTextAreaElement>(restored, '.title-input').value).to.equal('Пробный тираж');
        expect(qs<PlatformMarkdownEditor>(restored, 'platform-markdown-editor').value).to.equal('Разложить образцы по оттенкам.');
        expect(createPayloads).to.have.length(0);
        await executeServerCommand('review-screenshot', {
            path: '/tmp/networkle-draft-restored-390.png', x: 0, y: 0, width: 390, height: 844,
        });
        let published = false;
        restored.host.addEventListener('created', () => { published = true; });
        qs<HTMLButtonElement>(restored, '.pill-btn').click();
        await waitUntil(() => published);
        restored.host.remove();
        const fresh = await openComposer('draft-proof');
        expect(qs<HTMLTextAreaElement>(fresh, '.title-input').value).to.equal('');
        expect(createPayloads).to.have.length(1);
    });

    it('retries just the relationship after a link failure, then unlinks without deleting the WorkItem', async () => {
        await setViewport({ width: 390, height: 844 });
        const original = platformWs.request;
        const links: unknown[] = [];
        const removals: unknown[] = [];
        let release = () => {};
        const slow = new Promise<void>(resolve => { release = resolve; });
        const edge = {
            relationship_id: 'edge-1', source_entity_id: existing.entity_id,
            target_entity_id: 'task-1', relationship_type: 'related_to', namespace: existing.namespace,
        };
        const task = {
            entity_id: 'task-1', work_item_id: 'work-item-1', entity_type: 'task', namespace: existing.namespace,
            name: 'Проверить оттиски перед печатью тиража',
        };
        let creations = 0;
        platformWs.request = async opts => {
            if (opts.type === 'networkle/entities/create_requested') {
                creations++;
                await slow;
                return task;
            }
            if (opts.type === 'networkle/relationships/create_requested') {
                links.push(opts.payload);
                if (links.length === 1) throw new WsTransportError('Сеть недоступна', 'unavailable');
                return edge;
            }
            if (opts.type.endsWith('/remove_requested')) {
                removals.push([opts.type, opts.payload]);
                return {};
            }
            return original(opts);
        };
        const root = await openNote();
        const field = qs<HTMLInputElement>(root, '.task-add-input input');
        field.value = task.name;
        field.dispatchEvent(new Event('input'));
        const enter = () => field.dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter', bubbles: true }));
        enter();
        enter();
        await waitUntil(() => creations === 1 && field.readOnly);
        release();
        await waitUntil(() => Boolean(root.querySelector('.task-retry')));
        expect(field.value).to.equal(task.name);
        field.scrollIntoView({ block: 'center' });
        await executeServerCommand('review-screenshot', {
            path: '/tmp/networkle-task-retry-390.png', x: 0, y: 0, width: 390, height: 844,
        });
        qs<HTMLElement>(root, '.task-submit').click();
        await waitUntil(() => links.length === 2 && !field.value);
        expect(links[0]).to.deep.equal(links[1]);
        expect(creations).to.equal(1);
        Object.assign(root.host, { card: { entity: existing, related_entities: [task], relationships: [edge] } });
        await elementUpdated(root.host);
        await setViewport({ width: 320, height: 680 });
        const title = qs<HTMLElement>(root, '.task-text');
        title.scrollIntoView({ block: 'center' });
        expect(title.clientWidth).to.be.at.least(120);
        expect(title.clientHeight).to.be.lessThan(120);
        expect(qs(root, '.task-row').textContent?.trim()).to.equal(task.name);
        await executeServerCommand('review-screenshot', {
            path: '/tmp/networkle-task-linked-320.png', x: 0, y: 0, width: 320, height: 680,
        });
        const unlink = qs<HTMLElement>(root, '.task-unlink');
        expect(unlink.getAttribute('aria-label')).to.include(task.name);
        unlink.click();
        await waitUntil(() => removals.length > 0);
        expect(removals).to.deep.equal([['networkle/relationships/remove_requested', { relationship_id: 'edge-1' }]]);
    });

    it('serializes subsequent title changes and keeps the editor across entity refreshes', async () => {
        const original = platformWs.request;
        const writes: unknown[] = [];
        let release = () => {};
        const slow = new Promise<void>(resolve => { release = resolve; });
        platformWs.request = async opts => {
            if (opts.type !== 'networkle/entities/update_requested') return original(opts);
            writes.push(opts.payload);
            if (writes.length === 1) await slow;
            return existing;
        };
        const root = await openNote();
        qs<HTMLElement>(root, '.title').click();
        await elementUpdated(root.host);
        const title = qs<HTMLTextAreaElement>(root, '.title-input');
        expect(root.activeElement === title).to.equal(true);
        title.value = 'Тираж';
        title.dispatchEvent(new Event('input'));
        await waitUntil(() => writes.length === 1, 'debounced title write', { timeout: 3000 });
        title.value = 'Тираж согласован';
        title.dispatchEvent(new Event('input'));
        Object.assign(root.host, { note: { ...existing, name: 'Тираж' } });
        await elementUpdated(root.host);
        expect(title.value).to.equal('Тираж согласован');
        expect(writes.length).to.equal(1);
        release();
        await waitUntil(() => writes.length === 2);
        expect(writes).to.deep.equal(['Тираж', 'Тираж согласован'].map(name => ({ entity_id: existing.entity_id, name })));
        title.dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter', metaKey: true, bubbles: true }));
        await waitUntil(() => root.querySelector('.title-input') === null);
    });

    it('flushes on navigation and restores rejected edits for explicit retry', async () => {
        await setViewport({ width: 390, height: 844 });
        let attempts = 0;
        let release = () => {};
        const slow = new Promise<void>(resolve => { release = resolve; });
        const original = platformWs.request;
        platformWs.request = async opts => {
            if (opts.type !== 'networkle/entities/update_requested') return original(opts);
            attempts++;
            if (attempts === 1) {
                await slow;
                throw new WsTransportError('Сервис временно недоступен', 'unavailable');
            }
            return { ...existing, name: 'Первый тираж' };
        };
        const root = await openNote();
        qs<HTMLElement>(root, '.title').dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter' }));
        await elementUpdated(root.host);
        const input = qs<HTMLTextAreaElement>(root, '.title-input');
        input.value = 'Первый тираж';
        input.dispatchEvent(new Event('input'));
        await elementUpdated(root.host);
        expect(window.dispatchEvent(new Event('beforeunload', { cancelable: true }))).to.equal(false);
        root.host.remove();
        await waitUntil(() => attempts === 1);
        const again = await openNote();
        expect(qs<HTMLTextAreaElement>(again, '.title-input').value).to.equal('Первый тираж');
        expect(qs(again, '[role=status]').textContent?.trim()).to.equal('Сохранение…');
        await executeServerCommand('review-screenshot', {
            path: '/tmp/networkle-inline-pending-390.png', x: 0, y: 0, width: 390, height: 844,
        });
        expect(attempts).to.equal(1);
        release();
        await waitUntil(() => Boolean(again.querySelector('.retry-write')));
        expect(qs<HTMLTextAreaElement>(again, '.title-input').value).to.equal('Первый тираж');
        expect(qs(again, '[role=alert]').textContent).to.contain('Сервис временно недоступен');
        await executeServerCommand('review-screenshot', {
            path: '/tmp/networkle-inline-failed-390.png', x: 0, y: 0, width: 390, height: 844,
        });
        qs<HTMLButtonElement>(again, '.retry-write').click();
        await waitUntil(() => attempts === 2 && again.querySelector('[role=status]')?.textContent?.trim() === 'Сохранено');
        expect(again.querySelector('.retry-write')).to.equal(null);
        await executeServerCommand('review-screenshot', {
            path: '/tmp/networkle-inline-recovered-390.png', x: 0, y: 0, width: 390, height: 844,
        });
        expect(window.dispatchEvent(new Event('beforeunload', { cancelable: true }))).to.equal(true);
    });

    for (const { width, height, theme } of notebookViewports) {
        it(`writes and saves a note with the keyboard at ${width} px in ${theme}`, async () => {
            await setViewport({ width, height });
            document.documentElement.dataset.theme = theme;
            seedNetworkle('ru');
            const stage = await fixture<HTMLElement>(html`
                <div style="height:100dvh;box-sizing:border-box;padding:var(--space-3);background:var(--bg-primary);">
                    <networkle-note-page .noteId=${'new'} style="height:100%;"></networkle-note-page>
                </div>
            `);
            seedCompanyNamespaceSelection('c-test', 'agent-brain');
            const page = shadow(qs(stage, 'networkle-note-page'));
            const root = shadow(qs(page, 'networkle-note-card-view'));
            await waitUntil(() => Boolean(root.querySelector('platform-markdown-editor')?.shadowRoot?.querySelector('.cm-content')),
                'writing surface', { timeout: 10000 });
            const title = qs<HTMLTextAreaElement>(root, 'textarea.title-input');
            const lineHeight = parseFloat(getComputedStyle(title).lineHeight);
            const indexing = qs(root, '.note-fields platform-price-chip');
            expect(indexing.getAttribute('action')).to.equal('note_import');
            title.value = 'Встреча в мастерской Ивана\nКак выбрать бумагу для первого тиража';
            title.dispatchEvent(new Event('input', { bubbles: true }));
            await elementUpdated(title);
            expect(title.value).to.equal('Встреча в мастерской Ивана Как выбрать бумагу для первого тиража');
            expect(title.scrollWidth).to.be.at.most(title.clientWidth);
            if (width === 390) expect(title.clientHeight).to.be.greaterThan(2 * lineHeight);
            title.dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter', bubbles: true, cancelable: true }));
            const editor = qs(root, 'platform-markdown-editor');
            const body = qs(shadow(editor), '.cm-content');
            expect(shadow(editor).activeElement).to.equal(body);
            expect(shadow(editor).querySelector('.cm-lineNumbers')).to.equal(null);
            const text = 'Договорились напечатать небольшой тираж. Иван пришлёт образцы бумаги в пятницу.';
            editor.insertTextAtCursor(text);
            await elementUpdated(editor);
            await waitUntil(() => indexing.getAttribute('action') === 'indexing');
            await document.fonts.ready;
            expect(indexing.getBoundingClientRect().right).to.be.at.most(width);
            await executeServerCommand('review-screenshot', {
                path: `/tmp/networkle-compose-${width}-${theme}.png`, x: 0, y: 0, width, height,
            });
            expect(root.querySelector('.note-properties')).to.equal(null);
            for (const type of ['date', 'array']) {
                const field = qs(root, `.note-fields platform-field[type="${type}"]`);
                expect(field.getBoundingClientRect().width).to.be.greaterThan(90);
                expect(field.getBoundingClientRect().right).to.be.at.most(width);
            }
            const submit = qs<HTMLButtonElement>(width > 767 ? root : page, '.pill-btn');
            expect(submit.getBoundingClientRect().right).to.be.at.most(width);
            expect(submit.clientWidth).to.be.at.least(48);
            expect(submit.scrollWidth).to.be.at.most(submit.clientWidth);
            expect(submit.scrollHeight).to.be.at.most(submit.clientHeight);
            expect(stage.scrollWidth).to.be.at.most(width);
            body.dispatchEvent(new KeyboardEvent('keydown', {
                key: 'Enter', ctrlKey: width > 767, metaKey: width < 768, bubbles: true, composed: true, cancelable: true,
            }));
            await waitUntil(() => createPayloads.length > 0, 'save by keyboard');
            expect(createPayloads).to.have.length(1);
            expect(createPayloads[0]?.description).to.equal(text);
        });
    }

    it('пользователь пишет заметку о встрече — рождение уходит обычным созданием сущности графа', async function () {
        this.timeout(15_000);
        const stage = await fixture<TestEl>(html`
            <div style="height:100dvh;box-sizing:border-box;padding:var(--space-4);">
                <networkle-note-card-view
                    style="display:block;height:100%;"
                    mode="edit"
                    defaultNamespace="agent-brain"
                ></networkle-note-card-view>
            </div>
        `);
        seedCompanyNamespaceSelection('c-test', 'agent-brain');

        const view = document.querySelector('networkle-note-card-view');
        if (!(view instanceof HTMLElement) || !view.shadowRoot) throw new Error('note card view required');

        // Форма новой заметки открылась: поле заголовка ждёт слов пользователя
        await waitUntil(() => {
            return view.shadowRoot!.querySelector('textarea.title-input') instanceof HTMLTextAreaElement;
        }, 'create form title input rendered', { timeout: 8000 });

        // Кадр пустой формы до ввода — человек видит чистый лист новой заметки
        await shot(stage, '/tmp/networkle-note-create-empty.png');

        // Пользователь пишет заголовок заметки словами встречи
        const titleInput = view.shadowRoot!.querySelector('textarea.title-input');
        if (!(titleInput instanceof HTMLTextAreaElement)) throw new Error('title input required');
        titleInput.value = 'Met Ivan Petrov: quarterly target pressure is growing';
        titleInput.dispatchEvent(new Event('input', { bubbles: true, composed: true }));

        // И тело заметки в markdown-редактор — суть разговора своими словами
        const editor = view.shadowRoot!.querySelector('platform-markdown-editor');
        if (!(editor instanceof HTMLElement)) throw new Error('markdown editor required');
        await waitUntil(() => editor.shadowRoot?.querySelector('.cm-content') instanceof HTMLElement,
            'editor body rendered', { timeout: 6000 });
        const editorBody = editor.shadowRoot!.querySelector('.cm-content');
        if (!(editorBody instanceof HTMLElement)) throw new Error('editor body required');
        editorBody.textContent = 'He confirmed 430 units as the real internal goal and asked to keep it between us.';
        editorBody.dispatchEvent(new Event('input', { bubbles: true, composed: true }));
        await new Promise((resolve) => setTimeout(resolve, 300));

        // Кадр заполненной формы перед сохранением
        await shot(stage, SHOT);

        // Пользователь сохраняет заметку — кнопка с иконкой save в шапке
        const saveButton = [...view.shadowRoot!.querySelectorAll('button.pill-btn')]
            .find((b) => b instanceof HTMLButtonElement && b.querySelector('platform-icon[name="save"]') !== null);
        if (!(saveButton instanceof HTMLButtonElement)) throw new Error('save button required');
        saveButton.click();

        // Уходит ОБЫЧНАЯ команда создания сущности графа: заметка рождается
        // тем же entities/create, что клиент или сделка — entity_type=note,
        // namespace банка памяти, слова пользователя в name
        await waitUntil(() => createPayloads.length > 0, 'create command emitted', { timeout: 6000 });
        const payload = createPayloads[0];
        if (payload === undefined) throw new Error('create payload required');
        expect(payload.entity_type).to.equal('note');
        expect(payload.namespace).to.equal('agent-brain');
        expect(payload.name).to.equal('Met Ivan Petrov: quarterly target pressure is growing');
        // Тело заметки тоже уходит в граф словами пользователя — память хранит суть
        expect(String(payload.description)).to.include('430 units as the real internal goal');
    });
    it('пользователь ставит дату и метки памяти — они уходят обычными полями сущности графа', async function () {
        this.timeout(15_000);
        // Глазами обычного пользователя: заметка о встрече была вчера — ставлю
        // дату; хочу найти потом по метке — пишу «client-priority». Дата и метки
        // памяти это не memory-only поля: они уезжают в граф теми же note_date
        // и tags, что у любой сущности NetWorkle — временная ось и категоризация
        // бесплатны от единства.
        const stage = await fixture<TestEl>(html`
            <div style="height:100dvh;box-sizing:border-box;padding:var(--space-4);">
                <networkle-note-card-view
                    style="display:block;height:100%;"
                    mode="edit"
                    defaultNamespace="agent-brain"
                ></networkle-note-card-view>
            </div>
        `);
        seedCompanyNamespaceSelection('c-test', 'agent-brain');

        const view = document.querySelector('networkle-note-card-view');
        if (!(view instanceof HTMLElement) || !view.shadowRoot) throw new Error('note card view required');

        // Пользователь пишет заголовок — как в основном тесте рождения
        await waitUntil(() => {
            return view.shadowRoot!.querySelector('textarea.title-input') instanceof HTMLTextAreaElement;
        }, 'create form rendered', { timeout: 8000 });
        const titleInput = view.shadowRoot!.querySelector('textarea.title-input');
        if (!(titleInput instanceof HTMLTextAreaElement)) throw new Error('title input required');
        titleInput.value = 'Follow-up: quarterly target confirmed';
        titleInput.dispatchEvent(new Event('input', { bubbles: true, composed: true }));

        // Пользователь ставит дату памяти — открывает календарь date-поля.
        await waitUntil(() => deepQuery(view.shadowRoot!, '.trigger') instanceof HTMLElement,
            'date trigger rendered', { timeout: 6000 });
        const trigger = deepQuery(view.shadowRoot!, '.trigger');
        if (!(trigger instanceof HTMLElement)) throw new Error('date trigger required');
        trigger.click();
        await waitUntil(() => {
            const popup = deepQuery(view.shadowRoot!, '.dp-portal-popup');
            return popup instanceof HTMLElement && popup.getBoundingClientRect().height > 100;
        }, 'date calendar opened', { timeout: 4000 });

        // Кадр календаря даты памяти в composer — попап живёт в портале
        // document.body поверх формы, снимать надо полным viewport, иначе
        // кроп компонента отрезает раскрытый календарь
        await executeServerCommand('review-screenshot', {
            path: '/tmp/networkle-note-date-calendar.png',
            x: 0,
            y: 0,
            width: 1400,
            height: 950,
        });

        // Пользователь кликает день — вчерашняя встреча
        const dayButtons = [...(deepQuery(view.shadowRoot!, '.dp-portal-popup') as HTMLElement)
            .querySelectorAll('button.day-btn')]
            .filter((b): b is HTMLButtonElement => b instanceof HTMLButtonElement
                && !b.classList.contains('muted'));
        const dayButton = dayButtons[9];
        if (!(dayButton instanceof HTMLButtonElement)) throw new Error('day cell required');
        dayButton.click();
        // выбор применяется — ждём закрытия попапа или смены значения
        await new Promise((resolve) => setTimeout(resolve, 400));

        // Пользователь добавляет метку: печатает слово и жмёт Enter — pill рождается
        await waitUntil(() => deepQuery(view.shadowRoot!, 'tag-input') instanceof HTMLElement,
            'tag input rendered', { timeout: 6000 });
        // input живёт в shadow хоста tag-input — составной селектор границу не пересекает
        const tagHost = deepQuery(view.shadowRoot!, 'tag-input');
        if (!(tagHost instanceof HTMLElement) || !tagHost.shadowRoot) throw new Error('tag input host required');
        const tagInputInner = tagHost.shadowRoot.querySelector('input.tag-input');
        if (!(tagInputInner instanceof HTMLInputElement)) throw new Error('tag input required');
        tagInputInner.value = 'client-priority';
        tagInputInner.dispatchEvent(new Event('input', { bubbles: true, composed: true }));
        tagInputInner.dispatchEvent(new KeyboardEvent('keydown', {
            key: 'Enter', bubbles: true, composed: true,
        }));
        await new Promise((resolve) => setTimeout(resolve, 300));

        // Кадр формы с датой и меткой перед сохранением
        await shot(stage, '/tmp/networkle-note-date-tags.png');

        // Сохранение — обычная команда создания сущности графа
        const saveButton = [...view.shadowRoot!.querySelectorAll('button.pill-btn')]
            .find((b) => b instanceof HTMLButtonElement && b.querySelector('platform-icon[name="save"]') !== null);
        if (!(saveButton instanceof HTMLButtonElement)) throw new Error('save button required');
        saveButton.click();

        // Wire: дата и метки уходят ТЕМИ ЖЕ полями сущности, что у клиента или
        // сделки — note_date и tags в обычном create графа
        await waitUntil(() => createPayloads.length > 0, 'create command emitted', { timeout: 6000 });
        const payload = createPayloads[0];
        if (payload === undefined) throw new Error('create payload required');
        expect(payload.entity_type).to.equal('note');
        expect(typeof payload.note_date).to.equal('string');
        expect(String(payload.note_date)).to.match(/^\d{4}-\d{2}-\d{2}$/);
        expect(payload.tags).to.deep.equal(['client-priority']);
    });

    it('пользователь связывает память с человеком через @mention — ребро графа рождается в момент написания', async function () {
        this.timeout(15_000);
        const stage = await fixture<TestEl>(html`
            <div style="height:100dvh;box-sizing:border-box;padding:var(--space-4);">
                <networkle-note-card-view
                    style="display:block;height:100%;"
                    mode="edit"
                    defaultNamespace="agent-brain"
                ></networkle-note-card-view>
            </div>
        `);
        seedCompanyNamespaceSelection('c-test', 'agent-brain');

        const view = document.querySelector('networkle-note-card-view');
        if (!(view instanceof HTMLElement) || !view.shadowRoot) throw new Error('note card view required');

        await waitUntil(() => {
            return view.shadowRoot!.querySelector('platform-markdown-editor') instanceof HTMLElement;
        }, 'editor rendered', { timeout: 8000 });

        const editor = qs<PlatformMarkdownEditor>(shadow(view), 'platform-markdown-editor');
        await waitUntil(() => Boolean(shadow(editor).querySelector('.cm-content')), 'note editor ready', { timeout: 5000 });
        editor.focusAt(0);
        editor.insertTextAtCursor('Met @ivan');

        // Popover открылся и показал Ивана Петрова человеческим именем —
        // дебаунс 200ms + ответ обычного query графа
        await waitUntil(() => {
            const rows = view.shadowRoot!.querySelectorAll('.mention-row');
            return rows.length > 0 && (view.shadowRoot!.textContent ?? '').includes('Ivan Petrov');
        }, 'mention popover with Ivan rendered', { timeout: 6000 });

        const row = qs<HTMLButtonElement>(shadow(view), '.mention-row');
        await waitUntil(() => {
            const result = row.getBoundingClientRect();
            const line = qs(shadow(editor), '.cm-line').getBoundingClientRect();
            return result.height > 0 && Math.abs(result.top - line.bottom) < 40;
        }, 'suggestions appear next to the typed name');
        expect(row.getAttribute('aria-selected')).to.equal('true');
        await sendKeys({ press: 'ArrowDown' });
        await waitUntil(() => shadow(view).querySelector('.mention-row[aria-selected=true]')?.textContent?.includes('Ivan Petrov'));
        await shot(stage, '/tmp/networkle-note-mention-popover.png');
        await sendKeys({ press: 'Enter' });
        await waitUntil(() => editor.getValue() === 'Met @[Ivan Petrov](person-ivan) ');
        expect(shadow(editor).querySelector('.cm-focused') !== null).to.equal(true);
        editor.insertTextAtCursor('today.');

        // Заголовок — чтобы форма валидно сохранилась
        const titleInput = view.shadowRoot!.querySelector('textarea.title-input');
        if (!(titleInput instanceof HTMLTextAreaElement)) throw new Error('title input required');
        titleInput.value = 'Met Ivan: target confirmed';
        titleInput.dispatchEvent(new Event('input', { bubbles: true, composed: true }));

        // Сохранение — обычная команда создания сущности графа
        const saveButton = [...view.shadowRoot!.querySelectorAll('button.pill-btn')]
            .find((b) => b instanceof HTMLButtonElement && b.querySelector('platform-icon[name="save"]') !== null);
        if (!(saveButton instanceof HTMLButtonElement)) throw new Error('save button required');
        saveButton.click();

        // Wire: ребро память→человек уходит обычным полем mentioned_entity_ids
        // в том же create графа — граф растёт рёбрами при захвате
        await waitUntil(() => createPayloads.length > 0, 'create command emitted', { timeout: 6000 });
        const payload = createPayloads[0];
        if (payload === undefined) throw new Error('create payload required');
        expect(payload.entity_type).to.equal('note');
        expect(payload.mentioned_entity_ids).to.deep.equal(['person-ivan']);
        expect(payload.description).to.equal('Met @[Ivan Petrov](person-ivan) today.');
    });

    it('чтение памяти связанно: mention в тексте заметки — живой чип, ведущий к человеку графа', async function () {
        this.timeout(15_000);
        // Глазами обычного пользователя: перечитываешь заметку — и имя Ивана
        // в ней не мёртвый текст, а живая ссылка. Нажал — и ты в карточке
        // человека со всем, что память знает о нём. Память читается как граф:
        // из воспоминания — в сущность, из сущности — в другое воспоминание.
        // Петля mentions замкнута: захват пишет ребро, чтение ходит по нему.
        const NOTE_WITH_MENTION = {
            entity_id: 'note-mention-1',
            entity_type: 'note',
            namespace: 'agent-brain',
            name: 'Met Ivan: target confirmed',
            description: 'Met @[Ivan Petrov](person-ivan) after the meeting: he confirmed 430 units as the real target.',
            note_date: '2026-01-01',
            tags: [],
        };
        const stage = await fixture<TestEl>(html`
            <div style="height:100dvh;box-sizing:border-box;padding:var(--space-4);max-width:860px;">
                <networkle-note-card-view
                    style="display:block;height:100%;"
                    mode="view"
                    .note=${NOTE_WITH_MENTION}
                ></networkle-note-card-view>
            </div>
        `);
        seedCompanyNamespaceSelection('c-test', 'agent-brain');

        const view = document.querySelector('networkle-note-card-view');
        if (!(view instanceof HTMLElement) || !view.shadowRoot) throw new Error('note card view required');

        // Имя Ивана в тексте — живой чип, а не буквы: память знает, о ком она
        await waitUntil(() => {
            const chip = view.shadowRoot!.querySelector('.mention-chip');
            return chip instanceof HTMLElement && (chip.textContent ?? '').includes('Ivan Petrov');
        }, 'mention chip rendered in view', { timeout: 8000 });

        // Кадр чтения: связанная память — чип человека внутри текста заметки
        await shot(stage, '/tmp/networkle-note-view-mention.png');

        // Пользователь жмёт чип — уходит событие открытия сущности графа:
        // из воспоминания прямо в карточку человека
        const openEvents: Array<Record<string, unknown>> = [];
        view.addEventListener('entity-open', (e) => {
            openEvents.push((e as CustomEvent).detail as Record<string, unknown>);
        });
        const chip = view.shadowRoot!.querySelector('.mention-chip');
        if (!(chip instanceof HTMLElement)) throw new Error('mention chip required');
        chip.click();

        await waitUntil(() => openEvents.length > 0, 'entity open emitted', { timeout: 4000 });
        const detail = openEvents[0];
        if (detail === undefined) throw new Error('open detail required');
        expect(detail.entityId).to.equal('person-ivan');
    });

    it('AI-рефлексия заметки: память рассказывает себя человеческим языком и ссылается на граф', async function () {
        this.timeout(15_000);
        // Глазами обычного пользователя: открываешь заметку, а система уже
        // прочитала её за тебя — короткая сводка человеческим языком: что
        // главное в этой памяти. Имена в сводке живые — нажал, и ты в карточке
        // человека. Рефлексия хранится не в боковом memory-хранилище, а в
        // ОБЫЧНЫХ атрибутах сущности графа: ai_summary, ai_summary_entities —
        // те же attributes, что несут любое поле клиента или сделки.
        const NOTE_WITH_SUMMARY = {
            entity_id: 'note-summary-1',
            entity_type: 'note',
            namespace: 'agent-brain',
            name: 'Met Ivan: target confirmed',
            description: 'Met @[Ivan Petrov](person-ivan) after the meeting: he confirmed 430 units as the real target.',
            note_date: '2026-01-01',
            tags: [],
            attributes: {
                ai_summary: 'Ivan confirmed the real quarterly target of 430 units. Pressure on him is growing — a follow-up meeting matters.',
                ai_summary_generated_at: '2026-01-01T12:00:00Z',
                ai_summary_entities: ['Ivan Petrov'],
            },
        };
        const stage = await fixture<TestEl>(html`
            <div style="height:100dvh;box-sizing:border-box;padding:var(--space-4);max-width:860px;">
                <networkle-note-card-view
                    style="display:block;height:100%;"
                    mode="view"
                    .note=${NOTE_WITH_SUMMARY}
                ></networkle-note-card-view>
            </div>
        `);
        seedCompanyNamespaceSelection('c-test', 'agent-brain');

        const view = document.querySelector('networkle-note-card-view');
        if (!(view instanceof HTMLElement) || !view.shadowRoot) throw new Error('note card view required');

        // Сводка читается человеческим языком из атрибутов сущности
        await waitUntil(() => {
            const panel = view.shadowRoot!.querySelector('.summary-card');
            return panel instanceof HTMLElement && (panel.textContent ?? '').includes('430 units');
        }, 'ai summary rendered from entity attributes', { timeout: 8000 });

        const panel = view.shadowRoot!.querySelector('.summary-card');
        if (!(panel instanceof HTMLElement)) throw new Error('summary panel required');
        // Честный штамп времени — память не притворяется свежей
        expect(panel.textContent ?? '').to.include('Generated');

        // Кнопка пересборки живая: пользователь просит рефлексию заново —
        // уходит событие refresh-summary родителю (анализ сам покрыт wire'ом
        // networkle/notes/analyze в daily-notes спеке — та же команда)
        const refreshEvents: number[] = [];
        view.addEventListener('refresh-summary', () => refreshEvents.push(1));
        const refreshBtn = panel.querySelector('button.round-btn');
        if (!(refreshBtn instanceof HTMLButtonElement)) throw new Error('refresh button required');
        expect(refreshBtn.disabled).to.equal(false);
        refreshBtn.click();
        expect(refreshEvents.length).to.equal(1);

        // Кадр рефлексии: память рассказывает себя
        await shot(stage, '/tmp/networkle-note-ai-summary.png');
    });

    it('забывание: пользователь стирает память — обычным удалением сущности графа, с человеческим подтверждением', async function () {
        this.timeout(15_000);
        // Глазами обычного пользователя: воспоминание устарело или было записано
        // ошибочно — память должна уметь забывать. Жмёшь корзину, система
        // спрашивает по-человечески, показывая ЧТО именно будет забыто (имя
        // заметки, её тип), — и только после явного «Delete» память стирается.
        // На wire: та же команда networkle/entities/remove_requested, которой удаляют
        // клиента или сделку, — забывание не memory-only операция, а обычное
        // удаление сущности графа. Плюс подтверждение деструктивное по дизайну:
        // кнопка btn-danger — забывание необратимо, и интерфейс честно краснеет.
        const removePayloads: Array<Record<string, unknown>> = [];
        const baseRequest = platformWs.request;
        platformWs.request = ((opts: { type: string; payload?: unknown }) => {
            if (opts.type === 'networkle/entities/remove_requested') {
                removePayloads.push((opts.payload ?? {}) as Record<string, unknown>);
                return Promise.resolve({ entity_id: 'note-forget-1', deleted: true });
            }
            if (opts.type === 'networkle/entities/item_requested') {
                return Promise.resolve({
                    entity_id: 'note-forget-1',
                    entity_type: 'note',
                    namespace: 'agent-brain',
                    name: 'Outdated note: old pricing from the spring meeting',
                });
            }
            return baseRequest(opts as never);
        }) as typeof platformWs.request;

        try {
            seedCompanyNamespaceSelection('c-test', 'agent-brain');
            const stack = await fixture<TestEl>(html`<platform-modal-stack></platform-modal-stack>`);
            getPlatformBus().dispatch(CoreEvents.UI_MODAL_OPEN, {
                kind: 'networkle.entity_delete',
                props: { entityId: 'note-forget-1', redirectRoute: 'notes', skipEnterMotion: true },
            });
            await elementUpdated(stack);
            await waitUntil(() => !!document.querySelector('networkle-entity-delete-modal'), 'delete modal opened');
            const modal = document.querySelector('networkle-entity-delete-modal');
            if (!(modal instanceof HTMLElement) || !modal.shadowRoot) throw new Error('delete modal required');

            // Система показывает ЧТО будет забыто — человеческое имя заметки,
            // а не голый идентификатор: решение осознанное
            await waitUntil(() => {
                return (modal.shadowRoot!.textContent ?? '').includes('Outdated note');
            }, 'entity human name in confirmation', { timeout: 8000 });

            const bodyText = modal.shadowRoot!.textContent ?? '';
            expect(bodyText).to.include('note');

            // Кадр забывания: деструктивное подтверждение с человеческим контекстом
            await executeServerCommand('review-screenshot', {
                path: '/tmp/networkle-memory-forget-confirm.png',
                x: 0,
                y: 0,
                width: 1200,
                height: 800,
            });

            // Пользователь подтверждает — память стирается обычной командой графа
            const confirmBtn = modal.shadowRoot!.querySelector('button.btn-danger');
            if (!(confirmBtn instanceof HTMLButtonElement)) throw new Error('danger confirm required');
            expect(confirmBtn.disabled).to.equal(false);
            confirmBtn.click();

            await waitUntil(() => removePayloads.length > 0, 'remove wire sent', { timeout: 4000 });
            const wire = removePayloads[0];
            if (wire === undefined) throw new Error('remove payload required');
            expect(wire.entity_id).to.equal('note-forget-1');
            await waitUntil(() => !modal.isConnected, 'confirmation closed after deletion');
        } finally {
            platformWs.request = baseRequest;
        }
    });

    it('исправление памяти: пользователь правит воспоминание — обычным update сущности графа', async function () {
        this.timeout(15_000);
        // Глазами обычного пользователя: перечитал заметку — и понял, что число
        // записано неверно. Память, которую нельзя исправить, — не память, а
        // приговор. Открываешь на редактирование, правишь слова, сохраняешь.
        // На wire: та же команда networkle/entities/update_requested, которой правят
        // телефон клиента или сумму сделки — entity_id заметки и новые слова.
        // Исправление памяти не memory-only операция, а обычный update графа.
        const updatePayloads: Array<Record<string, unknown>> = [];
        const realReq = platformWs.request;
        const baseRequest = platformWs.request;
        platformWs.request = ((opts: { type: string; payload?: unknown }) => {
            if (opts.type === 'networkle/entities/update_requested') {
                updatePayloads.push((opts.payload ?? {}) as Record<string, unknown>);
                return Promise.resolve({ entity_id: 'note-edit-1' });
            }
            return baseRequest(opts as never);
        }) as typeof platformWs.request;

        try {
            const EXISTING = {
                entity_id: 'note-edit-1',
                entity_type: 'note',
                namespace: 'agent-brain',
                name: 'Met Ivan: target confirmed',
                description: 'He confirmed 430 units.',
                note_date: '2026-01-01',
                tags: [],
            };
            const stage = await fixture<TestEl>(html`
                <div style="height:100dvh;box-sizing:border-box;padding:var(--space-4);max-width:860px;">
                    <networkle-note-card-view
                        style="display:block;height:100%;"
                        mode="edit"
                        .note=${EXISTING}
                    ></networkle-note-card-view>
                </div>
            `);
            seedCompanyNamespaceSelection('c-test', 'agent-brain');

            const view = document.querySelector('networkle-note-card-view');
            if (!(view instanceof HTMLElement) || !view.shadowRoot) throw new Error('note card view required');

            // Форма открылась с УЖЕ записанными словами памяти — правим, не переписывая с нуля
            const editor = view.shadowRoot!.querySelector('platform-markdown-editor');
            if (!(editor instanceof HTMLElement)) throw new Error('markdown editor required');
            await waitUntil(() => editor.shadowRoot?.querySelector('.cm-content') instanceof HTMLElement,
                'editor body rendered', { timeout: 6000 });

            // Пользователь исправляет число — переписывает тело своими словами
            const editorBody = editor.shadowRoot!.querySelector('.cm-content');
            if (!(editorBody instanceof HTMLElement)) throw new Error('editor body required');
            editorBody.textContent = 'He confirmed 530 units, not 430 — corrected after checking the document.';
            editorBody.dispatchEvent(new Event('input', { bubbles: true, composed: true }));
            await new Promise((resolve) => setTimeout(resolve, 300));

            // Кадр правки: память в момент исправления
            await shot(stage, '/tmp/networkle-note-edit-correction.png');

            // Сохраняем — той же кнопкой save
            const saveButton = [...view.shadowRoot!.querySelectorAll('button.pill-btn')]
                .find((b) => b instanceof HTMLButtonElement && b.querySelector('platform-icon[name="save"]') !== null);
            if (!(saveButton instanceof HTMLButtonElement)) throw new Error('save button required');
            saveButton.click();

            // Wire: обычный update графа — entity_id заметки и исправленные слова
            await waitUntil(() => updatePayloads.length > 0, 'update command emitted', { timeout: 6000 });
            const payload = updatePayloads[0];
            if (payload === undefined) throw new Error('update payload required');
            expect(payload.entity_id).to.equal('note-edit-1');
            expect(String(payload.description)).to.include('530 units');
            // Никакого entity_type/namespace в update — сущность уже есть, правится содержимое
        } finally {
            platformWs.request = realReq;
        }
    });




    it('сбой сохранения честен: слова пользователя не теряются, система говорит о проблеме', async function () {
        this.timeout(15_000);
        // Глазами обычного пользователя: написал заметку, сохранил — а сеть
        // отвалилась. Если слова пропали — доверие мертво. Форма показывает
        // сообщение о сбое (composer берёт message FAILED-исхода транспорта),
        // а написанное остаётся в полях — можно сохранить ещё раз.
        const realReq = platformWs.request;
        const baseRequest = platformWs.request;
        platformWs.request = ((opts: { type: string }) => {
            if (opts.type === 'networkle/entities/create_requested') {
                return new Promise((_res, reject) => {
                    setTimeout(() => reject(new WsTransportError('Could not save the note', 'unavailable')), 300);
                });
            }
            return baseRequest(opts as never);
        }) as typeof platformWs.request;
        try {
            const stage = await fixture<TestEl>(html`
                <div style="height:100dvh;box-sizing:border-box;padding:var(--space-4);max-width:860px;">
                    <networkle-note-card-view style="display:block;height:100%;" mode="edit"
                        .note=${null} defaultNamespace="agent-brain"></networkle-note-card-view>
                </div>`);
            seedCompanyNamespaceSelection('c-test', 'agent-brain');
            const view = document.querySelector('networkle-note-card-view');
            if (!(view instanceof HTMLElement) || !view.shadowRoot) throw new Error('view required');
            await waitUntil(() => view.shadowRoot!.querySelector('textarea.title-input') instanceof HTMLTextAreaElement,
                'title ready', { timeout: 6000 });
            const titleInput = view.shadowRoot!.querySelector('textarea.title-input');
            if (!(titleInput instanceof HTMLTextAreaElement)) throw new Error('title required');
            titleInput.value = 'Met Ivan: fragile but important';
            titleInput.dispatchEvent(new Event('input', { bubbles: true, composed: true }));
            const saveButton = [...view.shadowRoot!.querySelectorAll('button.pill-btn')]
                .find((b) => b instanceof HTMLButtonElement && b.querySelector('platform-icon[name="save"]') !== null);
            if (!(saveButton instanceof HTMLButtonElement)) throw new Error('save required');
            saveButton.click();
            await waitUntil(() => {
                return (view.shadowRoot!.textContent ?? '').includes('Could not save the note');
            }, 'honest failure message', { timeout: 9000 });
            expect(titleInput.value).to.equal('Met Ivan: fragile but important');
            await shot(stage, '/tmp/networkle-note-save-failure.png');
        } finally {
            platformWs.request = realReq;
        }
    });

    it('восстановление после сбоя: сеть ожила — второй клик сохраняет память без потери слов', async function () {
        this.timeout(15_000);
        // Глазами обычного пользователя: сохранил — сбой — но слова на месте.
        // Что дальше? Жмёшь ещё раз — и на этот раз память рождается. Дуга
        // восстановления замкнута: сбой не тупик, а пауза. Mock честно
        // эмулирует ожившую сеть: первый вызов рвётся, второй проходит.
        let createAttempts = 0;
        const createPayloads: Array<Record<string, unknown>> = [];
        const realReq = platformWs.request;
        const baseRequest = platformWs.request;
        platformWs.request = ((opts: { type: string; payload?: unknown }) => {
            if (opts.type === 'networkle/entities/create_requested') {
                createAttempts += 1;
                createPayloads.push((opts.payload ?? {}) as Record<string, unknown>);
                if (createAttempts === 1) {
                    return new Promise((_res, reject) => {
                        setTimeout(() => reject(new WsTransportError('Could not save the note', 'unavailable')), 200);
                    });
                }
                return Promise.resolve({
                    entity_id: 'note-retry-1',
                    entity_type: 'note',
                    namespace: 'agent-brain',
                    name: ((opts.payload ?? {}) as Record<string, unknown>).name,
                });
            }
            return baseRequest(opts as never);
        }) as typeof platformWs.request;
        try {
            const stage = await fixture<TestEl>(html`
                <div style="height:100dvh;box-sizing:border-box;padding:var(--space-4);max-width:860px;">
                    <networkle-note-card-view style="display:block;height:100%;" mode="edit"
                        .note=${null} defaultNamespace="agent-brain"></networkle-note-card-view>
                </div>`);
            seedCompanyNamespaceSelection('c-test', 'agent-brain');
            const view = document.querySelector('networkle-note-card-view');
            if (!(view instanceof HTMLElement) || !view.shadowRoot) throw new Error('view required');
            await waitUntil(() => view.shadowRoot!.querySelector('textarea.title-input') instanceof HTMLTextAreaElement,
                'title ready', { timeout: 6000 });
            const titleInput = view.shadowRoot!.querySelector('textarea.title-input');
            if (!(titleInput instanceof HTMLTextAreaElement)) throw new Error('title required');
            titleInput.value = 'Met Ivan: fragile but important';
            titleInput.dispatchEvent(new Event('input', { bubbles: true, composed: true }));
            const saveButton = () => [...view.shadowRoot!.querySelectorAll('button.pill-btn')]
                .find((b) => b instanceof HTMLButtonElement && b.querySelector('platform-icon[name="save"]') !== null);

            // Первый клик — сеть мертва, честный баннер
            const first = saveButton();
            if (!(first instanceof HTMLButtonElement)) throw new Error('save required');
            first.click();
            await waitUntil(() => {
                return (view.shadowRoot!.textContent ?? '').includes('Could not save the note');
            }, 'failure visible', { timeout: 9000 });

            // Сеть ожила — пользователь жмёт ещё раз, ничего не переписывая
            const second = saveButton();
            if (!(second instanceof HTMLButtonElement)) throw new Error('save required');
            second.click();
            await waitUntil(() => createAttempts >= 2, 'retry attempted', { timeout: 6000 });

            // Второй уходящий wire несёт ТЕ ЖЕ слова — ничего не потеряно между кликами
            const retryPayload = createPayloads[1];
            if (retryPayload === undefined) throw new Error('retry payload required');
            expect(retryPayload.name).to.equal('Met Ivan: fragile but important');
            expect(retryPayload.entity_type).to.equal('note');
            expect(retryPayload.namespace).to.equal('agent-brain');

            // Кадр восстановления: память спасена вторым кликом
            await shot(stage, '/tmp/networkle-note-retry-success.png');
        } finally {
            platformWs.request = realReq;
        }
    });


});
