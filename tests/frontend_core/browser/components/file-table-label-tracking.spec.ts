/**
 * Заголовки таблицы файлов: общий трекинг и краевые состояния колонок.
 */

import { fixture, fixtureCleanup, html, expect, elementUpdated } from '../helpers/render.js';
import { resetPlatformState, bootstrapTestBus } from '../helpers/reset.js';
import { executeServerCommand, setViewport } from '@web/test-runner-commands';
import { ensureTokensLoaded, qs, type TestEl } from '../helpers/dom.js';
import '@platform/lib/components/layout/platform-island.js';
import '@platform/lib/components/platform-file-table.js';
import '@platform/lib/components/platform-file-row.js';

const SHOT_DESKTOP = '/tmp/file-table-label-tracking.png';
const SHOT_MOBILE = '/tmp/file-table-label-tracking-mobile.png';
const SHOT_EMPTY = '/tmp/file-table-label-tracking-empty.png';

const COLUMNS = [
    { key: 'title', label: 'Name', sortable: true },
    { key: 'file_size', label: 'Size', sortable: true, hideMobile: true },
    { key: 'updated_at', label: 'Updated', sortable: true, hideMobile: true },
    { key: 'file_expires_at', label: 'Retention', hideMobile: true },
    { key: 'created_by', label: 'Author', hideMobile: true },
    { key: 'file_category', label: 'Type', hideMobile: true },
];

type FileTable = HTMLElement & {
    columns: typeof COLUMNS;
    sortKey: string;
    sortDir: string;
    selectable: boolean;
    allSelected: boolean;
};

function table(): FileTable {
    const el = document.querySelector('platform-file-table');
    if (!(el instanceof HTMLElement) || el.shadowRoot === null) {
        throw new Error('file table required');
    }
    return el as FileTable;
}

function cells(): HTMLElement[] {
    return [...table().shadowRoot!.querySelectorAll('.head-cell')].filter((el): el is HTMLElement => el instanceof HTMLElement);
}

function cellByText(text: string): HTMLElement {
    const found = cells().find((el) => el.textContent?.trim().startsWith(text));
    if (found === undefined) throw new Error(`header ${text} required`);
    return found;
}

async function shoot(path: string) {
    const island = document.querySelector('platform-island');
    if (!(island instanceof HTMLElement)) throw new Error('file table island required');
    const box = island.getBoundingClientRect();
    if (box.width < 200 || box.height < 80) {
        throw new Error(`file table box ${box.width}x${box.height}`);
    }
    await executeServerCommand('review-screenshot', {
        path,
        x: box.x,
        y: box.y,
        width: Math.min(box.width, 1100),
        height: box.height,
    });
}

describe('file table label tracking', function () {
    this.timeout(20_000);

    beforeEach(async () => {
        resetPlatformState();
        bootstrapTestBus();
        await ensureTokensLoaded();
        await setViewport({ width: 1280, height: 720 });
        document.body.style.margin = '0';
        document.body.style.background = 'var(--bg-primary)';
    });

    afterEach(() => {
        fixtureCleanup();
    });

    it('заголовки, сортировка, выбор и пустой набор колонок', async () => {
        const sorts: Array<{ sortKey?: unknown; sortDir?: unknown }> = [];
        const selects: boolean[] = [];
        const stage = await fixture<TestEl>(html`
            <div style="padding:var(--space-6);">
                <span id="probe" style="display:none;font-size:var(--text-xs);font-weight:var(--font-semibold);letter-spacing:var(--tracking-wide);"></span>
                <span id="accent" style="display:none;color:var(--accent);"></span>
                <platform-island style="display:block;width:1040px;">
                    <platform-file-table
                        .columns=${COLUMNS}
                        sort-key="updated_at"
                        sort-dir="desc"
                        selectable
                        aria-label="Files"
                        @sort-change=${(event: CustomEvent<{ sortKey?: unknown; sortDir?: unknown }>) => {
                            sorts.push(event.detail);
                        }}
                        @select-all-toggle=${(event: CustomEvent<{ selected?: unknown }>) => {
                            if (typeof event.detail.selected !== 'boolean') {
                                throw new Error('file table select-all selected required');
                            }
                            selects.push(event.detail.selected);
                        }}
                    >
                        <platform-file-row
                            item-kind="catalog"
                            item-key="cat_contracts"
                            file-name="Contracts"
                            size-label="12 files"
                            date-label="Nov 20, 2026"
                            retention-label="Permanent"
                            author-name="Анна Соколова"
                            type-label="Folder"
                            hint-icon="search"
                            hint-icon-label="Indexed"
                            selectable
                        ></platform-file-row>
                        <platform-file-row
                            item-key="file_offer"
                            file-name="Offer.pdf"
                            file-size="248320"
                            date-label="Nov 18, 2026"
                            retention-label="30 days"
                            author-name="Илья Петров"
                            type-label="PDF"
                            index-status="ready"
                            index-status-label="Ready"
                            selectable
                            selected
                        ></platform-file-row>
                    </platform-file-table>
                </platform-island>
            </div>
        `);
        const probe = document.querySelector('#probe');
        const accent = document.querySelector('#accent');
        if (!(probe instanceof HTMLElement) || !(accent instanceof HTMLElement)) {
            throw new Error('file table probes required');
        }
        const wrapper = qs(table().shadowRoot!, '[role="table"]');
        expect(wrapper.getAttribute('aria-label')).to.equal('Files');

        const name = cellByText('Name');
        const updated = cellByText('Updated');
        const retention = cellByText('Retention');
        expect(getComputedStyle(name).letterSpacing).to.equal(getComputedStyle(probe).letterSpacing);
        expect(getComputedStyle(name).fontWeight).to.equal(getComputedStyle(probe).fontWeight);
        expect(getComputedStyle(name).fontSize).to.equal(getComputedStyle(probe).fontSize);
        expect(name.classList.contains('sorted')).to.equal(false);
        expect(updated.classList.contains('sorted')).to.equal(true);
        const sortedIcon = updated.querySelector('.sort-icon');
        const unsortedIcon = name.querySelector('.sort-icon');
        if (!(sortedIcon instanceof HTMLElement) || !(unsortedIcon instanceof HTMLElement)) {
            throw new Error('sort icons required');
        }
        expect(sortedIcon.getAttribute('name')).to.equal('chevron-down');
        expect(getComputedStyle(sortedIcon).opacity).to.equal('1');
        expect(getComputedStyle(sortedIcon).color).to.equal(getComputedStyle(accent).color);
        expect(unsortedIcon.getAttribute('name')).to.equal('chevron-down');
        expect(getComputedStyle(unsortedIcon).opacity).to.equal('0.5');
        expect(retention.querySelector('.sort-icon')).to.equal(null);
        await shoot(SHOT_DESKTOP);

        const sortButton = qs<HTMLButtonElement>(name, 'button');
        expect(getComputedStyle(sortButton).letterSpacing).to.equal(getComputedStyle(probe).letterSpacing);
        sortButton.click();
        expect(sorts).to.deep.equal([{ sortKey: 'title', sortDir: 'asc' }]);
        table().sortKey = 'title';
        table().sortDir = 'asc';
        await elementUpdated(table());
        expect(cellByText('Name').classList.contains('sorted')).to.equal(true);
        expect(cellByText('Name').querySelector('.sort-icon')?.getAttribute('name')).to.equal('chevron-up');
        qs<HTMLButtonElement>(cellByText('Name'), 'button').click();
        expect(sorts[1]).to.deep.equal({ sortKey: 'title', sortDir: 'desc' });

        const checkbox = table().shadowRoot?.querySelector('input[type="checkbox"]');
        if (!(checkbox instanceof HTMLInputElement)) throw new Error('select-all checkbox required');
        expect(checkbox.checked).to.equal(false);
        checkbox.checked = true;
        checkbox.dispatchEvent(new Event('change'));
        expect(selects).to.deep.equal([true]);
        table().allSelected = true;
        await elementUpdated(table());
        expect(checkbox.checked).to.equal(true);

        table().columns = [
            { key: 'title', label: 'Очень длинное название колонки файла', sortable: true },
            { key: 'file_size', label: 'Size', sortable: true, hideMobile: true },
            { key: 'updated_at', label: 'Updated', sortable: true, hideMobile: true },
            { key: 'file_expires_at', label: 'Retention', hideMobile: true },
            { key: 'created_by', label: 'Author', hideMobile: true },
            { key: 'file_category', label: 'Type', hideMobile: true },
        ];
        table().style.setProperty('--platform-file-row-columns', '2rem 4rem 6rem 8rem 7rem 8rem 6rem 2.5rem');
        await elementUpdated(table());
        const longCell = qs(cellByText('Очень длинное'), 'button span');
        expect(getComputedStyle(longCell).textOverflow).to.equal('ellipsis');
        expect(longCell.scrollWidth).to.be.greaterThan(longCell.clientWidth);

        const beforeEmptyKey = sorts.length;
        table().columns = [{ key: '', label: 'Blank', sortable: true }];
        await elementUpdated(table());
        expect(cellByText('Blank').querySelector('button')).to.equal(null);
        cellByText('Blank').click();
        expect(sorts.length).to.equal(beforeEmptyKey);

        table().columns = [];
        table().selectable = false;
        table().style.removeProperty('--platform-file-row-columns');
        await elementUpdated(table());
        expect(table().shadowRoot?.querySelector('input[type="checkbox"]')).to.equal(null);
        const emptyLabels = cells().map((el) => el.textContent?.trim() ?? '').filter((text) => text.length > 0);
        expect(emptyLabels).to.deep.equal([]);

        for (const row of [...table().querySelectorAll('platform-file-row')]) row.remove();
        table().columns = COLUMNS;
        table().selectable = true;
        table().allSelected = false;
        table().sortKey = 'updated_at';
        table().sortDir = 'desc';
        await elementUpdated(table());
        expect(table().querySelector('platform-file-row')).to.equal(null);
        expect(cellByText('Updated').classList.contains('sorted')).to.equal(true);
        await shoot(SHOT_EMPTY);
        void stage;
    });

    it('на узком экране прячет мобильные колонки и оставляет название', async () => {
        await setViewport({ width: 420, height: 720 });
        await fixture<TestEl>(html`
            <div style="padding:var(--space-4);">
                <platform-island style="display:block;width:388px;">
                    <platform-file-table .columns=${COLUMNS} sort-key="title" sort-dir="asc" selectable aria-label="Files">
                        <platform-file-row
                            item-key="file_offer"
                            file-name="Offer.pdf"
                            file-size="248320"
                            date-label="Nov 18, 2026"
                            retention-label="30 days"
                            author-name="Илья Петров"
                            type-label="PDF"
                            selectable
                        ></platform-file-row>
                    </platform-file-table>
                </platform-island>
            </div>
        `);
        expect(getComputedStyle(cellByText('Name')).display).to.not.equal('none');
        expect(cellByText('Name').querySelector('.sort-icon')?.getAttribute('name')).to.equal('chevron-up');
        for (const label of ['Size', 'Updated', 'Retention', 'Author', 'Type']) {
            expect(getComputedStyle(cellByText(label)).display).to.equal('none');
        }
        const actions = cells().find((el) => el.classList.contains('actions-col'));
        if (!(actions instanceof HTMLElement)) throw new Error('actions header required');
        expect(getComputedStyle(actions).display).to.equal('none');
        const row = document.querySelector('platform-file-row');
        if (!(row instanceof HTMLElement) || row.shadowRoot === null) throw new Error('file row required');
        expect(row.shadowRoot.textContent).to.contain('Offer.pdf');
        expect(getComputedStyle(row).display).to.not.equal('none');
        await shoot(SHOT_MOBILE);
    });
});
