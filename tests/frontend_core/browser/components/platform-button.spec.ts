/**
 * platform-button + platform-switch + tag-input + glass-toast — простые
 * presentational компоненты UI Kit. Smoke + основные атрибуты.
 */

import { contrast } from '../helpers/contrast.js';
import { emulateMedia, sendKeys, sendMouse } from '@web/test-runner-commands';

import { describePointerThemes, whilePressed } from '../helpers/pointer.js';
import { fixture, html, expect, oneEvent } from '../helpers/render.js';
import { resetPlatformState, bootstrapTestBus } from '../helpers/reset.js';
import '@platform/lib/components/platform-button.js';
import '@platform/lib/components/platform-help-hint.js';
import '@platform/lib/components/platform-switch.js';
import '@platform/lib/components/tag-input.js';
import '@platform/lib/components/glass-toast.js';
import {ensureTokensLoaded, q, qs, qsa, settleAnimations, shadow, type TestEl} from '../helpers/dom.js';

describe('platform-button', () => {
    beforeEach(() => { resetPlatformState(); bootstrapTestBus(); });

    for (const attribute of ['aria-expanded', 'aria-pressed']) {
        it(`forwards ${attribute} only when provided`, async () => {
            const el = await fixture<TestEl>(html`<platform-button>Branches</platform-button>`);
            const button = qs(shadow(el), 'button');
            expect(button.hasAttribute(attribute)).to.equal(false);
            for (const value of ['false', 'true']) {
                el.setAttribute(attribute, value);
                await el.updateComplete;
                expect(button.getAttribute(attribute)).to.equal(value);
            }
            el.removeAttribute(attribute);
            await el.updateComplete;
            expect(button.hasAttribute(attribute)).to.equal(false);
        });
    }

    it('updates the actual control when the motion preference changes', async () => {
        await ensureTokensLoaded();
        const el = await fixture<TestEl>(html`<platform-button>Open</platform-button>`);
        const button = qs(shadow(el), 'button');
        const durations = () => getComputedStyle(button).transitionDuration.split(',').map(value => parseFloat(value));
        await emulateMedia({ reducedMotion: 'no-preference' });
        const normal = durations();
        expect(normal.some(value => value > 0)).to.be.true;
        try {
            await emulateMedia({ reducedMotion: 'reduce' });
            expect(durations().every(value => value === 0)).to.be.true;
            expect(getComputedStyle(button, '::before').animationName).to.equal('none');
        } finally {
            await emulateMedia({ reducedMotion: 'no-preference' });
        }
        expect(durations()).to.deep.equal(normal);
    });

    const filledActions = ['primary', 'secondary', 'danger', 'accent'];
    describePointerThemes(() => {
        for (const variant of [...filledActions, 'ghost', 'ghost-danger', 'accent-secondary']) {
            it(`${variant} distinguishes rest, hover and press without moving`, async function () {
                // The driver round trips must finish before another case takes over the pointer.
                this.timeout(10_000);
                const host = await fixture<TestEl>(html`<platform-button variant=${variant}>OK</platform-button>`);
                const filled = filledActions.includes(variant);
                const button = qs(shadow(host), 'button');
                const style = getComputedStyle(button);
                const bounds = button.getBoundingClientRect();
                const rest = style.backgroundColor;
                if (filled) {
                    expect(style.boxShadow).to.include('inset');
                    expect(contrast(style.color, rest)).to.be.at.least(4.5);
                } else {
                    expect(style.boxShadow).to.equal('none');
                }
                await sendMouse({ type: 'move', position: [Math.round(bounds.x + 8), Math.round(bounds.y + 8)] });
                const hover = style.backgroundColor;
                expect(hover).not.to.equal(rest);
                if (filled) expect(contrast(style.color, hover)).to.be.at.least(4.5);
                await whilePressed(() => {
                    expect(button.matches(':active')).to.be.true;
                    expect(style.backgroundColor).not.to.equal(hover);
                    expect(style.backgroundColor).not.to.equal(rest);
                    if (filled) expect(contrast(style.color, style.backgroundColor)).to.be.at.least(4.5);
                    expect(button.getBoundingClientRect().toJSON()).to.deep.equal(bounds.toJSON());
                });
                expect(style.backgroundColor).to.equal(hover);
            });
        }
    });

    it('retains a non-shadow press indicator and keyboard focus in forced colors', async () => {
        await ensureTokensLoaded();
        const host = await fixture<TestEl>(html`<platform-button>Run</platform-button>`);
        const button = qs(shadow(host), 'button');
        await emulateMedia({ forcedColors: 'active' });
        try {
            button.focus();
            const style = getComputedStyle(button);
            expect(style.borderStyle).to.equal('solid');
            const rect = button.getBoundingClientRect();
            await sendKeys({ down: 'Space' });
            try {
                expect(style.borderStyle).to.equal('dashed');
                expect(style.outlineStyle).to.equal('solid');
                expect(button.getBoundingClientRect().toJSON()).to.deep.equal(rect.toJSON());
            } finally {
                await sendKeys({ up: 'Space' });
            }
        } finally {
            await emulateMedia({ forcedColors: 'none' });
        }
    });

    it('shows keyboard focus during Space, with immediate press and a single activation', async () => {
        await ensureTokensLoaded();
        const el = await fixture<TestEl>(html`<platform-button secondary>Open</platform-button>`);
        const button = qs(shadow(el), 'button');
        const style = getComputedStyle(button);
        let activations = 0;
        el.addEventListener('click', () => { activations++; });
        button.focus();
        const rest = style.backgroundColor;
        await sendKeys({ down: 'Space' });
        try {
            expect(style.outlineStyle).to.equal('solid');
            expect(style.backgroundColor).not.to.equal(rest);
            expect(style.transitionDuration).to.equal('0s');
            expect(activations).to.equal(0);
        } finally {
            await sendKeys({ up: 'Space' });
        }
        expect(activations).to.equal(1);
    });

    it('default variant=primary', async () => {
        const el = await fixture<TestEl>(html`<platform-button>x</platform-button>`);
        expect(qs(shadow(el), 'button.primary')).to.exist;
    });

    it('disabled / loading блокируют button', async () => {
        const el = await fixture<TestEl>(html`<platform-button disabled>x</platform-button>`);
        expect(qs(shadow(el), 'button').disabled).to.be.true;
        const el2 = await fixture<TestEl>(html`<platform-button loading>x</platform-button>`);
        expect(qs(shadow(el2), 'button').disabled).to.be.true;
    });

    it('blocks repeats immediately and reveals a readable spinner only after the short response window', async () => {
        await ensureTokensLoaded();
        const host = await fixture<TestEl>(html`<platform-button>Save</platform-button>`);
        const root = shadow(host);
        const button = qs(root, 'button');
        const label = qs(root, 'slot');
        const width = button.offsetWidth;
        let calls = 0;
        host.addEventListener('click', () => calls++);
        host.loading = true;
        await host.updateComplete;
        const spinner = qs(root, 'platform-spinner');
        button.click();
        expect(calls).to.equal(0);
        expect(button.getAttribute('aria-busy')).to.equal('true');
        const steps = [...label.getAnimations(), ...spinner.getAnimations()];
        expect(steps.length).to.equal(2);
        for (const step of steps) {
            step.pause();
            step.currentTime = 50;
        }
        expect(getComputedStyle(spinner).opacity).to.equal('0');
        expect(getComputedStyle(label).opacity).to.equal('1');
        for (const step of steps) step.finish();
        expect(getComputedStyle(spinner).opacity).to.equal('1');
        expect(getComputedStyle(button).opacity).to.equal('1');
        expect(getComputedStyle(label).opacity).to.equal('0');
        expect(button.offsetWidth).to.equal(width);
        host.loading = false;
        await host.updateComplete;
        expect(root.querySelector('platform-spinner')).to.equal(null);
        expect(getComputedStyle(label).opacity).to.equal('1');
        button.click();
        expect(calls).to.equal(1);
    });

    it('keeps the rotating indicator inside a compact action without shifting the row', async () => {
        await ensureTokensLoaded();
        const el = await fixture<TestEl>(html`
            <platform-button icon-only density="compact" icon="refresh" aria-label="Refresh"></platform-button>
        `);
        const button = qs(shadow(el), 'button');
        const before = button.getBoundingClientRect();
        el.loading = true;
        await el.updateComplete;
        const spinner = qs(shadow(el), 'platform-spinner');
        await spinner.updateComplete;
        const image = qs(shadow(spinner), '.spinner-mark');
        expect(getComputedStyle(image).borderTopColor).to.equal(getComputedStyle(button).color);
        image.style.animation = 'none';
        image.style.transform = 'rotate(45deg)';
        expect(button.offsetWidth).to.equal(before.width);
        expect(button.offsetHeight).to.equal(before.height);
        expect(button.scrollWidth).to.equal(button.clientWidth);
        expect(button.scrollHeight).to.equal(button.clientHeight);
        expect(image.getBoundingClientRect().width).to.be.at.most(before.width);
    });

    it('variant=danger проставляет класс', async () => {
        const el = await fixture<TestEl>(html`<platform-button variant="danger">x</platform-button>`);
        expect(qs(shadow(el), 'button.danger')).to.exist;
    });

    it('boolean danger тоже выбирает danger-вариант', async () => {
        const el = await fixture<TestEl>(html`<platform-button danger>x</platform-button>`);
        expect(qs(shadow(el), 'button.danger')).to.exist;
    });

    it('ghost + danger выбирает ghost-danger (menu/toolbar destructive)', async () => {
        const el = await fixture<TestEl>(html`<platform-button variant="ghost" danger>x</platform-button>`);
        expect(q(shadow(el), 'button.ghost-danger')).to.exist;
        expect(q(shadow(el), 'button.danger')).to.equal(null);
    });

    it('block растягивает кнопку на ширину контейнера', async () => {
        const el = await fixture<TestEl>(html`<platform-button block variant="ghost">Menu item</platform-button>`);
        expect(el.hasAttribute('block')).to.equal(true);
        const button = qs(shadow(el), 'button');
        expect(button.classList.contains('ghost')).to.equal(true);
    });

    it('icon-only прокидывает accessible label во внутреннюю кнопку', async () => {
        const el = await fixture<TestEl>(html`
            <platform-button icon-only aria-label="Apply">
                <span>ok</span>
            </platform-button>
        `);
        const button = qs(shadow(el), 'button');
        expect(button.getAttribute('aria-label')).to.equal('Apply');
        expect(button.getAttribute('title')).to.equal('Apply');
    });

    it('keeps the shortcut on the focusable button without duplicating an enclosing hint', async () => {
        const hint = await fixture<TestEl>(html`
            <platform-help-hint summary="Step into">
                <platform-button icon-only icon="step-into" aria-label="Step into" aria-keyshortcuts="F11"></platform-button>
            </platform-help-hint>
        `);
        const control = qs(hint, 'platform-button');
        const button = qs(shadow(control), 'button');
        expect(button.getAttribute('aria-label')).to.equal('Step into');
        expect(button.getAttribute('aria-keyshortcuts')).to.equal('F11');
        expect(button.hasAttribute('title')).to.equal(false);
        control.removeAttribute('aria-keyshortcuts');
        await control.updateComplete;
        expect(button.hasAttribute('aria-keyshortcuts')).to.equal(false);
    });

    it('icon-only compact uses 32px chrome control size', async () => {
        const el = await fixture<TestEl>(html`
            <platform-button icon-only density="compact" aria-label="Action">
                <span>x</span>
            </platform-button>
        `);
        const height = qs(shadow(el), 'button').getBoundingClientRect().height;
        expect(height).to.be.closeTo(32, 1);
    });

    it('density="compact" applies compact padding to the inner button', async () => {
        const el = await fixture<TestEl>(html`<platform-button density="compact">x</platform-button>`);
        const cs = getComputedStyle(qs(shadow(el), 'button'));
        expect(cs.paddingTop).to.equal('6px');
        expect(cs.paddingRight).to.equal('12px');
        expect(cs.paddingLeft).to.equal(cs.paddingRight);
    });

    it('density="dense" applies dense padding to the inner button', async () => {
        const el = await fixture<TestEl>(html`<platform-button density="dense">x</platform-button>`);
        const cs = getComputedStyle(qs(shadow(el), 'button'));
        expect(cs.paddingTop).to.equal('4px');
        expect(cs.paddingRight).to.equal('10px');
        expect(cs.paddingLeft).to.equal(cs.paddingRight);
    });

    it('size attribute is rejected — use density instead', async () => {
        const el = await fixture<TestEl>(html`<platform-button>x</platform-button>`);
        expect(() => el.attributeChangedCallback('size', null, 'sm')).to.throw('density');
    });

    it('busy attribute is rejected — use loading instead', async () => {
        const el = await fixture<TestEl>(html`<platform-button>x</platform-button>`);
        expect(() => el.attributeChangedCallback('busy', null, '')).to.throw('loading');
    });
});

describe('platform-switch', () => {
    beforeEach(() => { resetPlatformState(); bootstrapTestBus(); });

    it('рендерится без ошибок', async () => {
        const el = await fixture<TestEl>(html`<platform-switch></platform-switch>`);
        expect(shadow(el)).to.exist;
    });
});

describe('tag-input', () => {
    beforeEach(() => { resetPlatformState(); bootstrapTestBus(); });

    it('distinguishes hover and press without moving the tag or deleting it before release', async function () {
        this.timeout(15_000);
        await ensureTokensLoaded();
        await sendMouse({ type: 'move', position: [0, 0] });
        const el = await fixture<TestEl>(html`<tag-input .tags=${['q4-plan', 'Mobile']}></tag-input>`);
        const root = shadow(el);
        const remove = qs(root, '.tag-remove');
        expect(getComputedStyle(qs(root, '.tag'), '::before').borderRadius).to.equal(getComputedStyle(remove).borderRadius);
        const icon = qs(remove, 'platform-icon');
        const box = remove.getBoundingClientRect();
        const style = getComputedStyle(icon);
        const rest = style.backgroundColor;
        await sendMouse({ type: 'move', position: [Math.round(box.x + box.width / 2), Math.round(box.y + box.height / 2)] });
        await settleAnimations(icon);
        expect(style.backgroundColor).not.to.equal(rest);
        await sendMouse({ type: 'down' });
        try {
            expect(style.boxShadow).not.to.equal('none');
            expect(remove.getBoundingClientRect().toJSON()).to.deep.equal(box.toJSON());
            expect(el.tags).to.deep.equal(['q4-plan', 'Mobile']);
        } finally {
            await sendMouse({ type: 'up' });
            await sendMouse({ type: 'move', position: [0, 0] });
        }
        expect(el.tags).to.deep.equal(['Mobile']);
        expect(root.activeElement).to.equal(qs(root, 'input'));
    });
});

describe('glass-toast', () => {
    beforeEach(() => { resetPlatformState(); bootstrapTestBus(); });

    it('рендерится с message', async () => {
        const el = await fixture<TestEl>(html`<glass-toast type="success" .message=${'Hello'} .duration=${0}></glass-toast>`);
        expect(shadow(el)).to.exist;
    });

    it('type=error: одна кнопка close, индикатор в span.icon (не вторая кнопка)', async () => {
        const el = await fixture<TestEl>(html`<glass-toast type="error" .message=${'Failed to switch provider'} .duration=${0}></glass-toast>`);
        const root = shadow(el);
        const closeButtons = qsa(root!, 'button.close');
        expect(closeButtons).to.have.length(1);
        const icon = qs(root!, '.icon');
        expect(icon).to.exist;
        expect(qs(icon, 'platform-icon').getAttribute('name')).to.equal('error');
        expect(qs(root, 'button.close platform-icon').getAttribute('name')).to.equal('close');
    });
});
