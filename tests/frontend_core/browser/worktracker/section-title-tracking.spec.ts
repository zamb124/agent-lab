/**
 * Заголовок секции задач на общем трекинге.
 * Счётчик, пустая секция, длинное имя и нулевой счёт.
 */

import { fixture, fixtureCleanup, html, expect, elementUpdated } from '../helpers/render.js';
import { resetPlatformState, bootstrapTestBus } from '../helpers/reset.js';
import { executeServerCommand, setViewport } from '@web/test-runner-commands';
import { ensureTokensLoaded, type TestEl } from '../helpers/dom.js';
import '@platform/lib/components/layout/platform-island.js';
import '../../../../apps/worktracker/ui/components/worktracker-list-section.js';

const SHOT_FILLED = '/tmp/wt-section-title.png';
const SHOT_EMPTY = '/tmp/wt-section-title-empty.png';
const SHOT_LONG = '/tmp/wt-section-title-long.png';

const LONG_TITLE = 'Очень длинное название секции входящих задач которое должно переноситься на следующую строку';

type Section = HTMLElement & { title: string; count: number };

function section(): Section {
    const el = document.querySelector('worktracker-list-section');
    if (!(el instanceof HTMLElement) || el.shadowRoot === null) {
        throw new Error('worktracker section required');
    }
    return el as Section;
}

function sections(): Section[] {
    return [...document.querySelectorAll('worktracker-list-section')].filter((el): el is Section => {
        return el instanceof HTMLElement && el.shadowRoot !== null;
    });
}

function titleOf(el: Section): HTMLElement {
    const title = el.shadowRoot?.querySelector('.wt-section-title');
    if (!(title instanceof HTMLElement)) throw new Error('section title required');
    return title;
}

async function shoot(path: string) {
    const island = document.querySelector('platform-island');
    if (!(island instanceof HTMLElement)) throw new Error('section island required');
    const box = island.getBoundingClientRect();
    if (box.width < 200 || box.height < 60 || box.bottom > window.innerHeight) {
        throw new Error(`section clip ${box.width}x${box.height} at ${box.top}`);
    }
    await executeServerCommand('review-screenshot', {
        path,
        x: box.x,
        y: box.y,
        width: box.width,
        height: box.height,
    });
}

function row(title: string, meta: string, selected: boolean) {
    return html`
        <div class="wt-list-row" ?selected=${selected}>
            <div style="padding:var(--space-4);display:flex;flex-direction:column;gap:var(--space-1);min-width:0;">
                <span style="font-size:var(--text-base);font-weight:var(--font-semibold);color:var(--text-primary);overflow:hidden;text-overflow:ellipsis;white-space:nowrap;">${title}</span>
                <span style="font-size:var(--text-sm);color:var(--text-secondary);">${meta}</span>
            </div>
        </div>
    `;
}

describe('worktracker section title tracking', function () {
    this.timeout(20_000);

    beforeEach(async () => {
        resetPlatformState();
        bootstrapTestBus();
        await ensureTokensLoaded();
        await setViewport({ width: 1100, height: 860 });
        document.body.style.margin = '0';
        document.body.style.background = 'var(--bg-primary)';
    });

    afterEach(() => {
        fixtureCleanup();
    });

    it('заголовок секции на общем трекинге и честно показывает счётчик', async () => {
        const stage = await fixture<TestEl>(html`
            <div style="padding:var(--island-page-inset);">
                <span id="probe" style="display:none;font-size:var(--text-xs);font-weight:var(--font-semibold);letter-spacing:var(--tracking-wide);"></span>
                <platform-island style="display:block;width:720px;">
                    <div style="display:flex;flex-direction:column;gap:var(--worktracker-section-gap);">
                        <worktracker-list-section title="Assigned to you" .count=${2}>
                            ${row('Кухня: принтер молчит', 'Support · Анна Соколова', true)}
                            ${row('Сверить остатки муки', 'Stock · Илья Петров', false)}
                        </worktracker-list-section>
                        <worktracker-list-section title="Queue inbox" .count=${1}>
                            ${row('Гость ждёт счёт', 'Floor · без исполнителя', false)}
                        </worktracker-list-section>
                    </div>
                </platform-island>
            </div>
        `);
        const probe = document.querySelector('#probe');
        if (!(probe instanceof HTMLElement)) throw new Error('section probe required');
        await elementUpdated(section());

        const titles = sections().map((el) => titleOf(el));
        expect(titles.map((el) => el.textContent?.trim())).to.deep.equal([
            'Assigned to you (2)',
            'Queue inbox (1)',
        ]);
        for (const title of titles) {
            expect(getComputedStyle(title).letterSpacing).to.equal(getComputedStyle(probe).letterSpacing);
            expect(getComputedStyle(title).fontSize).to.equal(getComputedStyle(probe).fontSize);
            expect(getComputedStyle(title).fontWeight).to.equal(getComputedStyle(probe).fontWeight);
        }
        const selected = document.querySelector('.wt-list-row[selected]');
        if (!(selected instanceof HTMLElement)) throw new Error('selected task row required');
        expect(getComputedStyle(selected).boxShadow).to.contain('rgb');
        for (const row of document.querySelectorAll('.wt-list-row')) {
            expect(getComputedStyle(row).borderRadius).to.equal('12px');
        }
        await shoot(SHOT_FILLED);

        const assigned = sections()[0];
        const queue = sections()[1];
        if (assigned === undefined || queue === undefined) throw new Error('both sections required');
        assigned.count = 0;
        queue.count = -2;
        await elementUpdated(assigned);
        await elementUpdated(queue);
        expect(titleOf(assigned).textContent?.trim()).to.equal('Assigned to you');
        expect(titleOf(queue).textContent?.trim()).to.equal('Queue inbox');
        assigned.count = Number.NaN;
        await elementUpdated(assigned);
        expect(titleOf(assigned).textContent?.trim()).to.equal('Assigned to you');

        assigned.title = '';
        assigned.count = 4;
        await elementUpdated(assigned);
        expect(titleOf(assigned).textContent).to.equal(' (4)');
        assigned.title = 'Assigned to you';
        assigned.count = 0;
        queue.count = 0;
        for (const rowEl of [...document.querySelectorAll('.wt-list-row')]) rowEl.remove();
        await elementUpdated(assigned);
        expect(assigned.querySelector('.wt-list-row')).to.equal(null);
        expect(titleOf(assigned).textContent?.trim()).to.equal('Assigned to you');
        await shoot(SHOT_EMPTY);
        void stage;
    });

    it('длинное имя секции переносится, одна задача остаётся в карточке', async () => {
        await fixture<TestEl>(html`
            <div style="padding:var(--space-4);">
                <platform-island style="display:block;width:320px;">
                    <worktracker-list-section title=${LONG_TITLE} .count=${1}>
                        ${row('Ночная смена не закрыла кассу', 'Finance', false)}
                    </worktracker-list-section>
                </platform-island>
            </div>
        `);
        await elementUpdated(section());
        const title = titleOf(section());
        expect(title.textContent?.trim()).to.equal(`${LONG_TITLE} (1)`);
        expect(title.getBoundingClientRect().height).to.be.greaterThan(parseFloat(getComputedStyle(title).lineHeight) || 16);
        expect(title.scrollWidth).to.be.at.most(title.clientWidth + 1);
        await shoot(SHOT_LONG);
    });
});
