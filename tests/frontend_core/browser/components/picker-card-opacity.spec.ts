/**
 * Карточка выбора: выключенное состояние на общей непрозрачности,
 * выбор, клавиатура, пустые поля и свой отступ.
 */

import { fixture, fixtureCleanup, html, expect, elementUpdated } from '../helpers/render.js';
import { resetPlatformState, bootstrapTestBus } from '../helpers/reset.js';
import { executeServerCommand, setViewport } from '@web/test-runner-commands';
import { ensureTokensLoaded, shadow, type TestEl } from '../helpers/dom.js';
import '@platform/lib/components/layout/platform-island.js';
import '@platform/lib/components/platform-picker-card.js';

const SHOT = '/tmp/picker-card-opacity.png';

type Card = HTMLElement & {
    value: string;
    title: string;
    subtitle: string;
    disabled: boolean;
    selected: boolean;
    updateComplete: Promise<boolean>;
};

function readValue(event: Event): string {
    if (!(event instanceof CustomEvent)) throw new Error('picker event required');
    const detail: unknown = event.detail;
    if (typeof detail !== 'object' || detail === null) throw new Error('picker value required');
    if (!('value' in detail)) throw new Error('picker value required');
    const value = detail.value;
    if (typeof value !== 'string') throw new Error('picker value required');
    return value;
}

function isCard(el: Element): el is Card {
    return el instanceof HTMLElement
        && el.shadowRoot !== null
        && 'value' in el
        && typeof el.value === 'string'
        && 'updateComplete' in el
        && el.updateComplete instanceof Promise;
}

function card(title: string): Card {
    const found = [...document.querySelectorAll('platform-picker-card')].find((el) => {
        return isCard(el) && el.title === title;
    });
    if (found === undefined || !isCard(found)) throw new Error(`picker ${title} required`);
    return found;
}

function face(el: Card): HTMLElement {
    const node = shadow(el).querySelector('.picker-card');
    if (!(node instanceof HTMLElement)) throw new Error('picker face required');
    return node;
}

describe('platform picker card disabled opacity', function () {
    this.timeout(20_000);

    beforeEach(async () => {
        resetPlatformState();
        bootstrapTestBus();
        await ensureTokensLoaded();
        await setViewport({ width: 960, height: 820 });
        document.body.style.margin = '0';
        document.body.style.background = 'var(--bg-primary)';
    });

    afterEach(() => {
        fixtureCleanup();
    });

    it('выключенная карточка берёт общую непрозрачность и не выбирается', async () => {
        const picks: string[] = [];
        await fixture<TestEl>(html`
            <div style="padding:var(--space-6);">
                <span id="muted" style="display:none;opacity:var(--opacity-disabled);"></span>
                <platform-island data-shot="picker" style="display:block;width:520px;">
                    <div style="display:flex;flex-direction:column;gap:var(--space-4);">
                        <p style="margin:0;font-size:var(--text-xs);font-weight:var(--font-semibold);letter-spacing:var(--tracking-wide);color:var(--text-tertiary);text-transform:uppercase;">Шаблон</p>
                        <div style="display:grid;grid-template-columns:1fr 1fr;gap:var(--space-3);">
                            <platform-picker-card
                                title="Ассистент"
                                subtitle="Отвечает в чате"
                                icon="layers"
                                value="assistant"
                                selected
                                @select=${(event: Event) => { picks.push(readValue(event)); }}
                            ></platform-picker-card>
                            <platform-picker-card
                                title="Сценарий"
                                subtitle="Запуск по событию"
                                icon="plus"
                                value="scenario"
                                @select=${(event: Event) => { picks.push(readValue(event)); }}
                            ></platform-picker-card>
                            <platform-picker-card
                                title="Архив"
                                subtitle="Только просмотр"
                                icon="settings"
                                value="archive"
                                disabled
                                @select=${() => { throw new Error('disabled picker emitted select'); }}
                            ></platform-picker-card>
                            <platform-picker-card
                                title="Черновик"
                                subtitle="Не опубликован"
                                icon="search"
                                value="draft"
                                selected
                                disabled
                                @select=${() => { throw new Error('locked picker emitted select'); }}
                            ></platform-picker-card>
                        </div>
                    </div>
                </platform-island>
                <div style="position:absolute;left:-999px;top:0;width:280px;">
                    <platform-picker-card
                        title=""
                        value=""
                        @select=${(event: Event) => { picks.push(readValue(event)); }}
                    ></platform-picker-card>
                    <platform-picker-card
                        title="Длинное"
                        subtitle="Очень длинное описание шаблона, которое обязано перенестись на следующую строку внутри узкой карточки"
                        icon="layers"
                        value="long"
                        style="--platform-picker-card-padding:var(--space-3);"
                        @select=${(event: Event) => { picks.push(readValue(event)); }}
                    ></platform-picker-card>
                    <platform-picker-card
                        title="Без иконки"
                        subtitle="Только текст"
                        value="plain"
                        @select=${(event: Event) => { picks.push(readValue(event)); }}
                    ></platform-picker-card>
                </div>
            </div>
        `);

        const muted = document.querySelector('#muted');
        if (!(muted instanceof HTMLElement)) throw new Error('picker opacity probe required');
        const mutedOpacity = getComputedStyle(muted).opacity;
        const assistant = card('Ассистент');
        await elementUpdated(assistant);

        const island = document.querySelector('platform-island[data-shot="picker"]');
        if (!(island instanceof HTMLElement) || island.shadowRoot === null) throw new Error('picker island required');
        const content = island.shadowRoot.querySelector('.island-content');
        if (!(content instanceof HTMLElement)) throw new Error('island content required');
        expect(getComputedStyle(content).paddingTop).to.equal('24px');
        expect(getComputedStyle(content).paddingLeft).to.equal('24px');

        const box = island.getBoundingClientRect();
        if (box.width < 280 || box.height < 160 || box.top < 0 || box.bottom > window.innerHeight) {
            throw new Error(`picker clip ${box.x},${box.y} ${box.width}x${box.height}`);
        }
        await executeServerCommand('review-screenshot', {
            path: SHOT,
            x: box.x,
            y: box.y,
            width: box.width,
            height: box.height,
        });

        const assistantFace = face(assistant);
        const scenario = card('Сценарий');
        const archive = card('Архив');
        const draft = card('Черновик');
        expect(getComputedStyle(assistantFace).opacity).to.equal('1');
        expect(getComputedStyle(face(scenario)).opacity).to.equal('1');
        expect(getComputedStyle(face(archive)).opacity).to.equal(mutedOpacity);
        expect(getComputedStyle(face(draft)).opacity).to.equal(mutedOpacity);
        expect(getComputedStyle(face(archive)).cursor).to.equal('not-allowed');
        expect(getComputedStyle(assistantFace).paddingTop).to.equal('16px');
        expect(getComputedStyle(assistantFace).borderRadius).to.equal('20px');
        expect(assistantFace.getAttribute('aria-pressed')).to.equal('true');
        expect(assistantFace.getAttribute('aria-disabled')).to.equal('false');
        expect(assistantFace.getAttribute('role')).to.equal('button');
        expect(assistantFace.tabIndex).to.equal(0);
        expect(face(scenario).getAttribute('aria-pressed')).to.equal('false');
        expect(face(archive).getAttribute('aria-disabled')).to.equal('true');
        expect(face(archive).tabIndex).to.equal(-1);
        expect(archive.disabled).to.equal(true);
        expect(face(draft).getAttribute('aria-pressed')).to.equal('true');
        expect(face(draft).getAttribute('aria-disabled')).to.equal('true');
        expect(shadow(assistant).querySelector('platform-icon')?.getAttribute('name')).to.equal('layers');
        expect(shadow(assistant).querySelector('.picker-subtitle')?.textContent).to.equal('Отвечает в чате');

        face(archive).click();
        face(draft).click();
        face(draft).dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter', bubbles: true }));
        face(archive).dispatchEvent(new KeyboardEvent('keydown', { key: ' ', bubbles: true }));
        expect(picks).to.deep.equal([]);
        expect(archive.value).to.equal('archive');
        expect(draft.selected).to.equal(true);

        face(scenario).click();
        expect(picks).to.deep.equal(['scenario']);
        face(assistant).dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter', bubbles: true }));
        face(assistant).dispatchEvent(new KeyboardEvent('keydown', { key: ' ', bubbles: true }));
        expect(picks).to.deep.equal(['scenario', 'assistant', 'assistant']);

        const blank = card('');
        const blankFace = face(blank);
        expect(blankFace.querySelector('.picker-title')?.textContent).to.equal('');
        expect(blankFace.querySelector('.picker-subtitle')).to.equal(null);
        expect(blank.shadowRoot?.querySelector('platform-icon')).to.equal(null);
        expect(blankFace.querySelector('.picker-icon')).to.not.equal(null);
        blankFace.click();
        expect(picks).to.deep.equal(['scenario', 'assistant', 'assistant', '']);

        const long = card('Длинное');
        const subtitle = face(long).querySelector('.picker-subtitle');
        if (!(subtitle instanceof HTMLElement)) throw new Error('long subtitle required');
        expect(getComputedStyle(subtitle).wordBreak).to.equal('break-word');
        expect(subtitle.scrollHeight).to.be.greaterThan(subtitle.clientHeight === 0 ? 0 : 20);
        expect(getComputedStyle(face(long)).paddingTop).to.equal('12px');

        const plain = card('Без иконки');
        expect(shadow(plain).querySelector('platform-icon')).to.equal(null);
        expect(face(plain).querySelector('.picker-icon')).to.not.equal(null);
        face(plain).dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true }));
        expect(picks).to.deep.equal(['scenario', 'assistant', 'assistant', '']);
        face(plain).click();
        expect(picks[picks.length - 1]).to.equal('plain');
    });
});
