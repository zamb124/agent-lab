/**
 * page-header: title/subtitle в in-flow шапке страницы.
 * На телефоне заголовок, действия и меню делят одну строку.
 */

import { setViewport } from '@web/test-runner-commands';
import '@platform/lib/components/layout/platform-island.js';
import { fixture, html, expect, waitUntil } from '../helpers/render.js';
import { resetPlatformState, bootstrapTestBus } from '../helpers/reset.js';
import '@platform/lib/components/layout/page-header.js';
import { ensureTokensLoaded, qs, shadow, type TestEl } from '../helpers/dom.js';

describe('page-header', () => {
    beforeEach(() => { resetPlatformState(); bootstrapTestBus(); });

    it('aligns header, subtitle and content to a single inset at each width', async () => {
        await ensureTokensLoaded();
        const viewport = { width: innerWidth, height: innerHeight };
        try {
            const island = await fixture<TestEl>(html`
                <platform-island padding="md" style="display:block;height:440px">
                    <page-header title="Каталог" subtitle="Управление товарами"></page-header>
                    <div data-content>Товары</div>
                </platform-island>
            `);
            const header = shadow(qs(island, 'page-header'));
            for (const width of [320, 390, 820, 1440]) {
                await setViewport({ width, height: 844 });
                const content = qs(island, '[data-content]').getBoundingClientRect();
                const title = qs(header, '.title').getBoundingClientRect();
                const subtitle = qs(header, '.subtitle').getBoundingClientRect();
                expect(title.left).to.be.closeTo(content.left, 1);
                expect(subtitle.left).to.be.closeTo(content.left, 1);
                expect(subtitle.height).to.be.greaterThan(0);
                const expected = width < 768 ? 8 : Math.min(width * 0.025, 24);
                expect(content.left - island.getBoundingClientRect().left).to.be.closeTo(expected, 1);
                expect(content.top - subtitle.bottom).to.be.closeTo(expected, 1);
            }
        } finally {
            await setViewport(viewport);
        }
    });

    it('moves tools below the title and actions on medium islands', async () => {
        await ensureTokensLoaded();
        const header = await fixture<TestEl>(html`
            <page-header style="width:880px" title="Ежедневник">
                <div slot="tools" style="height:36px">Поиск</div>
                <button slot="actions" style="width:400px">Добавить запись</button>
            </page-header>
        `);
        const title = qs(shadow(header), '.title').getBoundingClientRect();
        const tools = qs(header, '[slot="tools"]').getBoundingClientRect();
        expect(tools.top).to.be.at.least(title.bottom);
        expect(tools.left).to.be.closeTo(title.left, 1);
        expect(header.scrollWidth).to.be.at.most(header.clientWidth);
    });

    it('uses the same island for an edge-to-edge phone view and an inset desktop view', async () => {
        await ensureTokensLoaded();
        const viewport = { width: innerWidth, height: innerHeight };
        try {
            const island = await fixture<TestEl>(html`
                <platform-island padding="desktop" style="display:block;height:360px">
                    <page-header full-bleed title="Заметки"></page-header>
                    <div data-canvas></div>
                </platform-island>
            `);
            const title = qs(shadow(qs(island, 'page-header')), '.title');
            const canvas = qs(island, '[data-canvas]');
            for (const width of [1440, 767, 320, 768]) {
                await setViewport({ width, height: 844 });
                const left = island.getBoundingClientRect().left;
                const inset = title.getBoundingClientRect().left - left;
                expect(inset).to.be.closeTo(width < 768 ? 8 : Math.min(width * 0.025, 24), 1);
                expect(canvas.getBoundingClientRect().left - left).to.be.closeTo(width < 768 ? 0 : inset, 1);
            }
        } finally {
            await setViewport(viewport);
        }
    });

    it('рендерит title и subtitle', async () => {
        const el = await fixture<TestEl>(html`<page-header title="My title" subtitle="sub"></page-header>`);
        expect(qs(shadow(el), '.title').textContent).to.equal('My title');
        expect(qs(shadow(el), '.subtitle').textContent).to.equal('sub');
    });

    it('держит действия и меню в половине ряда и сохраняет кнопки при смене ширины', async () => {
        await ensureTokensLoaded();
        let calls = 0;
        const el = await fixture<TestEl>(html`
            <page-header style="width:320px" title="Очень длинное название рабочего пространства">
                <button slot="actions" style="width:100px">Добавить</button>
                <button slot="actions" style="width:100px" @click=${() => calls++}>Настройки</button>
                <button slot="actions" disabled>Удалить</button>
            </page-header>
        `);
        const root = shadow(el);
        const title = qs(root, '.title');
        const actions = qs(root, '.actions');
        const trigger = qs(root, '.more');
        const button = qs(el, 'button:nth-child(2)');
        await waitUntil(() => !trigger.hidden, 'overflow trigger visible');
        expect(button.slot).to.equal('overflow');
        expect(trigger.offsetWidth).to.equal(32);
        expect(trigger.offsetHeight).to.equal(32);
        expect(qs(el, 'button:first-child').offsetHeight).to.equal(trigger.offsetHeight);
        expect(actions.offsetWidth).to.be.at.most(el.clientWidth / 2);
        const label = title.getBoundingClientRect();
        const buttons = actions.getBoundingClientRect();
        expect(label.right).to.be.at.most(buttons.left);
        expect(label.y + label.height / 2).to.be.closeTo(buttons.y + buttons.height / 2, 1);
        expect(el.scrollWidth).to.be.at.most(el.clientWidth);
        trigger.click();
        await waitUntil(() => button.offsetWidth > 0, 'menu open');
        expect(qs(el, 'button:last-child').disabled).to.equal(true);
        button.click();
        expect(calls).to.equal(1);
        await waitUntil(() => trigger.getAttribute('aria-expanded') === 'false', 'menu closed');
        el.style.width = '800px';
        await waitUntil(() => trigger.hidden, 'wide row');
        expect(button.slot).to.equal('actions');
        expect(button.offsetWidth).to.equal(100);
        el.style.width = '320px';
        await waitUntil(() => !trigger.hidden, 'narrow again');
        el.replaceChildren();
        await waitUntil(() => trigger.hidden, 'empty slot');
    });
});
