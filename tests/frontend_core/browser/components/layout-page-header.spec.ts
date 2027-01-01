/**
 * page-header: title/subtitle в in-flow шапке страницы.
 * На телефоне заголовок, действия и меню делят одну строку.
 */

import { setViewport } from '@web/test-runner-commands';
import '@platform/lib/components/layout/platform-island.js';
import { fixture, html, expect, waitUntil, nextFrame } from '../helpers/render.js';
import { expectToolbarGeometry } from '../helpers/control-geometry.js';
import { resetPlatformState, bootstrapTestBus } from '../helpers/reset.js';
import '@platform/lib/components/layout/page-header.js';
import '@platform/lib/components/platform-button.js';
import { ensureTokensLoaded, qs, shadow, type TestEl } from '../helpers/dom.js';

describe('page-header', function () {
    const actionSize = matchMedia('(pointer: coarse), (hover: none)').matches ? 48 : 32;
    this.timeout(15_000);
    beforeEach(() => { resetPlatformState(); bootstrapTestBus(); });

    it('aligns mixed action densities in wide headers', async () => {
        await ensureTokensLoaded();
        const el = await fixture<TestEl>(html`
            <page-header title="Задачи" style="width:1100px">
                <button slot="actions">Печать</button>
                <platform-button slot="actions" icon="plus" aria-label="Создать"></platform-button>
                <platform-button slot="actions" icon-only density="compact" icon="list" aria-label="Список"></platform-button>
                <a slot="actions" href="#back">Назад</a>
            </page-header>
        `);
        await nextFrame();
        expectToolbarGeometry([
            qs(el, 'a'), qs(el, 'button'),
            ...Array.from(el.querySelectorAll('platform-button'), btn => qs(shadow(btn), 'button')),
        ]);
        el.style.width = '320px';
        await waitUntil(() => qs(el, 'a').slot === 'overflow', 'link moved into menu');
        expect(getComputedStyle(qs(el, 'a')).borderRadius).to.equal('8px');
        el.style.width = '1100px';
        await waitUntil(() => qs(el, 'a').slot === 'actions', 'link restored');
        expect(getComputedStyle(qs(el, 'a')).borderRadius).to.equal('9999px');
    });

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
                if (width < 768) expect(getComputedStyle(qs(header, '.title')).fontSize).to.equal('20px');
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

    it('wraps a record title alongside its actions, including in a narrow desktop panel', async () => {
        await ensureTokensLoaded();
        const host = await fixture<TestEl>(html`
            <page-header style="width:358px" title="Quarterly target moved to 420 units">
                <platform-button slot="actions" icon="check" aria-label="Save"></platform-button>
                <platform-button slot="actions" icon="close" aria-label="Cancel"></platform-button>
                <platform-button slot="actions" icon="trash" aria-label="Delete"></platform-button>
            </page-header>`);
        const root = shadow(host);
        const title = qs(root, '.title');
        const actions = qs(root, '.actions');
        await document.fonts.ready;
        await nextFrame();
        expect(title.scrollWidth).to.be.at.most(title.clientWidth + 1);
        expect(title.scrollHeight).to.be.at.most(title.clientHeight + 1);
        expect(title.getBoundingClientRect().right).to.be.at.most(actions.getBoundingClientRect().left);
        const line = parseFloat(getComputedStyle(title).lineHeight);
        expect(title.clientHeight).to.be.greaterThan(line * 1.5);
        host.title = 'Я'.repeat(256);
        await host.updateComplete;
        expect(title.clientHeight).to.be.at.most(Math.ceil(line * 3));
        expect(host.scrollWidth).to.be.at.most(host.clientWidth);
        host.title = 'Заказ';
        await host.updateComplete;
        expect(title.clientHeight).to.be.closeTo(line, 1);
    });

    it('folds long descriptions only on a narrow header and restores the full text on demand', async () => {
        await ensureTokensLoaded();
        const header = await fixture<TestEl>(html`
            <page-header style="width:300px" title="Каталог"
                subtitle=${'Настройки товаров и способов доставки. '.repeat(5)}>
            </page-header>`);
        const root = shadow(header);
        const text = qs(root, '#description');
        const toggle = qs(root, '.description-toggle');
        await waitUntil(() => toggle.clientHeight > 0);
        expect(text.clientHeight).to.be.lessThan(24);
        toggle.click();
        await waitUntil(() => toggle.getAttribute('aria-expanded') === 'true');
        expect(text.clientHeight).to.equal(text.scrollHeight);
        header.style.width = '940px';
        await waitUntil(() => toggle.clientHeight === 0);
        expect(text.clientHeight).to.equal(text.scrollHeight);
        header.setAttribute('subtitle', 'Два товара');
        header.style.width = '300px';
        await waitUntil(() => text.textContent === 'Два товара' && toggle.clientHeight === 0);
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
        expect(trigger.offsetWidth).to.equal(actionSize);
        expect(trigger.offsetHeight).to.equal(actionSize);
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

    it('compacts named commands by container width and restores menu labels without slot churn', async () => {
        await ensureTokensLoaded();
        const el = await fixture<TestEl>(html`
            <page-header style="width:320px" title="Библиотека навыков">
                <platform-button slot="actions" icon="plus" aria-label="Создать навык"></platform-button>
                <platform-button slot="actions" icon="upload" aria-label="Импортировать"></platform-button>
                <button slot="actions" style="width:180px">Настройки доступа</button>
            </page-header>
        `);
        const create = qs(el, 'platform-button');
        const command = qs(shadow(create), 'button');
        const label = qs(shadow(create), '.command-label');
        const more = qs(shadow(el), '.more');
        const extra = qs(el, 'button');
        await waitUntil(() => extra.slot === 'overflow');
        expect(create.slot).to.equal('actions');
        expect(command.offsetWidth).to.equal(actionSize);
        expect(command.offsetHeight).to.equal(actionSize);
        expect(label.offsetWidth).to.equal(0);
        expect(command.getAttribute('aria-label')).to.equal('Создать навык');
        expect(command.title).to.equal('Создать навык');
        create.loading = true;
        await create.updateComplete;
        expect(command.offsetWidth).to.equal(actionSize);
        expect(command.disabled).to.equal(true);
        create.loading = false;
        await create.updateComplete;
        const moves: MutationRecord[] = [];
        const observer = new MutationObserver(records => moves.push(...records));
        observer.observe(extra, { attributes: true, attributeFilter: ['slot'] });
        el.style.width = '340px';
        await nextFrame();
        await nextFrame();
        observer.disconnect();
        expect(moves).to.have.length(0);
        el.style.width = actionSize === 48 ? '224px' : '168px';
        const upload = qs(el, '[icon="upload"]');
        await waitUntil(() => upload.slot === 'overflow');
        more.click();
        await waitUntil(() => qs(shadow(upload), '.command-label').offsetWidth > 0);
        expect(qs(shadow(upload), 'button').matches(':focus')).to.equal(true);
        more.click();
        el.style.width = '1080px';
        await waitUntil(() => more.hidden);
        expect(label.offsetWidth).to.be.greaterThan(0);
        expect(upload.slot).to.equal('actions');
    });

    it('keeps long commands legible and the title clear when the menu opens', async () => {
        await ensureTokensLoaded();
        const el = await fixture<TestEl>(html`
            <page-header style="width:260px" title="Документы отдела продаж">
                <platform-button slot="actions" icon="plus" aria-label="Создать"></platform-button>
                <platform-button slot="actions" icon="upload" aria-label="Загрузить"></platform-button>
                <platform-button slot="actions" icon="settings" disabled aria-label="Права"></platform-button>
                <platform-button slot="actions" icon="copy" aria-label="Скопировать ссылку для участников пространства"></platform-button>
                <platform-button slot="more" icon="refresh" aria-label="Обновить"></platform-button>
            </page-header>
        `);
        const root = shadow(el);
        const trigger = qs(root, '.more');
        const copy = qs(el, '[icon="copy"]');
        await waitUntil(() => copy.slot === 'overflow');
        trigger.click();
        const command = qs(shadow(copy), 'button');
        const refresh = qs(shadow(qs(el, '[icon="refresh"]')), 'button');
        const first = qs(shadow(qs(el, 'platform-button[slot="overflow"]:not([disabled])')), 'button');
        await waitUntil(() => command.offsetWidth > 0 && first.matches(':focus'));
        await nextFrame();
        await nextFrame();
        const rect = command.getBoundingClientRect();
        const other = refresh.getBoundingClientRect();
        expect(rect.width).to.be.closeTo(other.width, 1);
        expect(rect.bottom).to.be.at.most(other.top);
        expect(qs(root, '.overflow').getBoundingClientRect().top).to.be.at.least(
            qs(root, '.title').getBoundingClientRect().bottom - 1,
        );
        expect(command.scrollWidth).to.be.at.most(command.clientWidth);
        expect(command.scrollHeight).to.be.at.most(command.clientHeight);
        expect(qs(shadow(copy), '.command-label').offsetHeight).to.be.greaterThan(0);
        trigger.click();
    });
});
