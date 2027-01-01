/**
 * Заголовок дерева документов и его кнопки собраны из общих токенов.
 */

import { fixture, fixtureCleanup, html, expect, waitUntil } from '../helpers/render.js';
import { resetPlatformState, bootstrapTestBus } from '../helpers/reset.js';
import { CoreEvents, getPlatformBus } from '@platform/lib/events/index.js';
import { setDefaultI18nNamespace } from '@platform/lib/utils/i18n-namespace.js';
import { executeServerCommand, setViewport } from '@web/test-runner-commands';
import documentsEn from '../../../../core/i18n/translations/en/documents.json' with { type: 'json' };
import '@platform/lib/components/layout/platform-island.js';
import '../../../../apps/office/ui/components/office-explorer-tree.js';
import { ensureTokensLoaded, type TestEl } from '../helpers/dom.js';

const SHOT = '/tmp/documents-tree-tokens.png';

function seedDocuments() {
    const bus = getPlatformBus();
    const previous = bus.getState().i18n.translations.en;
    bus.dispatch(
        CoreEvents.I18N_LOCALE_LOADED,
        { locale: 'en', bundle: { ...previous, documents: documentsEn } },
        { source: 'system' },
    );
    bus.dispatch(
        CoreEvents.I18N_LOCALE_CHANGED,
        { locale: 'en', default_namespace: 'documents' },
        { source: 'system' },
    );
}

function treePart(selector: string): HTMLElement | null {
    const tree = document.querySelector('office-explorer-tree');
    if (!(tree instanceof HTMLElement) || tree.shadowRoot === null) return null;
    const node = tree.shadowRoot.querySelector(selector);
    return node instanceof HTMLElement ? node : null;
}

describe('documents tree tokens', function () {
    this.timeout(20_000);

    beforeEach(async () => {
        resetPlatformState();
        setDefaultI18nNamespace('documents');
        bootstrapTestBus();
        seedDocuments();
        await ensureTokensLoaded();
        await setViewport({ width: 900, height: 600 });
        document.body.style.margin = '0';
        document.body.style.background = 'var(--bg-primary)';
    });

    afterEach(() => {
        fixtureCleanup();
    });

    it('каталоги подписаны общим весом и трекингом', async () => {
        const catalogs = [
            {
                catalog_id: 'c1',
                parent_catalog_id: '',
                title: 'Договоры',
                file_count: 3,
                is_owner: true,
            },
            {
                catalog_id: 'c2',
                parent_catalog_id: 'c1',
                title: 'Поставки',
                file_count: 1,
            },
        ];
        const stage = await fixture<TestEl>(html`
            <div style="padding:var(--space-6);">
                <span id="probe" style="display:none;font-size:var(--text-xs);font-weight:var(--font-bold);letter-spacing:var(--tracking-wide);width:var(--dense-action-size);"></span>
                <span id="indent" style="display:none;width:var(--space-3);"></span>
                <platform-island padding="none" style="display:block;width:320px;height:260px;">
                    <office-explorer-tree
                        .catalogs=${catalogs}
                        .expandedCatalogIds=${['c1']}
                        active-catalog-id="c1"
                        style="display:block;height:100%;"
                    ></office-explorer-tree>
                </platform-island>
            </div>
        `);
        seedDocuments();
        await waitUntil(
            () => treePart('.head-title')?.textContent === 'Catalogs'
                && (treePart('.list')?.textContent?.includes('Договоры') ?? false)
                && (treePart('.list')?.textContent?.includes('Поставки') ?? false),
            'tree ready',
            { timeout: 4000 },
        );
        const probe = document.querySelector('#probe');
        const title = treePart('.head-title');
        const button = treePart('.head-btn');
        const row = treePart('.treeitem.active');
        if (!(probe instanceof HTMLElement) || title === null || button === null || row === null) {
            throw new Error('tree nodes required');
        }
        const probeStyle = getComputedStyle(probe);
        const titleStyle = getComputedStyle(title);
        expect(titleStyle.fontWeight).to.equal(probeStyle.fontWeight);
        expect(titleStyle.letterSpacing).to.equal(probeStyle.letterSpacing);
        expect(getComputedStyle(button).width).to.equal(probeStyle.width);
        expect(getComputedStyle(button).height).to.equal(probeStyle.width);
        expect(getComputedStyle(row).fontWeight).to.equal('600');
        expect(getComputedStyle(row).borderRadius).to.equal('12px');
        const menu = row.querySelector('office-entry-actions-menu')?.shadowRoot?.querySelector('.trigger');
        const actions = [treePart('.toggle'), row.querySelector('.mini-btn'), menu];
        const size = matchMedia('(pointer: coarse), (hover: none)').matches ? 48 : 32;
        const bounds = row.getBoundingClientRect();
        for (const action of actions) {
            if (!action) throw new Error('missing tree action');
            const rect = action.getBoundingClientRect();
            expect(rect.width).to.equal(size);
            expect(rect.height).to.equal(size);
            expect(rect.top + rect.height / 2).to.be.closeTo(bounds.top + bounds.height / 2, 0.5);
            expect(getComputedStyle(action).borderRadius).to.equal('9999px');
        }
        const rows = document.querySelector('office-explorer-tree')?.shadowRoot?.querySelectorAll('.tree-row');
        const indent = document.querySelector('#indent');
        if (rows === undefined || rows.length < 2 || !(indent instanceof HTMLElement)) {
            throw new Error('nested rows required');
        }
        const parent = rows[0];
        const child = rows[1];
        if (!(parent instanceof HTMLElement) || !(child instanceof HTMLElement)) {
            throw new Error('nested rows required');
        }
        const shift = Math.round(child.getBoundingClientRect().left - parent.getBoundingClientRect().left);
        expect(shift).to.equal(Math.round(parseFloat(getComputedStyle(indent).width)));

        const box = stage.getBoundingClientRect();
        await executeServerCommand('review-screenshot', {
            path: SHOT,
            x: box.x,
            y: box.y,
            width: box.width,
            height: box.height,
        });
    });
});
