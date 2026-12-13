/**
 * Разделы документов: выключенные «Общий доступ» и «Удалённые»
 * на общей непрозрачности, выбор, закреплённый выключенный пункт и свёрнутый рельс.
 */

import { fixture, fixtureCleanup, html, expect, elementUpdated, waitUntil } from '../helpers/render.js';
import { resetPlatformState, bootstrapTestBus } from '../helpers/reset.js';
import { CoreEvents, getPlatformBus } from '@platform/lib/events/index.js';
import { setDefaultI18nNamespace } from '@platform/lib/utils/i18n-namespace.js';
import { executeServerCommand, setViewport } from '@web/test-runner-commands';
import { ensureTokensLoaded, shadow, type TestEl } from '../helpers/dom.js';
import documentsRu from '../../../../core/i18n/translations/ru/documents.json' with { type: 'json' };
import '@platform/lib/components/layout/platform-island.js';
import '../../../../apps/office/ui/components/office-explorer-nav-rail.js';

const SHOT = '/tmp/office-nav-rail-opacity.png';

type Rail = HTMLElement & {
    activeView: string;
    sharedEnabled: boolean;
    deletedEnabled: boolean;
    updateComplete: Promise<boolean>;
};

function seedDocuments(): void {
    const bus = getPlatformBus();
    const previous = bus.getState().i18n.translations.ru;
    bus.dispatch(
        CoreEvents.I18N_LOCALE_LOADED,
        { locale: 'ru', bundle: { ...previous, documents: documentsRu } },
        { source: 'system' },
    );
    bus.dispatch(
        CoreEvents.I18N_LOCALE_CHANGED,
        { locale: 'ru', default_namespace: 'documents' },
        { source: 'system' },
    );
}

function isRail(el: Element): el is Rail {
    return el instanceof HTMLElement
        && el.shadowRoot !== null
        && 'activeView' in el
        && typeof el.activeView === 'string'
        && 'sharedEnabled' in el
        && typeof el.sharedEnabled === 'boolean'
        && 'updateComplete' in el
        && el.updateComplete instanceof Promise;
}

function rail(name: string): Rail {
    const el = document.querySelector(`office-explorer-nav-rail[data-name="${name}"]`);
    if (el === null || !isRail(el)) throw new Error(`nav rail ${name} required`);
    return el;
}

function item(root: Rail, label: string): HTMLButtonElement {
    const found = [...shadow(root).querySelectorAll('button.item')].find((node) => {
        return node instanceof HTMLButtonElement && node.querySelector('.label')?.textContent === label;
    });
    if (!(found instanceof HTMLButtonElement)) throw new Error(`nav item ${label} required`);
    return found;
}

function readView(event: Event): string {
    if (!(event instanceof CustomEvent)) throw new Error('nav event required');
    const detail: unknown = event.detail;
    if (typeof detail !== 'object' || detail === null || !('explorerView' in detail)) {
        throw new Error('nav view required');
    }
    const view = detail.explorerView;
    if (typeof view !== 'string' || view.length === 0) throw new Error('nav view required');
    return view;
}

describe('office nav rail disabled opacity', function () {
    this.timeout(20_000);

    beforeEach(async () => {
        resetPlatformState();
        setDefaultI18nNamespace('documents');
        bootstrapTestBus();
        seedDocuments();
        await ensureTokensLoaded();
        await setViewport({ width: 900, height: 860 });
        document.body.style.margin = '0';
        document.body.style.background = 'var(--bg-primary)';
    });

    afterEach(() => {
        fixtureCleanup();
    });

    it('выключенный раздел берёт общую непрозрачность и не открывается', async () => {
        const views: string[] = [];
        await fixture<TestEl>(html`
            <div style="display:flex;gap:var(--space-6);padding:var(--space-6);align-items:flex-start;">
                <span id="muted" style="display:none;opacity:var(--opacity-disabled);"></span>
                <platform-island data-shot="views" style="display:block;width:320px;">
                    <office-explorer-nav-rail
                        data-name="views"
                        active-view="catalog"
                        @view-change=${(event: Event) => { views.push(readView(event)); }}
                    ></office-explorer-nav-rail>
                </platform-island>
                <platform-island data-shot="locked" style="display:block;width:320px;">
                    <office-explorer-nav-rail
                        data-name="locked"
                        active-view="deleted"
                        @view-change=${(event: Event) => { views.push(readView(event)); }}
                    ></office-explorer-nav-rail>
                </platform-island>
                <platform-service-sidebar collapsed style="display:block;width:72px;">
                    <office-explorer-nav-rail data-name="collapsed" active-view="starred" shared-enabled></office-explorer-nav-rail>
                </platform-service-sidebar>
            </div>
        `);

        const muted = document.querySelector('#muted');
        if (!(muted instanceof HTMLElement)) throw new Error('nav opacity probe required');
        const mutedOpacity = getComputedStyle(muted).opacity;
        const viewsRail = rail('views');
        await elementUpdated(viewsRail);
        await waitUntil(() => {
            const title = shadow(viewsRail).querySelector('.section-title');
            if (!(title instanceof HTMLElement) || title.textContent === null) return false;
            const text = title.textContent.trim();
            return text === 'Разделы' || text === 'Views' || text === 'nav.sectionViews';
        }, 'nav copy', { timeout: 5000 });
        seedDocuments();
        await waitUntil(() => {
            const title = shadow(viewsRail).querySelector('.section-title');
            return title instanceof HTMLElement && title.textContent !== null && title.textContent.trim() === 'Разделы';
        }, 'nav ru', { timeout: 3000 });
        await waitUntil(
            () => getComputedStyle(item(viewsRail, 'Общий доступ')).opacity === mutedOpacity,
            'nav faded',
            { timeout: 1000 },
        );

        const island = document.querySelector('platform-island[data-shot="views"]');
        const lockedIsland = document.querySelector('platform-island[data-shot="locked"]');
        if (!(island instanceof HTMLElement) || island.shadowRoot === null) throw new Error('views island required');
        if (!(lockedIsland instanceof HTMLElement) || lockedIsland.shadowRoot === null) throw new Error('locked island required');
        const content = island.shadowRoot.querySelector('.island-content');
        const lockedContent = lockedIsland.shadowRoot.querySelector('.island-content');
        if (!(content instanceof HTMLElement) || !(lockedContent instanceof HTMLElement)) throw new Error('island content required');
        expect(getComputedStyle(content).paddingTop).to.equal('22.5px');
        expect(getComputedStyle(content).paddingLeft).to.equal('22.5px');
        expect(getComputedStyle(lockedContent).paddingTop).to.equal(getComputedStyle(content).paddingTop);
        expect(getComputedStyle(lockedContent).paddingLeft).to.equal(getComputedStyle(content).paddingLeft);
        const box = island.getBoundingClientRect();
        if (box.width < 200 || box.height < 160 || box.top < 0 || box.bottom > window.innerHeight) {
            throw new Error(`nav clip ${box.x},${box.y} ${box.width}x${box.height}`);
        }
        await executeServerCommand('review-screenshot', {
            path: SHOT,
            x: box.x,
            y: box.y,
            width: box.width + lockedIsland.getBoundingClientRect().width + 24,
            height: Math.max(box.height, lockedIsland.getBoundingClientRect().height),
        });

        const all = item(viewsRail, 'Все документы');
        const recent = item(viewsRail, 'Недавние');
        const starred = item(viewsRail, 'Избранное');
        const shared = item(viewsRail, 'Общий доступ');
        const deleted = item(viewsRail, 'Удалённые');
        expect(all.classList.contains('active')).to.equal(true);
        expect(all.disabled).to.equal(false);
        expect(getComputedStyle(all).opacity).to.equal('1');
        expect(all.querySelector('platform-icon')?.getAttribute('name')).to.equal('folder');
        expect(recent.disabled).to.equal(false);
        expect(starred.disabled).to.equal(false);
        expect(shared.disabled).to.equal(true);
        expect(deleted.disabled).to.equal(true);
        expect(getComputedStyle(shared).opacity).to.equal(mutedOpacity);
        expect(getComputedStyle(deleted).opacity).to.equal(mutedOpacity);
        expect(getComputedStyle(shared).cursor).to.equal('not-allowed');
        expect(shared.getAttribute('title')).to.equal('Скоро');
        expect(deleted.getAttribute('title')).to.equal('Скоро');
        expect(all.getAttribute('title')).to.equal('Все документы');
        const section = shadow(viewsRail).querySelector('.section-title');
        if (!(section instanceof HTMLElement) || section.textContent === null) throw new Error('nav section required');
        expect(section.textContent.trim()).to.equal('Разделы');
        expect(getComputedStyle(viewsRail).paddingTop).to.equal('8px');
        expect(getComputedStyle(viewsRail).paddingLeft).to.equal('8px');

        shared.click();
        deleted.click();
        expect(views).to.deep.equal([]);
        expect(viewsRail.activeView).to.equal('catalog');

        recent.click();
        expect(views).to.deep.equal(['recent']);
        starred.click();
        expect(views).to.deep.equal(['recent', 'starred']);

        viewsRail.sharedEnabled = true;
        await elementUpdated(viewsRail);
        await waitUntil(() => getComputedStyle(item(viewsRail, 'Общий доступ')).opacity === '1', 'shared enabled', { timeout: 1000 });
        const openedShared = item(viewsRail, 'Общий доступ');
        expect(openedShared.disabled).to.equal(false);
        expect(openedShared.getAttribute('title')).to.equal('Общий доступ');
        openedShared.click();
        expect(views).to.deep.equal(['recent', 'starred', 'shared']);

        const locked = rail('locked');
        const lockedDeleted = item(locked, 'Удалённые');
        expect(lockedDeleted.classList.contains('active')).to.equal(true);
        expect(lockedDeleted.disabled).to.equal(true);
        expect(getComputedStyle(lockedDeleted).opacity).to.equal(mutedOpacity);
        expect(item(locked, 'Все документы').classList.contains('active')).to.equal(false);
        lockedDeleted.click();
        expect(views).to.deep.equal(['recent', 'starred', 'shared']);
        item(locked, 'Все документы').click();
        expect(views[views.length - 1]).to.equal('catalog');

        const collapsed = rail('collapsed');
        const collapsedLabel = shadow(collapsed).querySelector('.label');
        const collapsedTitle = shadow(collapsed).querySelector('.section-title');
        if (!(collapsedLabel instanceof HTMLElement) || !(collapsedTitle instanceof HTMLElement)) {
            throw new Error('collapsed nav required');
        }
        expect(getComputedStyle(collapsedLabel).display).to.equal('none');
        expect(getComputedStyle(collapsedTitle).display).to.equal('none');
        expect(item(collapsed, 'Общий доступ').disabled).to.equal(false);
        expect(item(collapsed, 'Удалённые').disabled).to.equal(true);
        expect(getComputedStyle(item(collapsed, 'Удалённые')).opacity).to.equal(mutedOpacity);
        expect(item(collapsed, 'Избранное').classList.contains('active')).to.equal(true);
    });
});
