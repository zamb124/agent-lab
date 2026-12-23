/**
 * Числовое поле: отключённое поле с отдельным цветом,
 * кнопки уменьшения и увеличения, шаг, пустое значение, ноль и ошибка.
 */

import { fixture, fixtureCleanup, html, expect, elementUpdated, waitUntil } from '../helpers/render.js';
import { resetPlatformState, bootstrapTestBus } from '../helpers/reset.js';
import { CoreEvents, getPlatformBus } from '@platform/lib/events/index.js';
import { setDefaultI18nNamespace } from '@platform/lib/utils/i18n-namespace.js';
import { executeServerCommand, setViewport } from '@web/test-runner-commands';
import { ensureTokensLoaded, shadow, type TestEl } from '../helpers/dom.js';
import platformRu from '../../../../core/i18n/translations/ru/platform.json' with { type: 'json' };
import '@platform/lib/components/layout/platform-island.js';
import '@platform/lib/components/fields/platform-field.js';

const SHOT = '/tmp/field-number-opacity.png';

type Field = HTMLElement & {
    value: number | string | null;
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

function isField(el: Element): el is Field {
    return el instanceof HTMLElement
        && el.shadowRoot !== null
        && 'value' in el
        && 'updateComplete' in el
        && el.updateComplete instanceof Promise;
}

function field(label: string): Field {
    const el = document.querySelector(`platform-field[label="${label}"]`);
    if (el === null || !isField(el)) throw new Error(`field ${label} required`);
    return el;
}

function numberRoot(el: Field): ShadowRoot {
    const control = shadow(el).querySelector('platform-field-number');
    if (!(control instanceof HTMLElement)) throw new Error('number control required');
    return shadow(control);
}

function pill(el: Field): HTMLElement {
    const shell = shadow(el).querySelector('platform-field-shell');
    if (!(shell instanceof HTMLElement)) throw new Error('field shell required');
    const box = shadow(shell).querySelector('fieldset.field-pill');
    if (!(box instanceof HTMLElement)) throw new Error('field pill required');
    return box;
}

function spin(el: Field, kind: 'up' | 'down'): HTMLButtonElement {
    const button = numberRoot(el).querySelector(`.field-pill-number-spin-btn-${kind}`);
    if (!(button instanceof HTMLButtonElement)) throw new Error(`spin ${kind} required`);
    return button;
}

function inputOf(el: Field): HTMLInputElement {
    const input = numberRoot(el).querySelector('input.field-pill-number-input');
    if (!(input instanceof HTMLInputElement)) throw new Error('number input required');
    return input;
}

function shown(el: Field): string {
    const node = numberRoot(el).querySelector('.field-pill-readonly-text, .field-pill-empty');
    if (!(node instanceof HTMLElement) || node.textContent === null) throw new Error('number text required');
    return node.textContent;
}

describe('field number disabled opacity', function () {
    this.timeout(20_000);

    beforeEach(async () => {
        resetPlatformState();
        setDefaultI18nNamespace('platform');
        bootstrapTestBus();
        seedPlatform();
        await ensureTokensLoaded();
        await setViewport({ width: 900, height: 860 });
        document.body.style.margin = '0';
        document.body.style.background = 'var(--bg-primary)';
    });

    afterEach(() => {
        fixtureCleanup();
    });

    it('отключённое поле использует цвет текста без снижения непрозрачности', async () => {
        await fixture<TestEl>(html`
            <div style="padding:var(--space-6);">
                <span id="muted" style="display:none;color:var(--text-disabled);"></span>
                <style>
                    platform-field { display: block; }
                </style>
                <platform-island data-shot="stock" style="display:block;width:440px;">
                    <div style="display:flex;flex-direction:column;gap:var(--space-4);">
                        <p style="margin:0;font-size:var(--text-xs);font-weight:var(--font-semibold);letter-spacing:var(--tracking-wide);color:var(--text-tertiary);text-transform:uppercase;">Позиция</p>
                        <platform-field label="Количество" type="integer" mode="edit" .value=${12}></platform-field>
                        <platform-field label="Вес, кг" type="number" mode="edit" .value=${1.5}></platform-field>
                        <platform-field label="Резерв" type="integer" mode="edit" disabled .value=${4}></platform-field>
                        <platform-field label="Остаток" type="integer" mode="view" .value=${0}></platform-field>
                        <platform-field label="Порог" type="integer" mode="view"></platform-field>
                    </div>
                </platform-island>
                <div style="position:absolute;left:-999px;top:0;width:320px;">
                    <platform-field label="Пустое целое" type="integer" mode="edit"></platform-field>
                    <platform-field label="Пустой вес" type="number" mode="edit"></platform-field>
                    <platform-field label="Шаг" type="integer" mode="edit" pill-density="compact" .value=${2}></platform-field>
                    <platform-field label="Плотное" type="integer" mode="edit" pill-density="dense" disabled .value=${9}></platform-field>
                    <platform-field label="Брак" type="integer" mode="edit" disabled .value=${-1} error="Меньше нуля"></platform-field>
                </div>
            </div>
        `);

        const muted = document.querySelector('#muted');
        if (!(muted instanceof HTMLElement)) throw new Error('field opacity probe required');
        const expectDisabledTone = (box: HTMLElement) => {
            expect(getComputedStyle(box).opacity).to.equal('1');
            expect(getComputedStyle(box).color).to.equal(getComputedStyle(muted).color);
        };
        const quantity = field('Количество');
        await elementUpdated(quantity);
        await waitUntil(
            () => {
                const label = spin(quantity, 'up').getAttribute('aria-label');
                return label === 'Increase' || label === 'Увеличить';
            },
            'number field i18n',
            { timeout: 5000 },
        );
        seedPlatform();
        await waitUntil(
            () => spin(quantity, 'up').getAttribute('aria-label') === 'Увеличить'
                && shown(field('Порог')) === 'Не задано',
            'number field ru',
            { timeout: 3000 },
        );

        const island = document.querySelector('platform-island[data-shot="stock"]');
        if (!(island instanceof HTMLElement) || island.shadowRoot === null) throw new Error('field island required');
        const content = island.shadowRoot.querySelector('.island-content');
        if (!(content instanceof HTMLElement)) throw new Error('island content required');
        // При 900 px адаптивный отступ острова равен 2.5vw, при 1200 px достигает потолка.
        expect(getComputedStyle(content).paddingTop).to.equal('22.5px');
        expect(getComputedStyle(content).paddingLeft).to.equal('22.5px');
        await setViewport({ width: 1200, height: 860 });
        expect(getComputedStyle(content).paddingTop).to.equal('24px');
        expect(getComputedStyle(content).paddingLeft).to.equal('24px');
        await setViewport({ width: 900, height: 860 });

        const box = island.getBoundingClientRect();
        if (box.width < 280 || box.height < 160 || box.top < 0 || box.bottom > window.innerHeight) {
            throw new Error(`field clip ${box.x},${box.y} ${box.width}x${box.height}`);
        }
        await executeServerCommand('review-screenshot', {
            path: SHOT,
            x: box.x,
            y: box.y,
            width: box.width,
            height: box.height,
        });

        const reserve = field('Резерв');
        const reservePill = pill(reserve);
        const reserveUp = spin(reserve, 'up');
        const reserveDown = spin(reserve, 'down');
        const reserveInput = inputOf(reserve);
        expect(reservePill.classList.contains('field-pill--disabled')).to.equal(true);
        expectDisabledTone(reservePill);
        expect(getComputedStyle(reserveUp).opacity).to.equal('1');
        expect(getComputedStyle(reserveDown).opacity).to.equal('1');
        expect(getComputedStyle(reserveInput).opacity).to.equal('1');
        expect(reserveUp.disabled).to.equal(true);
        expect(reserveDown.disabled).to.equal(true);
        expect(reserveInput.disabled).to.equal(true);
        expect(getComputedStyle(reserveUp).cursor).to.equal('not-allowed');
        expect(reserveUp.getAttribute('aria-label')).to.equal('Увеличить');
        expect(reserveDown.getAttribute('aria-label')).to.equal('Уменьшить');
        expect(reserveDown.querySelector('platform-icon')?.getAttribute('name')).to.equal('minus');
        expect(reserveUp.querySelector('platform-icon')?.getAttribute('name')).to.equal('plus');
        const minus = reserveDown.getBoundingClientRect();
        const plus = reserveUp.getBoundingClientRect();
        expect(minus.top).to.equal(plus.top);
        expect(minus.right).to.be.lessThan(plus.left);
        expect(minus.width).to.be.at.least(24);
        expect(reserve.value).to.equal(4);

        const openPill = pill(quantity);
        expect(getComputedStyle(openPill).opacity).to.equal('1');
        expect(spin(quantity, 'up').disabled).to.equal(false);
        expect(inputOf(quantity).disabled).to.equal(false);
        expect(quantity.value).to.equal(12);

        const weight = field('Вес, кг');
        expect(weight.value).to.equal(1.5);
        expect(inputOf(weight).step).to.equal('any');
        expect(inputOf(quantity).step).to.equal('1');

        expect(shown(field('Остаток'))).to.equal('0');
        expect(numberRoot(field('Остаток')).querySelector('.field-pill-number-spin')).to.equal(null);
        expect(shown(field('Порог'))).to.equal('Не задано');

        const dense = field('Плотное');
        if (matchMedia('(pointer: coarse), (hover: none)').matches) {
            for (const target of [quantity, dense]) {
                const box = pill(target).getBoundingClientRect();
                expect(box.height).to.equal(48);
                for (const direction of ['up', 'down'] as const) {
                    const button = spin(target, direction).getBoundingClientRect();
                    expect(button.width).to.equal(48);
                    expect(button.height).to.equal(box.height);
                    expect(button.top).to.equal(box.top);
                }
            }
        }
        expect(pill(dense).classList.contains('field-pill--dense')).to.equal(true);
        expect(pill(dense).classList.contains('field-pill--compact')).to.equal(true);
        expectDisabledTone(pill(dense));
        expect(getComputedStyle(spin(dense, 'up')).opacity).to.equal('1');
        expect(pill(field('Шаг')).classList.contains('field-pill--compact')).to.equal(true);
        expect(pill(field('Шаг')).classList.contains('field-pill--dense')).to.equal(false);

        const broken = field('Брак');
        const brokenShell = shadow(broken).querySelector('platform-field-shell');
        if (!(brokenShell instanceof HTMLElement)) throw new Error('broken shell required');
        const alert = shadow(brokenShell).querySelector('.field-pill-message');
        if (!(alert instanceof HTMLElement)) throw new Error('field error required');
        expect(alert.getAttribute('role')).to.equal('alert');
        expect(alert.textContent).to.equal('Меньше нуля');
        expect(getComputedStyle(alert).opacity).to.equal('1');
        expectDisabledTone(pill(broken));

        reserveUp.click();
        reserveDown.click();
        expect(reserve.value).to.equal(4);

        spin(quantity, 'up').click();
        await elementUpdated(quantity);
        expect(quantity.value).to.equal(13);
        spin(quantity, 'down').click();
        await elementUpdated(quantity);
        expect(quantity.value).to.equal(12);
        spin(quantity, 'down').click();
        await elementUpdated(quantity);
        expect(quantity.value).to.equal(11);

        spin(weight, 'up').click();
        await elementUpdated(weight);
        expect(weight.value).to.equal(1.6);
        spin(weight, 'down').click();
        await elementUpdated(weight);
        expect(weight.value).to.equal(1.5);
        spin(weight, 'down').click();
        await elementUpdated(weight);
        expect(weight.value).to.equal(1.4);
        weight.value = 1.25;
        await elementUpdated(weight);
        spin(weight, 'up').click();
        await elementUpdated(weight);
        expect(weight.value).to.equal(1.35);
        inputOf(weight).dispatchEvent(new KeyboardEvent('keydown', { key: 'ArrowDown', bubbles: true }));
        await elementUpdated(weight);
        expect(weight.value).to.equal(1.25);

        const emptyInt = field('Пустое целое');
        expect(emptyInt.value).to.equal(null);
        spin(emptyInt, 'up').click();
        await elementUpdated(emptyInt);
        expect(emptyInt.value).to.equal(1);
        spin(emptyInt, 'down').click();
        await elementUpdated(emptyInt);
        expect(emptyInt.value).to.equal(0);
        spin(emptyInt, 'down').click();
        await elementUpdated(emptyInt);
        expect(emptyInt.value).to.equal(-1);

        const emptyWeight = field('Пустой вес');
        spin(emptyWeight, 'up').click();
        await elementUpdated(emptyWeight);
        expect(emptyWeight.value).to.equal(0.1);
        spin(emptyWeight, 'up').click();
        await elementUpdated(emptyWeight);
        expect(emptyWeight.value).to.equal(0.2);
        spin(emptyWeight, 'up').click();
        await elementUpdated(emptyWeight);
        expect(emptyWeight.value).to.equal(0.3);
    });

    it('неизвестная плотность падает', async () => {
        const bad = document.createElement('platform-field');
        bad.setAttribute('type', 'integer');
        bad.setAttribute('pill-density', 'weird');
        document.body.appendChild(bad);
        let thrown: unknown = null;
        if (!('updateComplete' in bad) || !(bad.updateComplete instanceof Promise)) {
            bad.remove();
            throw new Error('field update required');
        }
        try {
            await bad.updateComplete;
        } catch (error) {
            thrown = error;
        }
        bad.remove();
        if (!(thrown instanceof Error) || !thrown.message.includes('pillDensity')) {
            throw new Error('bad density must throw');
        }
    });
});
