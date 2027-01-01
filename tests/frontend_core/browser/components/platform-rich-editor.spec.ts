/**
 * platform-rich-editor — блочный редактор: ввод, слои, меню блока, таблицы.
 */

import { fixture, html, expect, oneEvent, elementUpdated, aTimeout, waitUntil } from '../helpers/render.js';
import { resetPlatformState, bootstrapTestBus } from '../helpers/reset.js';
import '@platform/lib/components/platform-rich-editor.js';
import { StyleCache } from '@platform/lib/utils/style-cache.js';
import {ensureTokensLoaded, q, qs, qsa, shadow, type TestEl} from '../helpers/dom.js';

/** ProseMirror и CodeMirror загружаются динамически при первом открытии. */
async function waitForEditor(el: TestEl) {
    await waitUntil(() => el._view !== null || el._error !== '', 'Editor runtime loaded', { timeout: 15_000 });
    expect(el._error, 'Editor initialization').to.equal('');
    await elementUpdated(el);
}

function docWithText(text: string) {
    return {
        type: 'doc',
        content: [{ type: 'paragraph', content: [{ type: 'text', text }] }],
    };
}

async function mountEditor(props: any = {}) {
    const el = await fixture<TestEl>(html`
        <platform-rich-editor
            .value=${(props as TestEl).value ?? { type: 'doc', content: [{ type: 'paragraph' }] }}
            ?readonly=${props.readonly === true}
            .mentionProvider=${props.mentionProvider ?? null}
            .markdownParser=${props.markdownParser ?? null}
            placeholder=${props.placeholder ?? ''}
        ></platform-rich-editor>
    `);
    await waitForEditor(el);
    return el;
}

/** Поставить курсор в первую ячейку таблицы документа. */
function selectFirstTableCell(el: any) {
    const { state } = el._view;
    let cellPos = -1;
    state.doc.descendants((node: any, pos: any) => {
        if (cellPos !== -1) return false;
        if (node.type.name === 'table_header' || node.type.name === 'table_cell') {
            cellPos = pos;
            return false;
        }
        return true;
    });
    if (cellPos === -1) {
        throw new Error('в документе нет таблицы');
    }
    const selection = el._pm.TextSelection.create(state.doc, cellPos + 2);
    el._view.dispatch(state.tr.setSelection(selection));
}

function countTableRows(doc: any) {
    return JSON.stringify(doc).split('"table_row"').length - 1;
}

/**
 * Монтирование внутри shadow root — как на странице сервиса: глобальный
 * `prosemirror.css` туда не достаёт, компонент подключает его сам. Токен полосы
 * кнопок в приложении приходит из `tokens.css`, здесь его задаёт host.
 */
async function mountEditorInShadowRoot(props: any = {}) {
    const host = await fixture<TestEl>(html`<div></div>`);
    host.style.setProperty('--wiki-block-gutter', '4rem');
    const root = host.attachShadow({ mode: 'open' });
    const el = (document.createElement('platform-rich-editor') as TestEl);
    (el as TestEl).value = (props as TestEl).value ?? { type: 'doc', content: [{ type: 'paragraph' }] };
    root.appendChild(el);
    await waitForEditor(el);
    return { root, el };
}

/** Поставить курсор в конец документа и вернуть состояние. */
function focusEnd(el: any) {
    const { state } = el._view;
    const selection = el._pm.TextSelection.create(state.doc, state.doc.content.size - 1);
    el._view.dispatch(state.tr.setSelection(selection));
}

describe('platform-rich-editor', () => {
    before(async () => {
        const sheet = await StyleCache.load('/static/core/assets/css/prosemirror.css');
        document.adoptedStyleSheets = [...document.adoptedStyleSheets, sheet];
    });

    beforeEach(() => {
        resetPlatformState();
        bootstrapTestBus();
    });

    it('exposes the initial outline as soon as the editor is ready', async function () {
        // На холодном старте дождаться загрузки обоих редакторов в пределах waitForEditor.
        this.timeout(16_000);
        const titles: string[] = [];
        const value = { type: 'doc', content: [
            { type: 'heading', attrs: { level: 2 }, content: [{ type: 'text', text: 'Сводка' }] },
        ] };
        const el = await fixture<TestEl>(html`
            <platform-rich-editor .value=${value}
                @editor-ready=${(event: Event) => titles.push((event.target as TestEl).getOutline()[0].text)}>
            </platform-rich-editor>
        `);
        await waitForEditor(el);
        expect(titles).to.deep.equal(['Сводка']);
    });

    it('сохраняет пробелы и переносит длинную ссылку в узкой колонке', async () => {
        const text = 'Адрес    https://example.org/' + 'a'.repeat(140);
        const el = await mountEditor({ value: docWithText(text) });
        const editor = qs(el, '.pm-editor');
        editor.style.width = '280px';
        const paragraph = qs(editor, 'p');
        expect(getComputedStyle(paragraph).whiteSpace).to.equal('pre-wrap');
        expect(paragraph.textContent).to.equal(text);
        expect(paragraph.clientWidth).to.be.greaterThan(0);
        expect(paragraph.scrollWidth).to.be.at.most(paragraph.clientWidth);
    });

    it('поднимает редактор и показывает документ', async () => {
        const el = await mountEditor({ value: docWithText('Привет') });

        expect(el._view).to.not.equal(null);
        expect(qs(el, '.pm-editor').textContent).to.contain('Привет');
    });

    it('правка документа эмитит change с новым содержимым', async () => {
        const el = await mountEditor({ value: docWithText('Текст') });

        const changed = oneEvent(el, 'change');
        const { state } = el._view;
        el._view.dispatch(state.tr.insertText('!', state.doc.content.size - 1));
        const event = await changed;

        expect(JSON.stringify((event as CustomEvent).detail.content)).to.contain('Текст!');
    });

    it('внешнее значение заменяет содержимое', async () => {
        const el = await mountEditor({ value: docWithText('Старое') });

        (el as TestEl).value = docWithText('Новое содержимое');
        await elementUpdated(el);

        expect(qs(el!, '.pm-editor').textContent).to.contain('Новое содержимое');
    });

    it('перерисовка хозяина с тем же значением не стирает правку', async () => {
        // Хозяин связывает `.value` со своим состоянием и перерисовывается по
        // своим причинам (индикатор сохранения, оглавление). Отданное редактором
        // значение обратно применять нельзя: `updated()` асинхронный, и к его
        // вызову правка уже в документе.
        const el = await mountEditor({ value: docWithText('Текст') });
        const changed = oneEvent(el, 'change');
        const { state } = el._view;
        el._view.dispatch(state.tr.insertText('!', state.doc.content.size - 1));
        const event = await changed;

        (el as TestEl).value = (event as CustomEvent).detail.content;
        await elementUpdated(el);

        expect(qs(el!, '.pm-editor').textContent).to.contain('Текст!');
    });

    it('устаревшее значение хозяина всё ещё применяется как внешняя правка', async () => {
        const el = await mountEditor({ value: docWithText('Текст') });
        const { state } = el._view;
        el._view.dispatch(state.tr.insertText('!', state.doc.content.size - 1));
        await elementUpdated(el);

        // Другой объект — это осознанная замена содержимого (загрузка, импорт,
        // восстановление версии), и она должна дойти до документа.
        (el as TestEl).value = docWithText('Совсем другое');
        await elementUpdated(el);

        expect(qs(el!, '.pm-editor').textContent).to.equal('Совсем другое');
    });

    it('в режиме чтения редактор не редактируется', async () => {
        const el = await mountEditor({ value: docWithText('Только чтение'), readonly: true });

        expect(el._view.editable).to.be.false;
    });

    it('выделение открывает панель форматирования с якорем по выделению', async () => {
        const el = await mountEditor({ value: docWithText('Выделенный текст') });

        const { state } = el._view;
        const selection = el._pm.TextSelection.create(state.doc, 1, 10);
        el._view.dispatch(state.tr.setSelection(selection));
        await elementUpdated(el);

        expect(q(el!, '.pm-bubble')).to.exist;
        expect(el._bubbleAnchor).to.not.equal(null);
        expect(el._bubbleAnchor.width).to.be.greaterThan(0);
    });

    it('смена режима с выделением не планирует повторную отрисовку панели', async () => {
        const el = await mountEditor({ value: docWithText('Выделение') });
        const { state } = el._view;
        el._view.dispatch(state.tr.setSelection(el._pm.TextSelection.create(state.doc, 1, 5)));
        await elementUpdated(el);
        el.readonly = true;
        expect(await el.updateComplete).to.equal(true);
        expect(el._view.editable).to.equal(false);
        expect(el._bubble).to.equal(null);
        el.readonly = false;
        expect(await el.updateComplete).to.equal(true);
        expect(el._view.editable).to.equal(true);
        expect(el._bubble).to.exist;
    });

    it('панель форматирования переключает начертание', async () => {
        const el = await mountEditor({ value: docWithText('Жирный') });
        const { state } = el._view;
        el._view.dispatch(state.tr.setSelection(el._pm.TextSelection.create(state.doc, 1, 7)));
        await elementUpdated(el);

        qs(el!, '.pm-bubble-btn').click();
        await elementUpdated(el);

        expect(JSON.stringify((el as TestEl).value)).to.contain('strong');
    });

    it('снятие выделения убирает панель', async () => {
        const el = await mountEditor({ value: docWithText('Текст') });
        const { state } = el._view;
        el._view.dispatch(state.tr.setSelection(el._pm.TextSelection.create(state.doc, 1, 5)));
        await elementUpdated(el);
        expect(qs(el!, '.pm-bubble')).to.exist;

        el._view.dispatch(el._view.state.tr.setSelection(
            el._pm.TextSelection.create(el._view.state.doc, 1),
        ));
        await elementUpdated(el);

        expect(q(el!, '.pm-bubble')).to.be.null;
    });

    it('меню команд открывается по слэшу и позиционируется', async () => {
        const el = await mountEditor();
        focusEnd(el);

        el._slashOpen = true;
        el._slashAnchor = el._selectionAnchor(el._view.state);
        await elementUpdated(el);

        expect(q(el!, '.pm-slash')).to.exist;
        expect(el._slashAnchor).to.not.equal(null);
    });

    it('команда из меню превращает блок в заголовок', async () => {
        const el = await mountEditor({ value: docWithText('Заголовок раздела') });
        focusEnd(el);
        el._slashOpen = true;
        await elementUpdated(el);

        qs(el!, '[data-slash-command="heading_1"]').click();
        await elementUpdated(el);

        expect((el as TestEl).value.content[0].type).to.equal('heading');
        expect(q(el!, '.pm-slash')).to.be.null;
    });

    it('меню команд фильтруется по набранному тексту', async () => {
        const el = await mountEditor();
        el._slashOpen = true;
        el._slashQuery = 'table';
        await elementUpdated(el);

        const commands = Array.from(qsa(el!, '[data-slash-command]'))
            .map((node) => (node as TestEl).dataset.slashCommand);
        expect(commands).to.deep.equal(['table']);
    });

    it('меню упоминаний показывает результаты провайдера', async () => {
        const el = await mountEditor({
            mentionProvider: async () => [
                { id: 'u1', kind: 'user', label: 'Иван Петров' },
                { id: 'p1', kind: 'wiki_page', label: 'Онбординг' },
            ],
        });

        el._mentionOpen = true;
        await el._loadMentions('');
        await elementUpdated(el);

        const items = Array.from(qsa(el!, '[data-mention-id]'));
        expect(items.length).to.equal(2);
        expect(items[0]!.textContent).to.contain('Иван Петров');
    });

    it('выбор упоминания вставляет узел в документ', async () => {
        const el = await mountEditor({
            value: docWithText('Спросить у '),
            mentionProvider: async () => [{ id: 'u1', kind: 'user', label: 'Иван Петров' }],
        });
        focusEnd(el);
        el._mentionOpen = true;
        await el._loadMentions('');
        await elementUpdated(el);

        qs(el!, '[data-mention-id="u1"]').click();
        await elementUpdated(el);

        expect(JSON.stringify((el as TestEl).value)).to.contain('mention');
        expect(el._mentionOpen).to.be.false;
    });

    it('поздний ответ провайдера упоминаний не затирает актуальный', async () => {
        let call = 0;
        const el = await mountEditor({
            mentionProvider: async (query: any) => {
                call += 1;
                if (call === 1) {
                    await aTimeout(80);
                    return [{ id: 'stale', kind: 'user', label: 'Устаревший' }];
                }
                return [{ id: 'fresh', kind: 'user', label: `Актуальный ${query}` }];
            },
        });
        el._mentionOpen = true;

        const slow = el._loadMentions('и');
        const fast = el._loadMentions('ив');
        await Promise.all([slow, fast]);
        await elementUpdated(el);

        expect(el._mentionItems.map((item: any) => item.id)).to.deep.equal(['fresh']);
    });

    it('подсказка показывается на пустом документе и уходит после ввода', async () => {
        const el = await mountEditor({ placeholder: 'Нажмите / для команд' });

        const paragraph = qs(el!, '.pm-editor p');
        expect(paragraph.classList.contains('is-empty')).to.be.true;
        expect((paragraph as TestEl).dataset.placeholder).to.equal('Нажмите / для команд');

        const { state } = el._view;
        el._view.dispatch(state.tr.insertText('Текст', 1));
        await elementUpdated(el);

        expect(qs(el!, '.pm-editor p').classList.contains('is-empty')).to.be.false;
    });

    it('подсказка переходит на пустой абзац под курсором', async () => {
        const el = await mountEditor({
            value: {
                type: 'doc',
                content: [
                    { type: 'paragraph', content: [{ type: 'text', text: 'Первый' }] },
                    { type: 'paragraph' },
                ],
            },
            placeholder: 'Нажмите / для команд',
        });
        const paragraphs = () => Array.from(qsa(el!, '.pm-editor p'));
        expect(paragraphs().some((node) => node.classList.contains('is-empty'))).to.be.false;

        focusEnd(el);
        await elementUpdated(el);

        expect(paragraphs()[1]!.classList.contains('is-empty')).to.be.true;
    });

    it('кнопки блока встают у строки с курсором без наведения мышью', async () => {
        const el = await mountEditor({ value: docWithText('Строка') });

        focusEnd(el);
        await elementUpdated(el);

        expect(el._handleBlockPos).to.equal(0);
        expect(el._handleTop).to.be.at.least(0);
        expect(qs(el!, '.pm-block-add-btn')).to.exist;
    });

    it('кнопки блока стоят слева от колонки текста, а не поверх строки', async () => {
        const { el } = await mountEditorInShadowRoot({ value: docWithText('Строка текста') });
        el._handleTop = 0;
        el._handleBlockPos = 0;
        await elementUpdated(el);

        const handle = qs(el!, '.pm-block-handle').getBoundingClientRect();
        const editor = qs(el!, '.pm-editor').getBoundingClientRect();
        expect(handle.width).to.be.greaterThan(0);
        expect(Math.round(handle.right)).to.be.at.most(Math.round(editor.left));
    });

    it('вставка markdown берёт документ у переданного разборщика', async () => {
        // Диалект markdown разбирает сервер; редактор получает только функцию.
        const parsed = {
            type: 'doc',
            content: [
                { type: 'heading', attrs: { level: 2 }, content: [{ type: 'text', text: 'Раздел' }] },
                { type: 'paragraph', content: [{ type: 'text', text: 'Абзац' }] },
            ],
        };
        const calls: any[] = [];
        const el = await mountEditor({
            markdownParser: async (markdown: any) => {
                calls.push(markdown);
                return parsed;
            },
        });

        await el.insertMarkdown('## Раздел\n\nАбзац');
        await elementUpdated(el);

        expect(calls).to.deep.equal(['## Раздел\n\nАбзац']);
        const types = (el as TestEl).value.content.map((node: any) => node.type);
        expect(types).to.include('heading');
        expect(qs(el!, '.pm-editor').textContent).to.contain('Раздел');
    });

    it('без разборщика вставка markdown это ошибка, а не тихий пропуск', async () => {
        const el = await mountEditor();

        let failed = false;
        try {
            await el.insertMarkdown('# Заголовок');
        } catch (error) {
            failed = true;
        }
        expect(failed).to.be.true;
    });

    it('брошенный .md файл уходит наверх событием', async () => {
        const el = await mountEditor({ value: docWithText('Текст') });
        const file = new File(['# Из файла'], 'note.md', { type: 'text/markdown' });
        const transfer = new DataTransfer();
        transfer.items.add(file);

        const dropped = oneEvent(el, 'markdown-file-drop');
        qs(el!, '.pm-editor').dispatchEvent(
            new DragEvent('drop', { bubbles: true, cancelable: true, dataTransfer: transfer }),
        );
        const event = await dropped;

        expect((event as CustomEvent).detail.file.name).to.equal('note.md');
        // Документ редактор не меняет: решение доменное.
        expect(qs(el!, '.pm-editor').textContent).to.contain('Текст');
    });

    it('внутри shadow root подключает лист стилей области правки', async () => {
        const { root } = await mountEditorInShadowRoot();

        const cssText = root.adoptedStyleSheets
            .flatMap((sheet) => Array.from(sheet.cssRules).map((rule) => rule.cssText))
            .join('');
        expect(cssText).to.contain('.pm-editor');
        expect(cssText).to.contain('.pm-block-handle');
    });

    it('кнопка плюса у блока открывает меню команд в новом абзаце', async () => {
        const el = await mountEditor({ value: docWithText('Блок текста') });

        el._handleTop = 10;
        el._handleBlockPos = 0;
        await elementUpdated(el);

        qs(el!, '.pm-block-add-btn').click();
        await elementUpdated(el);

        expect(el._slashOpen).to.be.true;
        expect(qs(el!, '.pm-slash')).to.exist;
        expect((el as TestEl).value.content.length).to.equal(2);
    });

    it('ручка блока появляется при наведении и открывает меню', async () => {
        const el = await mountEditor({ value: docWithText('Блок текста') });

        el._handleTop = 10;
        el._handleBlockPos = 0;
        await elementUpdated(el);
        const handle = qs(el!, '.pm-block-handle-btn');
        expect(handle).to.exist;

        (handle as TestEl).click();
        await elementUpdated(el);

        expect(qs(el!, 'platform-menu')).to.exist;
    });

    it('ручка блока готовит ProseMirror dragging для переноса', async () => {
        const el = await mountEditor({
            value: {
                type: 'doc',
                content: [
                    { type: 'paragraph', content: [{ type: 'text', text: 'Первый' }] },
                    { type: 'paragraph', content: [{ type: 'text', text: 'Второй' }] },
                ],
            },
        });
        el._handleTop = 0;
        el._handleBlockPos = 0;
        await elementUpdated(el);

        const handle = qs(el!, '.pm-block-handle-btn');
        const transfer = new DataTransfer();
        handle.dispatchEvent(new DragEvent('dragstart', {
            bubbles: true,
            cancelable: true,
            dataTransfer: transfer,
        }));

        const dragging = el._view.dragging;
        expect(dragging).to.exist;
        expect(dragging.move).to.be.true;
        expect(dragging.node.from).to.equal(0);
        expect(dragging.slice.content.childCount).to.equal(1);
        expect(dragging.slice.content.firstChild.textContent).to.equal('Первый');
        expect(transfer.getData('text/plain')).to.contain('Первый');

        // Синтетический drop в jsdom/WTR часто без dataTransfer — проверяем тот же
        // контракт move, которым пользуется ProseMirror handleDrop.
        const view = el._view;
        const insertAt = view.state.doc.content.size;
        const tr = view.state.tr;
        dragging.node.replace(tr);
        const mappedPos = tr.mapping.map(insertAt);
        tr.replaceRangeWith(mappedPos, mappedPos, dragging.slice.content.firstChild);
        view.dispatch(tr);
        view.dragging = null;
        await elementUpdated(el);

        const texts = (el as TestEl).value.content.map((block: any) => {
            if (!block.content || block.content.length === 0) {
                throw new Error('expected text in paragraph');
            }
            return block.content[0].text;
        });
        expect(texts).to.deep.equal(['Второй', 'Первый']);
    });

    it('drag image — detached-клон блока под .pm-editor, не живой DOM', async () => {
        const el = await mountEditor({
            value: {
                type: 'doc',
                content: [
                    { type: 'paragraph', content: [{ type: 'text', text: 'Первый' }] },
                    { type: 'paragraph', content: [{ type: 'text', text: 'Второй' }] },
                ],
            },
        });
        el._handleTop = 0;
        el._handleBlockPos = 0;
        await elementUpdated(el);

        const handle = qs(el!, '.pm-block-handle-btn');
        const transfer = new DataTransfer();
        let captured: Element | null = null;
        let anchorX = -1;
        let anchorY = -1;
        transfer.setDragImage = (image: Element, x: number, y: number) => {
            captured = image;
            anchorX = x;
            anchorY = y;
        };
        handle.dispatchEvent(new DragEvent('dragstart', {
            bubbles: true,
            cancelable: true,
            dataTransfer: transfer,
            clientX: 200,
            clientY: 30,
        }));

        expect(captured).to.exist;
        expect(captured!.classList.contains('pm-editor')).to.be.true;
        expect(captured!.parentElement).to.equal(document.body);
        expect(captured!.textContent).to.contain('Первый');
        expect(captured!.textContent).to.not.contain('Второй');
        expect(anchorX).to.be.at.least(0);
        expect(anchorY).to.be.at.least(0);

        handle.dispatchEvent(new DragEvent('dragend', { bubbles: true }));
        expect(captured!.isConnected).to.be.false;
        expect(el._dragGhost).to.be.null;
    });

    it('кнопки блока достаточно крупные для захвата', async () => {
        await ensureTokensLoaded();
        // Стили ручек в prosemirror.css — в light DOM теста их нет, как на странице
        // сервиса лист живёт в shadow root.
        const { el } = await mountEditorInShadowRoot({ value: docWithText('Строка') });
        el._handleTop = 0;
        el._handleBlockPos = 0;
        await elementUpdated(el);

        const add = qs(el!, '.pm-block-add-btn');
        const grip = qs(el!, '.pm-block-handle-btn');
        expect(getComputedStyle(add).width).to.equal('28px');
        expect(getComputedStyle(add).height).to.equal('28px');
        expect(getComputedStyle(grip).width).to.equal('28px');
        expect(getComputedStyle(grip).height).to.equal('28px');
    });

    it('меню блока удаляет блок', async () => {
        const el = await mountEditor({
            value: {
                type: 'doc',
                content: [
                    { type: 'paragraph', content: [{ type: 'text', text: 'Первый' }] },
                    { type: 'paragraph', content: [{ type: 'text', text: 'Второй' }] },
                ],
            },
        });
        el._handleBlockPos = 0;

        el._onBlockMenuSelect(new CustomEvent('menu-select', { detail: { id: 'delete' } }));
        await elementUpdated(el);

        expect(qs(el!, '.pm-editor').textContent).to.not.contain('Первый');
        expect(qs(el!, '.pm-editor').textContent).to.contain('Второй');
    });

    it('меню блока дублирует блок', async () => {
        const el = await mountEditor({ value: docWithText('Копируемый') });
        el._handleBlockPos = 0;

        el._onBlockMenuSelect(new CustomEvent('menu-select', { detail: { id: 'duplicate' } }));
        await elementUpdated(el);

        expect((el as TestEl).value.content.length).to.equal(2);
    });

    it('меню блока превращает абзац в заголовок', async () => {
        const el = await mountEditor({ value: docWithText('Станет заголовком') });
        el._handleBlockPos = 0;

        el._onBlockMenuSelect(new CustomEvent('menu-select', { detail: { id: 'turn_heading_2' } }));
        await elementUpdated(el);

        expect((el as TestEl).value.content[0].type).to.equal('heading');
        expect((el as TestEl).value.content[0].attrs.level).to.equal(2);
    });

    it('неизвестное действие меню блока падает, а не молчит', async () => {
        const el = await mountEditor({ value: docWithText('Текст') });
        el._handleBlockPos = 0;

        expect(() => el._onBlockMenuSelect(new CustomEvent('menu-select', { detail: { id: 'turn_unknown' } }))).to.throw();
    });

    it('внутри таблицы появляются контролы строк и колонок', async () => {
        const el = await mountEditor();
        focusEnd(el);
        el._runSlashCommand('table');
        await elementUpdated(el);

        selectFirstTableCell(el);
        await elementUpdated(el);

        expect(el._inTable).to.be.true;
        expect(qs(el!, '[data-table-action="addRowAfter"]')).to.exist;
    });

    it('контрол таблицы добавляет строку', async () => {
        const el = await mountEditor();
        focusEnd(el);
        el._runSlashCommand('table');
        await elementUpdated(el);
        const rowsBefore = countTableRows((el as TestEl).value);

        selectFirstTableCell(el);
        await elementUpdated(el);
        el._runTableCommand('addRowAfter');
        await elementUpdated(el);

        expect(countTableRows((el as TestEl).value)).to.equal(rowsBefore + 1);
    });

    it('getOutline возвращает заголовки по порядку', async () => {
        const el = await mountEditor({
            value: {
                type: 'doc',
                content: [
                    { type: 'heading', attrs: { level: 1 }, content: [{ type: 'text', text: 'Первый' }] },
                    { type: 'paragraph', content: [{ type: 'text', text: 'текст' }] },
                    { type: 'heading', attrs: { level: 2 }, content: [{ type: 'text', text: 'Второй' }] },
                ],
            },
        });

        const outline = el.getOutline();
        expect(outline.map((item: any) => item.text)).to.deep.equal(['Первый', 'Второй']);
        expect(outline.map((item: any) => item.level)).to.deep.equal([1, 2]);
    });

    it('scrollToPosition крутит scroll-контейнер ко второму заголовку', async () => {
        const filler = Array.from({ length: 40 }, (_, index) => ({
            type: 'paragraph',
            content: [{ type: 'text', text: `строка ${index + 1}` }],
        }));
        const scroller = await fixture<TestEl>(html`
            <div data-wiki-page-scroll style="height:180px;overflow:auto;">
                <div class="topbar" style="height:32px;"></div>
                <platform-rich-editor
                    .value=${{
                        type: 'doc',
                        content: [
                            { type: 'heading', attrs: { level: 1 }, content: [{ type: 'text', text: 'Первый' }] },
                            ...filler,
                            { type: 'heading', attrs: { level: 2 }, content: [{ type: 'text', text: 'Второй' }] },
                        ],
                    }}
                ></platform-rich-editor>
            </div>
        `);
        const el = qs(scroller!, 'platform-rich-editor');
        await waitForEditor(el);

        const outline = el.getOutline();
        expect(outline).to.have.length(2);
        scroller.scrollTop = 0;
        el.scrollToPosition(outline[1].pos);
        await elementUpdated(el);

        expect(scroller.scrollTop).to.be.greaterThan(100);
        const second = el._view.nodeDOM(outline[1].pos);
        expect(second).to.exist;
        expect(second.textContent).to.include('Второй');
    });

    it('scrollToPosition отвергает позицию не-заголовка', async () => {
        const el = await mountEditor({
            value: {
                type: 'doc',
                content: [
                    { type: 'heading', attrs: { level: 1 }, content: [{ type: 'text', text: 'Заголовок' }] },
                    { type: 'paragraph', content: [{ type: 'text', text: 'текст' }] },
                ],
            },
        });
        const headingPos = el.getOutline()[0].pos;
        const headingNode = el._view.state.doc.resolve(headingPos).nodeAfter;
        const paragraphPos = headingPos + headingNode.nodeSize;
        expect(() => el.scrollToPosition(paragraphPos)).to.throw(/not a heading/);
    });

    it('toggle сворачивается по шеврону и в readonly', async () => {
        const el = await mountEditor({
            value: {
                type: 'doc',
                content: [
                    {
                        type: 'toggle',
                        content: [
                            { type: 'toggle_summary', content: [{ type: 'text', text: 'Заголовок' }] },
                            { type: 'paragraph', content: [{ type: 'text', text: 'Тело' }] },
                        ],
                    },
                ],
            },
            readonly: true,
        });

        const toggle = qs(el!, '.pm-toggle');
        expect(toggle).to.exist;
        expect(toggle.classList.contains('is-collapsed')).to.equal(false);

        qs(toggle!, '.pm-toggle-chevron').click();
        await elementUpdated(el);

        expect(toggle.classList.contains('is-collapsed')).to.equal(true);
        expect(qs(el!, '.pm-editor').textContent).to.contain('Заголовок');
    });

    it('клик по чекбоксу task_item переключает checked', async () => {
        const el = await mountEditor({
            value: {
                type: 'doc',
                content: [
                    {
                        type: 'task_list',
                        content: [
                            {
                                type: 'task_item',
                                attrs: { checked: false },
                                content: [{ type: 'paragraph', content: [{ type: 'text', text: 'Сделать' }] }],
                            },
                        ],
                    },
                ],
            },
        });

        const checkbox = qs(el!, '.pm-task-checkbox');
        expect(checkbox).to.exist;
        expect((checkbox as TestEl).checked).to.equal(false);

        checkbox.dispatchEvent(new MouseEvent('mousedown', { bubbles: true, cancelable: true }));
        await elementUpdated(el);

        expect((el as TestEl).value.content[0].content[0].attrs.checked).to.equal(true);
        expect(qs(el!, '.pm-task-checkbox').checked).to.equal(true);
    });

    it('в readonly чекбокс task_item не переключается', async () => {
        const el = await mountEditor({
            value: {
                type: 'doc',
                content: [
                    {
                        type: 'task_list',
                        content: [
                            {
                                type: 'task_item',
                                attrs: { checked: false },
                                content: [{ type: 'paragraph', content: [{ type: 'text', text: 'Сделать' }] }],
                            },
                        ],
                    },
                ],
            },
            readonly: true,
        });

        qs(el!, '.pm-task-checkbox').dispatchEvent(
            new MouseEvent('mousedown', { bubbles: true, cancelable: true }),
        );
        await elementUpdated(el);

        expect((el as TestEl).value.content[0].content[0].attrs.checked).to.equal(false);
    });

    it('проставляет ссылку через bubble и снимает её', async () => {
        const el = await mountEditor({ value: docWithText('Ссылка') });
        const { state } = el._view;
        const selection = el._pm.TextSelection.create(state.doc, 1, 7);
        el._view.dispatch(state.tr.setSelection(selection));
        await elementUpdated(el);

        qs(el!, '[data-editor-link]').click();
        await elementUpdated(el);
        expect(el._linkOpen).to.equal(true);

        const field = qs(el, '[data-editor-link-form] platform-field');
        await elementUpdated(field);
        const control = qs(shadow(field), 'platform-field-string');
        await elementUpdated(control);
        const address = qs<HTMLInputElement>(shadow(control), 'input[type="url"]');
        address.value = 'https://example.com';
        address.dispatchEvent(new InputEvent('input', { bubbles: true, composed: true }));
        qs(el, '[data-editor-link-apply]').click();
        await elementUpdated(el);

        const linked = (el as TestEl).value.content[0].content[0];
        expect(linked.marks[0].type).to.equal('link');
        expect(linked.marks[0].attrs.href).to.equal('https://example.com');

        const nextState = el._view.state;
        el._view.dispatch(
            nextState.tr.setSelection(el._pm.TextSelection.create(nextState.doc, 1, 7)),
        );
        await elementUpdated(el);
        el._openLinkEditor();
        el._removeLink();
        await elementUpdated(el);

        expect((el as TestEl).value.content[0].content[0].marks || []).to.deep.equal([]);
    });

    it('выбирает цвет highlight', async () => {
        const el = await mountEditor({ value: docWithText('Ярко') });
        const { state } = el._view;
        el._view.dispatch(state.tr.setSelection(el._pm.TextSelection.create(state.doc, 1, 5)));
        await elementUpdated(el);

        qs(el!, '[data-editor-highlight]').click();
        await elementUpdated(el);
        qs(el!, '[data-highlight-color="green"]').click();
        await elementUpdated(el);

        const marked = (el as TestEl).value.content[0].content[0];
        expect(marked.marks[0].type).to.equal('highlight');
        expect(marked.marks[0].attrs.color).to.equal('green');
    });

    it('code_block рисует CodeMirror и меняет язык', async () => {
        const el = await mountEditor({
            value: {
                type: 'doc',
                content: [
                    {
                        type: 'code_block',
                        attrs: { language: 'python' },
                        content: [{ type: 'text', text: 'print(1)' }],
                    },
                ],
            },
        });

        for (let attempt = 0; attempt < 60 && q(el!, '.cm-editor') === null; attempt += 1) {
            await aTimeout(20);
        }
        expect(qs(el!, '.pm-code-block')).to.exist;
        expect(qs(el!, '.cm-editor')).to.exist;
        expect(qs(el!, '.pm-code-block-lang').value).to.equal('python');

        const select = qs(el!, '.pm-code-block-lang');
        let bubbledNativeChange = false;
        el.addEventListener('change', (event) => {
            if (event.target === select) {
                bubbledNativeChange = true;
            }
        });
        (select as TestEl).value = 'javascript';
        select.dispatchEvent(new Event('change', { bubbles: true }));
        await elementUpdated(el);

        expect((el as TestEl).value.content[0].attrs.language).to.equal('javascript');
        expect(bubbledNativeChange).to.equal(false);
    });

    it('code_block подсвечивает json внутри ShadowRoot страницы', async () => {
        document.documentElement.setAttribute('data-theme', 'dark');
        const { root, el } = await mountEditorInShadowRoot({
            value: {
                type: 'doc',
                content: [
                    {
                        type: 'code_block',
                        attrs: { language: 'json' },
                        content: [{ type: 'text', text: '{"ok": true}' }],
                    },
                ],
            },
        });

        for (let attempt = 0; attempt < 60 && q(el!, '.cm-editor') === null; attempt += 1) {
            await aTimeout(20);
        }
        expect(qs(el!, '.cm-editor')).to.exist;
        expect(qs(el!, '.pm-code-block-lang').value).to.equal('json');

        // oneDark монтирует листы в ShadowRoot (adoptedStyleSheets и/или <style>).
        const adopted = root.adoptedStyleSheets.length;
        const styleTags = qsa(root!, 'style').length;
        expect(adopted + styleTags).to.be.greaterThan(0);

        const token = qs(el!, '.cm-line span[class]');
        expect(token).to.exist;
        const color = getComputedStyle(token).color;
        const base = getComputedStyle(qs(el!, '.cm-content')).color;
        expect(color).to.not.equal(base);
    });

    it('insertPlatformFile рисует attachment-row с иконкой', async () => {
        const el = await mountEditor();
        el.fileUrlBase = '/wiki/api/v1/public/pages/tok/files/';
        el.insertPlatformFile({
            fileId: 'file-1',
            originalName: 'note.pdf',
            contentType: 'application/pdf',
        });
        await elementUpdated(el);

        const attachment = q(el!, '.pm-file-attachment');
        expect(attachment).to.exist;
        expect(q(attachment!, 'a.pm-file-chip')).to.not.exist;
        expect(attachment!.getAttribute('data-file-id')).to.equal('file-1');
        expect(attachment!.textContent).to.include('note.pdf');
        expect(qs(attachment!, 'platform-icon[file-icon]')).to.exist;
    });

    it('slash image/file просят выбор файла снаружи', async () => {
        const el = await mountEditor();
        const pickPromise = oneEvent(el, 'file-pick-requested');
        el._requestFilePick('image');
        const imageEvent = await pickPromise;
        expect(imageEvent.detail.kind).to.equal('image');

        const filePromise = oneEvent(el, 'file-pick-requested');
        el._requestFilePick('file');
        const fileEvent = await filePromise;
        expect(fileEvent.detail.kind).to.equal('file');
    });

    it('slash-меню содержит image, platform_file и тона callout', async () => {
        const el = await mountEditor();
        el._slashOpen = true;
        await elementUpdated(el);

        const commands = Array.from(qsa(el!, '[data-slash-command]'))
            .map((node) => (node as TestEl).dataset.slashCommand);
        expect(commands).to.include('image');
        expect(commands).to.include('platform_file');
        expect(commands).to.include('callout_warning');
        expect(commands).to.not.include('callout');
    });
});
