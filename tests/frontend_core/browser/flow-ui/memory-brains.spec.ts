/**
 * Мозг памяти в шапке чата: кластер банков, сливание и разворачивание, пульс активности,
 * панель с живым графом использованной памяти и лентой событий. Всё самодостаточно
 * из memory_banks + A2A-событий — работает во всех вариантах чата.
 */

import { elementUpdated, expect, fixture, fixtureCleanup, html } from '../helpers/render.js';
import '@platform/lib/flow-ui/components/flow-ui-memory-brains.js';
import type { FlowUiMemoryBrains } from '@platform/lib/flow-ui/components/flow-ui-memory-brains.js';

const BANKS = [
    { namespace: 'agent-memory', name: 'Память агента' },
    { namespace: 'client-memory', name: 'Память клиента' },
];

const EVENTS = [
    {
        id: 'e1', kind: 'recall' as const, namespace: 'agent-memory', namespaces: ['agent-memory', 'client-memory'], hitCount: 2, writtenCount: 0,
        entities: [
            { name: 'Решение по закупке', entityType: 'fact' },
            { name: 'Поставщик Луч', entityType: 'company' },
        ],
        channels: ['text'],
    },
    {
        id: 'e2', kind: 'retain' as const, namespace: 'agent-memory', namespaces: [], hitCount: 0, writtenCount: 1,
        entities: [], channels: [],
    },
    {
        id: 'e3', kind: 'recall' as const, namespace: 'client-memory', namespaces: ['agent-memory', 'client-memory'], hitCount: 1, writtenCount: 0,
        entities: [{ name: 'Клиент Иван', entityType: 'person' }],
        channels: ['semantic'],
    },
];

async function brainsFixture(banks = BANKS, events = EVENTS): Promise<FlowUiMemoryBrains> {
    const el = await fixture<FlowUiMemoryBrains>(html`<flow-ui-memory-brains .banks=${banks} .events=${events} locale="ru"></flow-ui-memory-brains>`);
    await elementUpdated(el);
    return el;
}

describe('flow-ui-memory-brains', () => {
    afterEach(() => fixtureCleanup());

    it('пустые банки — ничего не рендерится', async () => {
        const el = await brainsFixture([], []);
        expect(el.shadowRoot!.querySelector('.brain-btn')).to.equal(null);
    });

    it('каждый банк — свой мозг в кластере', async () => {
        const el = await brainsFixture();
        const buttons = el.shadowRoot!.querySelectorAll('.brain-btn');
        expect(buttons).to.have.length(2);
        expect(buttons[0]!.getAttribute('title')).to.equal('Память агента');
        expect(buttons[1]!.getAttribute('title')).to.equal('Память клиента');
    });

    it('бейдж счётчика событий на активном банке', async () => {
        const el = await brainsFixture();
        const buttons = el.shadowRoot!.querySelectorAll('.brain-btn');
        const badge0 = buttons[0]!.querySelector('.badge');
        const badge1 = buttons[1]!.querySelector('.badge');
        // recall — один логический на сессию (namespaces обоих банков): e1 и e3
        // разделяют оба мозга; retain e2 — per-bank. agent-memory: 3, client-memory: 2.
        expect(badge0?.textContent).to.equal('3');
        expect(badge1?.textContent).to.equal('2');
    });

    it('клик по мозгу открывает панель с графом использованных записей', async () => {
        const el = await brainsFixture();
        const button = el.shadowRoot!.querySelector<HTMLButtonElement>('.brain-btn')!;
        button.click();
        await elementUpdated(el);
        const panel = el.shadowRoot!.querySelector('.panel');
        expect(panel, 'панель видна').to.not.equal(null);
        expect(panel!.textContent).to.contain('Память агента');
        // граф: использованные сущности светятся пузырями с именами
        const svgText = panel!.querySelector('.graph-svg')?.textContent ?? '';
        expect(svgText).to.contain('Решение по закупке');
        expect(svgText).to.contain('Поставщик Луч');
        // лента активности
        const feed = panel!.querySelector('.feed');
        expect(feed?.textContent).to.contain('Активность памяти');
    });

    it('клик по второму мозгу переключает панель на его банк', async () => {
        const el = await brainsFixture();
        const buttons = el.shadowRoot!.querySelectorAll<HTMLButtonElement>('.brain-btn');
        buttons[1]!.click();
        await elementUpdated(el);
        const panel = el.shadowRoot!.querySelector('.panel');
        expect(panel!.textContent).to.contain('Память клиента');
        const svgText = panel!.querySelector('.graph-svg')?.textContent ?? '';
        expect(svgText).to.contain('Клиент Иван');
        // recall компани-вайд и разделяемый: общие записи честно видны в панели
        // каждого банка — различие банков только в retain-записях
        expect(svgText).to.contain('Решение по закупке');
    });

    it('keeps memory controls inside the safe area and restores focus after Escape', async () => {
        const el = await brainsFixture();
        el.style.setProperty('--platform-safe-top', '62px');
        el.style.setProperty('--platform-safe-bottom', '34px');
        const root = el.shadowRoot!;
        const trigger = root.querySelector<HTMLButtonElement>('.brain-btn')!;
        trigger.click();
        await elementUpdated(el);
        const close = root.querySelector<HTMLButtonElement>('.close-btn')!;
        const panel = root.querySelector<HTMLElement>('.panel')!;
        expect(close.getAttribute('aria-label')).to.equal('Закрыть');
        expect(close.getBoundingClientRect().top).to.be.at.least(62);
        expect(getComputedStyle(panel).paddingBottom).to.equal('34px');
        expect(root.activeElement).to.equal(close);
        close.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true }));
        await elementUpdated(el);
        expect(root.querySelector('.panel')).to.equal(null);
        expect(root.activeElement).to.equal(trigger);
    });

    it('повторный клик по тому же мозгу закрывает панель', async () => {
        const el = await brainsFixture();
        const button = el.shadowRoot!.querySelector<HTMLButtonElement>('.brain-btn')!;
        button.click();
        await elementUpdated(el);
        button.click();
        await elementUpdated(el);
        expect(el.shadowRoot!.querySelector('.panel')).to.equal(null);
    });

    it('банк без событий — панель с честным пустым состоянием', async () => {
        const el = await brainsFixture([{ namespace: 'fresh', name: 'Свежий банк' }], []);
        el.shadowRoot!.querySelector<HTMLButtonElement>('.brain-btn')!.click();
        await elementUpdated(el);
        const empty = el.shadowRoot!.querySelector('.empty-graph');
        expect(empty, 'пустое состояние').to.not.equal(null);
        expect(empty!.textContent).to.contain('не использовалась');
    });

    it('панель уходит в top layer и не клипуется transformed/overflow-контейнером чата', async () => {
        const wrapper = await fixture<HTMLElement>(html`<div style="transform:translateY(90px);height:120px;overflow:hidden">
            <flow-ui-memory-brains .banks=${BANKS} .events=${EVENTS} locale="ru"></flow-ui-memory-brains>
        </div>`);
        const el = wrapper.querySelector<FlowUiMemoryBrains>('flow-ui-memory-brains');
        expect(el).to.not.equal(null);
        await elementUpdated(el!);
        el!.shadowRoot!.querySelector<HTMLButtonElement>('.brain-btn')!.click();
        await elementUpdated(el!);
        const layer = el!.shadowRoot!.querySelector<HTMLElement>('.memory-layer');
        const panel = el!.shadowRoot!.querySelector<HTMLElement>('.panel');
        const head = el!.shadowRoot!.querySelector<HTMLElement>('.panel-head');
        expect(layer?.matches(':popover-open'), 'native popover open').to.equal(true);
        const panelBox = panel!.getBoundingClientRect();
        const headBox = head!.getBoundingClientRect();
        expect(panelBox.top).to.be.closeTo(0, 1);
        expect(headBox.top).to.be.at.least(panelBox.top - 1);
        expect(headBox.height).to.be.greaterThan(45);
        expect(panelBox.bottom).to.be.at.most(window.innerHeight + 1);
    });

    it('публикация ведёт к первоисточнику и не открывает пространство NETWORKLE', async () => {
        const namespace = 'publication:ru-law';
        const el = await brainsFixture([{ namespace, name: 'Трудовое право' }], []);
        el.networkleHref = ns => `/networkle/graph?ns=${ns}`;
        const url = 'https://example.org/doc';
        el.events = [{
            id: 'ref', kind: 'recall', durationMs: 24, namespace, namespaces: [namespace], hitCount: 1, writtenCount: 0,
            channels: ['text'], entities: [{ name: 'Example', entityType: 'reference', score: 1, sourceUrl: url }],
        }];
        await elementUpdated(el);
        el.shadowRoot!.querySelector<HTMLButtonElement>('.brain-btn')!.click();
        await elementUpdated(el);
        expect(el.shadowRoot!.querySelector('.networkle-link')).to.equal(null);
        expect(el.shadowRoot!.querySelector<HTMLAnchorElement>('.feed-names a')?.href).to.equal(url);
        expect(el.shadowRoot!.querySelector('.panel-sub')?.textContent).to.contain('только чтение');
    });

    it('networkle-ссылка только когда профиль её передал', async () => {
        const el = await brainsFixture();
        el.networkleHref = (ns: string) => `/networkle/graph?ns=${ns}`;
        el.shadowRoot!.querySelector<HTMLButtonElement>('.brain-btn')!.click();
        await elementUpdated(el);
        const link = el.shadowRoot!.querySelector<HTMLAnchorElement>('.networkle-link');
        expect(link?.href).to.contain('/networkle/graph?ns=agent-memory');
    });
});
