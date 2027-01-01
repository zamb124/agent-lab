/**
 * Сегменты: выключенное состояние на общей непрозрачности,
 * выбор, плотности, иконки, вертикаль, закрытие и отброшенные пункты.
 */

import { fixture, fixtureCleanup, html, expect, elementUpdated } from '../helpers/render.js';
import { resetPlatformState, bootstrapTestBus } from '../helpers/reset.js';
import { executeServerCommand, setViewport } from '@web/test-runner-commands';
import { ensureTokensLoaded, shadow, type TestEl } from '../helpers/dom.js';
import '@platform/lib/components/layout/platform-island.js';
import '@platform/lib/components/platform-segmented-control.js';

const VIEW_SHOT = '/tmp/segmented-control-view.png';
const CORNER_SHOT = '/tmp/segmented-control-corners.png';

const LABEL_STYLE = 'margin:0;font-size:var(--text-xs);font-weight:var(--font-semibold);letter-spacing:var(--tracking-wide);color:var(--text-tertiary);text-transform:uppercase;';

type Control = HTMLElement & {
    value: string;
    updateComplete: Promise<boolean>;
};

function readSegmentValue(event: Event): string {
    if (!(event instanceof CustomEvent)) throw new Error('segment event required');
    const detail: unknown = event.detail;
    if (typeof detail !== 'object' || detail === null) throw new Error('segment value required');
    if (!('value' in detail)) throw new Error('segment value required');
    const value = detail.value;
    if (typeof value !== 'string' || value.length === 0) throw new Error('segment value required');
    return value;
}

function isControl(el: Element): el is Control {
    return el instanceof HTMLElement
        && el.shadowRoot !== null
        && 'value' in el
        && typeof el.value === 'string'
        && 'updateComplete' in el
        && el.updateComplete instanceof Promise;
}

function control(name: string): Control {
    const el = document.querySelector(`platform-segmented-control[aria-label="${name}"]`);
    if (el === null || !isControl(el)) throw new Error(`control ${name} required`);
    return el;
}

function segments(el: HTMLElement): HTMLButtonElement[] {
    return [...shadow(el).querySelectorAll('button.segment')].filter(
        (node): node is HTMLButtonElement => node instanceof HTMLButtonElement,
    );
}

function byLabel(el: HTMLElement, label: string): HTMLButtonElement {
    const found = segments(el).find((button) => button.getAttribute('aria-label') === label);
    if (found === undefined) throw new Error(`segment ${label} required`);
    return found;
}

function islandOf(name: string): HTMLElement {
    const el = document.querySelector(`platform-island[data-shot="${name}"]`);
    if (!(el instanceof HTMLElement) || el.shadowRoot === null) throw new Error(`island ${name} required`);
    return el;
}

function islandContent(island: HTMLElement): HTMLElement {
    const content = island.shadowRoot?.querySelector('.island-content');
    if (!(content instanceof HTMLElement)) throw new Error('island content required');
    return content;
}

async function shoot(island: HTMLElement, path: string): Promise<void> {
    const box = island.getBoundingClientRect();
    if (box.width < 280 || box.height < 80 || box.top < 0 || box.bottom > window.innerHeight) {
        throw new Error(`segment clip ${path} ${box.x},${box.y} ${box.width}x${box.height}`);
    }
    await executeServerCommand('review-screenshot', {
        path,
        x: box.x,
        y: box.y,
        width: box.width,
        height: box.height,
    });
}

describe('platform segmented control disabled opacity', function () {
    this.timeout(20_000);

    beforeEach(async () => {
        resetPlatformState();
        bootstrapTestBus();
        await ensureTokensLoaded();
        await setViewport({ width: 1100, height: 980 });
        document.body.style.margin = '0';
        document.body.style.background = 'var(--bg-primary)';
    });

    afterEach(() => {
        fixtureCleanup();
    });

    it('выключенный сегмент берёт общую непрозрачность и не выбирается', async () => {
        const changes: string[] = [];
        const closes: string[] = [];
        await fixture<TestEl>(html`
            <div style="display:flex;flex-direction:column;gap:var(--space-6);padding:var(--space-6);">
                <span id="muted" style="display:none;opacity:var(--opacity-disabled);"></span>
                <platform-island data-shot="view" style="display:block;width:520px;">
                    <div style="display:flex;flex-direction:column;gap:var(--space-5);">
                        <div style="display:flex;align-items:center;justify-content:space-between;gap:var(--space-4);">
                            <p style=${LABEL_STYLE}>Представление</p>
                            <platform-segmented-control
                                aria-label="Представление"
                                value="board"
                                .items=${[
                                    { value: 'board', label: 'Доска' },
                                    { value: 'list', label: 'Список' },
                                    { value: 'calendar', label: 'Календарь', disabled: true },
                                ]}
                                @change=${(event: Event) => { changes.push(readSegmentValue(event)); }}
                            ></platform-segmented-control>
                        </div>
                        <div style="display:flex;align-items:center;justify-content:space-between;gap:var(--space-4);">
                            <p style=${LABEL_STYLE}>Масштаб</p>
                            <platform-segmented-control
                                aria-label="Масштаб"
                                density="dense"
                                value="week"
                                .items=${[
                                    { value: 'week', label: 'Неделя' },
                                    { value: 'month', label: 'Месяц', disabled: true },
                                ]}
                                @change=${(event: Event) => { changes.push(readSegmentValue(event)); }}
                            ></platform-segmented-control>
                        </div>
                        <div style="display:flex;align-items:center;justify-content:space-between;gap:var(--space-4);">
                            <p style=${LABEL_STYLE}>Доступ</p>
                            <platform-segmented-control
                                aria-label="Доступ"
                                value="read"
                                .items=${[
                                    { value: 'read', label: 'Только чтение', disabled: true },
                                    { value: 'edit', label: 'Правка' },
                                ]}
                                @change=${(event: Event) => { changes.push(readSegmentValue(event)); }}
                            ></platform-segmented-control>
                        </div>
                        <div style="display:flex;flex-direction:column;gap:var(--space-2);">
                            <p style=${LABEL_STYLE}>Статусы</p>
                            <platform-segmented-control
                                aria-label="Статусы"
                                full-width
                                value="open"
                                .items=${[
                                    { value: 'open', label: 'Открытые' },
                                    { value: 'progress', label: 'В работе', disabled: true },
                                    { value: 'done', label: 'Готово' },
                                ]}
                                @change=${(event: Event) => { changes.push(readSegmentValue(event)); }}
                            ></platform-segmented-control>
                        </div>
                    </div>
                </platform-island>
                <platform-island data-shot="corners" style="display:block;width:520px;">
                    <div style="display:flex;flex-direction:column;gap:var(--space-5);">
                        <div style="display:flex;align-items:center;justify-content:space-between;gap:var(--space-4);">
                            <p style=${LABEL_STYLE}>Панель</p>
                            <platform-segmented-control
                                aria-label="Панель"
                                icon-only
                                value="boards"
                                .items=${[
                                    { value: 'add', icon: 'plus', title: 'Создать' },
                                    { value: 'boards', icon: 'layers', title: 'Доски' },
                                    { value: 'settings', icon: 'settings', title: 'Настройки', disabled: true },
                                ]}
                                @change=${(event: Event) => { changes.push(readSegmentValue(event)); }}
                            ></platform-segmented-control>
                        </div>
                        <div style="display:flex;align-items:flex-start;justify-content:space-between;gap:var(--space-4);">
                            <p style=${LABEL_STYLE}>Ориентация</p>
                            <platform-segmented-control
                                aria-label="Ориентация"
                                orientation="vertical"
                                style="width:220px;"
                                value="all"
                                .items=${[
                                    { value: 'all', label: 'Все' },
                                    { value: 'mine', label: 'Мои' },
                                    { value: 'archive', label: 'Архив', disabled: true },
                                ]}
                                @change=${(event: Event) => { changes.push(readSegmentValue(event)); }}
                            ></platform-segmented-control>
                        </div>
                        <div style="display:flex;align-items:center;justify-content:space-between;gap:var(--space-4);">
                            <p style=${LABEL_STYLE}>Ветки</p>
                            <platform-segmented-control
                                aria-label="Ветки"
                                value="feature"
                                .items=${[
                                    { value: 'base', label: 'Base' },
                                    { value: 'feature', label: 'Feature', closable: true },
                                ]}
                                @change=${(event: Event) => { changes.push(readSegmentValue(event)); }}
                                @segment-close=${(event: Event) => { closes.push(readSegmentValue(event)); }}
                            ></platform-segmented-control>
                        </div>
                        <div style="display:flex;flex-direction:column;gap:var(--space-2);">
                            <p style=${LABEL_STYLE}>Тон</p>
                            <platform-segmented-control
                                aria-label="Тон"
                                full-width
                                value="ready"
                                .items=${[
                                    { value: 'ready', label: 'Готово', tone: 'success', indicator: true },
                                    { value: 'wait', label: 'Ждёт', tone: 'warning', disabled: true },
                                    { value: 'fail', label: 'Сбой', tone: 'error' },
                                ]}
                                @change=${(event: Event) => { changes.push(readSegmentValue(event)); }}
                            ></platform-segmented-control>
                        </div>
                        <div style="display:flex;align-items:center;justify-content:space-between;gap:var(--space-4);">
                            <p style=${LABEL_STYLE}>Длинное имя</p>
                            <platform-segmented-control
                                aria-label="Длинное имя"
                                full-width
                                style="width:220px;"
                                value="short"
                                .items=${[
                                    { value: 'long', label: 'Очень длинное название представления' },
                                    { value: 'short', label: 'Кратко', disabled: true },
                                ]}
                                @change=${(event: Event) => { changes.push(readSegmentValue(event)); }}
                            ></platform-segmented-control>
                        </div>
                    </div>
                </platform-island>
                <div style="position:absolute;left:-999px;top:0;">
                    <platform-segmented-control
                        aria-label="Пусто"
                        .items=${[]}
                    ></platform-segmented-control>
                    <platform-segmented-control
                        aria-label="Мусор"
                        value="ok"
                        .items=${[null, { value: '', label: 'Пусто' }, { label: 'Нет value' }, { value: 'ok', label: 'Ок', tone: 'nope' }]}
                    ></platform-segmented-control>
                    <platform-segmented-control
                        aria-label="Плотность"
                        density="weird"
                        value="a"
                        .items=${[{ value: 'a', label: 'Альфа' }]}
                    ></platform-segmented-control>
                    <platform-segmented-control
                        aria-label="Черновик"
                        value="draft"
                        .items=${[{ value: 'draft', label: 'Черновик', disabled: true, closable: true }]}
                        @segment-close=${(event: Event) => { closes.push(readSegmentValue(event)); }}
                    ></platform-segmented-control>
                    <platform-segmented-control
                        aria-label="Компакт"
                        density="compact"
                        value="day"
                        .items=${[
                            { value: 'day', label: 'День' },
                            { value: 'hour', label: 'Час', disabled: true },
                        ]}
                    ></platform-segmented-control>
                </div>
            </div>
        `);

        const muted = document.querySelector('#muted');
        if (!(muted instanceof HTMLElement)) throw new Error('segment opacity probe required');
        const view = control('Представление');
        await elementUpdated(view);
        const mutedOpacity = getComputedStyle(muted).opacity;

        const viewIsland = islandOf('view');
        const cornerIsland = islandOf('corners');
        expect(getComputedStyle(islandContent(viewIsland)).paddingTop).to.equal('24px');
        expect(getComputedStyle(islandContent(viewIsland)).paddingLeft).to.equal('24px');
        expect(getComputedStyle(islandContent(cornerIsland)).paddingTop).to.equal(
            getComputedStyle(islandContent(viewIsland)).paddingTop,
        );
        expect(getComputedStyle(islandContent(cornerIsland)).paddingLeft).to.equal(
            getComputedStyle(islandContent(viewIsland)).paddingLeft,
        );

        await shoot(viewIsland, VIEW_SHOT);
        await shoot(cornerIsland, CORNER_SHOT);

        const calendar = byLabel(view, 'Календарь');
        const board = byLabel(view, 'Доска');
        const list = byLabel(view, 'Список');
        expect(getComputedStyle(calendar).opacity).to.equal(mutedOpacity);
        expect(getComputedStyle(board).opacity).to.equal('1');
        expect(getComputedStyle(list).opacity).to.equal('1');
        expect(calendar.disabled).to.equal(true);
        expect(getComputedStyle(calendar).cursor).to.equal('not-allowed');
        expect(board.getAttribute('aria-pressed')).to.equal('true');
        expect(calendar.getAttribute('aria-pressed')).to.equal('false');
        expect(getComputedStyle(board).minHeight).to.equal('36px');

        const scale = control('Масштаб');
        const month = byLabel(scale, 'Месяц');
        expect(getComputedStyle(month).opacity).to.equal(mutedOpacity);
        expect(month.disabled).to.equal(true);
        expect(getComputedStyle(byLabel(scale, 'Неделя')).minHeight).to.equal('32px');

        const access = control('Доступ');
        const locked = byLabel(access, 'Только чтение');
        expect(access.value).to.equal('read');
        expect(locked.getAttribute('aria-pressed')).to.equal('true');
        expect(locked.disabled).to.equal(true);
        expect(getComputedStyle(locked).opacity).to.equal(mutedOpacity);
        expect(getComputedStyle(byLabel(access, 'Правка')).opacity).to.equal('1');

        const statuses = control('Статусы');
        expect(getComputedStyle(byLabel(statuses, 'В работе')).opacity).to.equal(mutedOpacity);
        expect(statuses.getAttribute('full-width')).to.equal('');

        const panel = control('Панель');
        const settings = byLabel(panel, 'Настройки');
        expect(getComputedStyle(settings).opacity).to.equal(mutedOpacity);
        expect(settings.disabled).to.equal(true);
        expect(getComputedStyle(byLabel(panel, 'Доски')).width).to.equal('36px');
        expect(panel.getAttribute('icon-only')).to.equal('');

        const orientation = control('Ориентация');
        const archive = byLabel(orientation, 'Архив');
        expect(orientation.getAttribute('orientation')).to.equal('vertical');
        expect(getComputedStyle(archive).opacity).to.equal(mutedOpacity);
        expect(getComputedStyle(byLabel(orientation, 'Все')).width).to.equal(
            getComputedStyle(archive).width,
        );

        const branches = control('Ветки');
        const feature = byLabel(branches, 'Feature');
        expect(feature.getAttribute('aria-pressed')).to.equal('true');
        const close = shadow(branches).querySelector('button.segment-close');
        if (!(close instanceof HTMLButtonElement)) throw new Error('branch close required');
        expect(getComputedStyle(close).opacity).to.equal('1');

        const tone = control('Тон');
        const waiting = byLabel(tone, 'Ждёт');
        const ready = byLabel(tone, 'Готово');
        expect(waiting.getAttribute('data-tone')).to.equal('warning');
        expect(getComputedStyle(waiting).opacity).to.equal(mutedOpacity);
        expect(ready.getAttribute('data-tone')).to.equal('success');
        expect(ready.getAttribute('aria-pressed')).to.equal('true');
        const indicator = ready.querySelector('.indicator');
        if (!(indicator instanceof HTMLElement)) throw new Error('segment indicator required');
        expect(getComputedStyle(indicator).backgroundColor).to.not.equal('rgba(0, 0, 0, 0)');

        const long = control('Длинное имя');
        const longLabel = byLabel(long, 'Очень длинное название представления').querySelector('.segment-label');
        if (!(longLabel instanceof HTMLElement)) throw new Error('long segment label required');
        expect(getComputedStyle(longLabel).textOverflow).to.equal('ellipsis');
        expect(longLabel.scrollWidth).to.be.greaterThan(longLabel.clientWidth);
        expect(getComputedStyle(byLabel(long, 'Кратко')).opacity).to.equal(mutedOpacity);

        const compact = control('Компакт');
        expect(getComputedStyle(byLabel(compact, 'Час')).opacity).to.equal(mutedOpacity);
        expect(getComputedStyle(byLabel(compact, 'День')).minHeight).to.equal('28px');

        const empty = control('Пусто');
        expect(segments(empty).length).to.equal(0);
        const group = shadow(empty).querySelector('.root');
        if (!(group instanceof HTMLElement)) throw new Error('empty segment group required');
        expect(group.getAttribute('role')).to.equal('group');

        const junk = control('Мусор');
        expect(segments(junk).map((button) => button.getAttribute('aria-label'))).to.deep.equal(['Ок']);
        expect(byLabel(junk, 'Ок').hasAttribute('data-tone')).to.equal(false);

        const weird = control('Плотность');
        expect(getComputedStyle(byLabel(weird, 'Альфа')).minHeight).to.equal(getComputedStyle(board).minHeight);

        calendar.click();
        locked.click();
        month.click();
        settings.click();
        archive.click();
        waiting.click();
        board.click();
        expect(changes).to.deep.equal([]);
        expect(view.value).to.equal('board');
        expect(access.value).to.equal('read');

        list.click();
        await elementUpdated(view);
        expect(changes).to.deep.equal(['list']);
        expect(view.value).to.equal('list');
        expect(byLabel(view, 'Список').getAttribute('aria-pressed')).to.equal('true');
        expect(byLabel(view, 'Доска').getAttribute('aria-pressed')).to.equal('false');

        list.click();
        expect(changes).to.deep.equal(['list']);

        byLabel(access, 'Правка').click();
        await elementUpdated(access);
        expect(access.value).to.equal('edit');
        expect(changes).to.deep.equal(['list', 'edit']);

        close.click();
        expect(closes).to.deep.equal(['feature']);
        expect(branches.value).to.equal('feature');

        const draft = control('Черновик');
        const draftClose = shadow(draft).querySelector('button.segment-close');
        if (!(draftClose instanceof HTMLButtonElement)) throw new Error('draft close required');
        expect(getComputedStyle(byLabel(draft, 'Черновик')).opacity).to.equal(mutedOpacity);
        expect(getComputedStyle(draftClose).opacity).to.equal('1');
        draftClose.click();
        expect(closes).to.deep.equal(['feature', 'draft']);
        expect(draft.value).to.equal('draft');
    });
});
