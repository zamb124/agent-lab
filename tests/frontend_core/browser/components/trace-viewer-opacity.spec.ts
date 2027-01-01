/**
 * Просмотр трейса: выключенная шкала на общей непрозрачности,
 * дерево, шкала, поиск, свёртка, ошибка и пустой span.
 */

import { fixture, fixtureCleanup, html, expect, elementUpdated, waitUntil } from '../helpers/render.js';
import { resetPlatformState, bootstrapTestBus } from '../helpers/reset.js';
import { CoreEvents, getPlatformBus } from '@platform/lib/events/index.js';
import { setDefaultI18nNamespace } from '@platform/lib/utils/i18n-namespace.js';
import { executeServerCommand, setViewport } from '@web/test-runner-commands';
import { ensureTokensLoaded, shadow, type TestEl } from '../helpers/dom.js';
import type { TraceSpanRaw } from '@platform/lib/utils/trace-view-model.js';
import platformRu from '../../../../core/i18n/translations/ru/platform.json' with { type: 'json' };
import '@platform/lib/components/layout/platform-island.js';
import '@platform/lib/components/platform-trace-viewer.js';

const TREE_SHOT = '/tmp/trace-viewer-tree.png';
const TIMELINE_SHOT = '/tmp/trace-viewer-timeline.png';
const LABEL_STYLE = 'margin:0;font-size:var(--text-xs);font-weight:var(--font-semibold);letter-spacing:var(--tracking-wide);color:var(--text-tertiary);text-transform:uppercase;';

const timed: TraceSpanRaw[] = [
    {
        span_id: 'root',
        operation_name: 'Ответ агента',
        service_name: 'flows',
        event_type: 'flow.span',
        start_time: '2026-11-28T10:00:00.000Z',
        end_time: '2026-11-28T10:00:01.200Z',
        status: 'OK',
        children: [
            {
                span_id: 'llm',
                operation_name: 'Собрать ответ',
                service_name: 'llm',
                event_type: 'llm.generation',
                start_time: '2026-11-28T10:00:00.100Z',
                end_time: '2026-11-28T10:00:00.800Z',
                status: 'OK',
                children: [
                    {
                        span_id: 'tool',
                        operation_name: 'Поиск в базе',
                        service_name: 'rag',
                        event_type: 'tool.call',
                        start_time: '2026-11-28T10:00:00.200Z',
                        end_time: '2026-11-28T10:00:00.450Z',
                        status: 'OK',
                    },
                ],
            },
            {
                span_id: 'err',
                operation_name: 'Сбой инструмента',
                service_name: 'tools',
                event_type: 'tool.call',
                start_time: '2026-11-28T10:00:00.800Z',
                end_time: '2026-11-28T10:00:00.900Z',
                status: 'ERROR',
            },
            {
                span_id: 'run',
                operation_name: 'Пишет ответ',
                service_name: 'llm',
                event_type: 'llm.generation',
                start_time: '2026-11-28T10:00:00.900Z',
                status: 'RUNNING',
            },
        ],
    },
];

const timeless: TraceSpanRaw[] = [
    {
        span_id: 'bare',
        operation_name: 'Черновик без времени',
        service_name: 'flows',
        status: 'OK',
        children: [
            {
                span_id: 'bare-child',
                operation_name: 'Шаг без времени',
                service_name: 'flows',
                status: 'OK',
            },
        ],
    },
];

type Viewer = HTMLElement & {
    roots: TraceSpanRaw[];
    displayMode: string;
    updateComplete: Promise<boolean>;
};

function seedPlatform(): void {
    const bus = getPlatformBus();
    const previous = bus.getState().i18n.translations.ru;
    bus.dispatch(
        CoreEvents.I18N_LOCALE_LOADED,
        { locale: 'ru', bundle: { ...previous, platform: platformRu } },
        { source: 'system' },
    );
    bus.dispatch(
        CoreEvents.I18N_LOCALE_CHANGED,
        { locale: 'ru', default_namespace: 'platform' },
        { source: 'system' },
    );
}

function isViewer(el: Element): el is Viewer {
    return el instanceof HTMLElement
        && el.shadowRoot !== null
        && 'displayMode' in el
        && typeof el.displayMode === 'string'
        && 'updateComplete' in el
        && el.updateComplete instanceof Promise;
}

function viewer(name: string): Viewer {
    const el = document.querySelector(`platform-trace-viewer[data-name="${name}"]`);
    if (el === null || !isViewer(el)) throw new Error(`trace viewer ${name} required`);
    return el;
}

function modeButton(root: Viewer, label: string): HTMLButtonElement {
    const found = [...shadow(root).querySelectorAll('button.mode-btn')].find((node) => {
        return node instanceof HTMLButtonElement && node.getAttribute('aria-label') === label;
    });
    if (!(found instanceof HTMLButtonElement)) throw new Error(`mode ${label} required`);
    return found;
}

function titles(root: Viewer): string[] {
    return [...shadow(root).querySelectorAll('.title')].map((node) => {
        if (!(node instanceof HTMLElement) || node.textContent === null) throw new Error('span title required');
        return node.textContent.trim();
    });
}

function toggles(root: Viewer): HTMLButtonElement[] {
    return [...shadow(root).querySelectorAll('button.toggle')].filter(
        (node): node is HTMLButtonElement => node instanceof HTMLButtonElement,
    );
}

async function shoot(path: string): Promise<void> {
    const island = document.querySelector('platform-island[data-shot="trace"]');
    if (!(island instanceof HTMLElement)) throw new Error('trace island required');
    const box = island.getBoundingClientRect();
    if (box.width < 320 || box.height < 160 || box.top < 0 || box.bottom > window.innerHeight) {
        throw new Error(`trace clip ${path} ${box.x},${box.y} ${box.width}x${box.height}`);
    }
    await executeServerCommand('review-screenshot', {
        path,
        x: box.x,
        y: box.y,
        width: box.width,
        height: box.height,
    });
}

describe('platform trace viewer disabled opacity', function () {
    this.timeout(20_000);

    beforeEach(async () => {
        resetPlatformState();
        setDefaultI18nNamespace('platform');
        bootstrapTestBus();
        seedPlatform();
        await ensureTokensLoaded();
        await setViewport({ width: 1100, height: 1200 });
        document.body.style.margin = '0';
        document.body.style.background = 'var(--bg-primary)';
    });

    afterEach(() => {
        fixtureCleanup();
    });

    it('шкала без времени берёт общую непрозрачность и не открывается', async () => {
        const selected: string[] = [];
        await fixture<TestEl>(html`
            <div style="padding:var(--space-6);">
                <span id="muted" style="display:none;opacity:var(--opacity-disabled);"></span>
                <platform-island data-shot="trace" style="display:block;width:720px;">
                    <div style="display:flex;flex-direction:column;gap:var(--space-5);">
                        <div style="display:flex;flex-direction:column;gap:var(--space-2);">
                            <p style=${LABEL_STYLE}>Трейс</p>
                            <platform-trace-viewer
                                data-name="live"
                                .roots=${timed}
                                @trace-span-select=${(event: Event) => {
                                    if (!(event instanceof CustomEvent)) throw new Error('span event required');
                                    const detail: unknown = event.detail;
                                    if (typeof detail !== 'object' || detail === null || !('span' in detail)) {
                                        throw new Error('span payload required');
                                    }
                                    const span: unknown = detail.span;
                                    if (typeof span !== 'object' || span === null || !('operation_name' in span) || typeof span.operation_name !== 'string') {
                                        throw new Error('span name required');
                                    }
                                    selected.push(span.operation_name);
                                }}
                            ></platform-trace-viewer>
                        </div>
                        <div style="display:flex;flex-direction:column;gap:var(--space-2);">
                            <p style=${LABEL_STYLE}>Без времени</p>
                            <platform-trace-viewer data-name="plain" .roots=${timeless}></platform-trace-viewer>
                        </div>
                    </div>
                </platform-island>
                <div style="position:absolute;left:-999px;top:0;width:480px;">
                    <platform-trace-viewer data-name="empty" .roots=${[]}></platform-trace-viewer>
                </div>
            </div>
        `);

        const muted = document.querySelector('#muted');
        if (!(muted instanceof HTMLElement)) throw new Error('trace opacity probe required');
        const mutedOpacity = getComputedStyle(muted).opacity;
        const live = viewer('live');
        await elementUpdated(live);
        await waitUntil(
            () => {
                const button = shadow(live).querySelector('button.mode-btn');
                if (!(button instanceof HTMLButtonElement)) return false;
                const label = button.getAttribute('aria-label');
                return label === 'Дерево' || label === 'Tree' || label === 'trace_viewer.mode_tree';
            },
            'trace copy',
            { timeout: 5000 },
        );
        seedPlatform();
        await waitUntil(
            () => {
                const button = shadow(live).querySelector('button.mode-btn');
                return button instanceof HTMLButtonElement
                    && button.getAttribute('aria-label') === 'Дерево'
                    && button.getAttribute('aria-pressed') === 'true';
            },
            'trace ru',
            { timeout: 3000 },
        );

        const island = document.querySelector('platform-island[data-shot="trace"]');
        if (!(island instanceof HTMLElement) || island.shadowRoot === null) throw new Error('trace island required');
        const content = island.shadowRoot.querySelector('.island-content');
        if (!(content instanceof HTMLElement)) throw new Error('island content required');
        expect(getComputedStyle(content).paddingTop).to.equal('24px');
        expect(getComputedStyle(content).paddingLeft).to.equal('24px');

        const treeBtn = modeButton(live, 'Дерево');
        const timeBtn = modeButton(live, 'Шкала времени');
        expect(treeBtn.disabled).to.equal(false);
        expect(getComputedStyle(treeBtn).opacity).to.equal('1');
        const treeIcon = treeBtn.querySelector('platform-icon');
        if (!(treeIcon instanceof HTMLElement)) throw new Error('tree icon required');
        expect(treeIcon.getAttribute('name')).to.equal('trace-tree');
        expect(timeBtn.disabled).to.equal(false);
        expect(getComputedStyle(timeBtn).opacity).to.equal('1');
        expect(timeBtn.getAttribute('aria-pressed')).to.equal('false');
        expect(live.displayMode).to.equal('tree');
        expect(titles(live)).to.deep.equal(['Ответ агента', 'Собрать ответ', 'Поиск в базе', 'Сбой инструмента', 'Пишет ответ']);
        const errorRow = [...shadow(live).querySelectorAll('.row')].find((node) => node.getAttribute('data-error') === '1');
        if (!(errorRow instanceof HTMLElement)) throw new Error('error span required');
        const errorTitle = errorRow.querySelector('.title');
        if (!(errorTitle instanceof HTMLElement) || errorTitle.textContent === null) throw new Error('error title required');
        expect(errorTitle.textContent.trim()).to.equal('Сбой инструмента');
        const running = shadow(live).querySelector('.dur.running');
        if (!(running instanceof HTMLElement) || running.textContent === null) throw new Error('running status required');
        expect(running.textContent.trim()).to.equal(platformRu.trace_viewer.running);
        expect(running.scrollWidth).to.equal(running.clientWidth);
        const pulse = shadow(live).querySelector('.bar-cell.running .progress-track');
        if (!(pulse instanceof HTMLElement)) throw new Error('running bar required');
        expect(getComputedStyle(pulse).height).to.equal('6px');
        const reduced = matchMedia('(prefers-reduced-motion: reduce)').matches;
        expect(getComputedStyle(pulse).animationName).to.equal(reduced ? 'none' : 'traceRunningPulse');

        const liveToggles = toggles(live);
        const rootToggle = liveToggles[0];
        const leafToggle = liveToggles[2];
        if (rootToggle === undefined || leafToggle === undefined) throw new Error('span toggles required');
        expect(liveToggles.length).to.equal(5);
        expect(rootToggle.disabled).to.equal(false);
        expect(leafToggle.disabled).to.equal(true);
        expect(getComputedStyle(leafToggle).visibility).to.equal('hidden');

        const plain = viewer('plain');
        const plainTime = modeButton(plain, 'Шкала времени');
        expect(plain.displayMode).to.equal('tree');
        expect(plainTime.disabled).to.equal(true);
        expect(plainTime.getAttribute('aria-pressed')).to.equal('false');
        expect(getComputedStyle(plainTime).opacity).to.equal(mutedOpacity);
        expect(getComputedStyle(plainTime).cursor).to.equal('not-allowed');
        expect(getComputedStyle(modeButton(plain, 'Дерево')).opacity).to.equal('1');
        const hint = shadow(plain).querySelector('.timeline-hint');
        if (!(hint instanceof HTMLElement) || hint.textContent === null) throw new Error('timeline hint required');
        expect(hint.textContent.trim()).to.equal(platformRu.trace_viewer.timeline_unavailable);
        const emptyText = shadow(viewer('empty')).textContent;
        if (emptyText === null) throw new Error('empty trace text required');
        expect(emptyText.trim()).to.equal(platformRu.trace_viewer.empty);

        await shoot(TREE_SHOT);

        plainTime.click();
        await elementUpdated(plain);
        expect(plain.displayMode).to.equal('tree');
        expect(shadow(plain).querySelector('.timeline')).to.equal(null);

        timeBtn.click();
        await elementUpdated(live);
        expect(live.displayMode).to.equal('timeline');
        expect(modeButton(live, 'Шкала времени').getAttribute('aria-pressed')).to.equal('true');
        expect(shadow(live).querySelector('.timeline')).to.not.equal(null);
        expect(shadow(live).querySelectorAll('.tl-row').length).to.equal(5);
        await shoot(TIMELINE_SHOT);

        modeButton(live, 'Дерево').click();
        await elementUpdated(live);
        expect(live.displayMode).to.equal('tree');
        expect(shadow(live).querySelector('.timeline')).to.equal(null);

        rootToggle.click();
        await elementUpdated(live);
        expect(titles(live)).to.deep.equal(['Ответ агента']);
        const collapsedToggle = toggles(live)[0];
        if (collapsedToggle === undefined) throw new Error('collapsed toggle required');
        collapsedToggle.click();
        await elementUpdated(live);
        expect(titles(live)).to.deep.equal(['Ответ агента', 'Собрать ответ', 'Поиск в базе', 'Сбой инструмента', 'Пишет ответ']);

        const failed = [...shadow(live).querySelectorAll('.title')].find((node) => {
            return node instanceof HTMLElement && node.textContent !== null && node.textContent.trim() === 'Сбой инструмента';
        });
        if (!(failed instanceof HTMLElement)) throw new Error('error title required');
        failed.click();
        expect(selected).to.deep.equal(['Сбой инструмента']);

        const field = shadow(live).querySelector('platform-field');
        if (!(field instanceof HTMLElement)) throw new Error('trace search required');
        field.dispatchEvent(new CustomEvent('change', { detail: { value: 'нет-такого-span' }, bubbles: true }));
        await elementUpdated(live);
        const emptyMessage = shadow(live).querySelector('.empty');
        if (!(emptyMessage instanceof HTMLElement) || emptyMessage.textContent === null) throw new Error('search empty required');
        expect(emptyMessage.textContent.trim()).to.equal(platformRu.trace_viewer.search_no_results);
        expect(shadow(live).querySelector('button.mode-btn')).to.equal(null);
    });

    it('span без идентификатора падает', async () => {
        const bad = document.createElement('platform-trace-viewer');
        document.body.appendChild(bad);
        if (!isViewer(bad)) throw new Error('bad viewer required');
        bad.roots = [{ span_id: '' }];
        let thrown: unknown = null;
        try {
            await bad.updateComplete;
        } catch (error) {
            thrown = error;
        }
        bad.remove();
        if (!(thrown instanceof Error) || !thrown.message.includes('span_id')) {
            throw new Error('empty span id must throw');
        }
    });
});
