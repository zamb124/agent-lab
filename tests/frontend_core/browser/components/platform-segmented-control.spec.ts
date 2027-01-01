/**
 * platform-segmented-control — selection, keyboard focus and independent close commands.
 */

import { sendKeys, sendMouse } from '@web/test-runner-commands';

import { describePointerThemes, whilePressed } from '../helpers/pointer.js';
import { fixture, html, expect, oneEvent, elementUpdated } from '../helpers/render.js';
import { resetPlatformState, bootstrapTestBus } from '../helpers/reset.js';
import '@platform/lib/components/platform-segmented-control.js';
import { ensureTokensLoaded, qs, qsa, shadow, type TestEl } from '../helpers/dom.js';

describe('platform-segmented-control', () => {
    before(() => ensureTokensLoaded());

    beforeEach(() => {
        resetPlatformState();
        bootstrapTestBus();
    });

    describePointerThemes(() => {
        it('uses the shared raised and pressed edge without a layout shift', async () => {
            const host = await fixture<TestEl>(html`
                <platform-segmented-control value="a" .items=${[
                    { value: 'a', label: 'Preview' }, { value: 'b', label: 'Source', tone: 'success' },
                ]}></platform-segmented-control>
            `);
            await document.fonts.ready;
            const chosen = qs(shadow(host), '.segment');
            const bounds = chosen.getBoundingClientRect();
            const style = getComputedStyle(chosen);
            const raised = style.boxShadow;
            expect(raised).to.include('inset');
            expect(style.transitionDuration).to.equal('0s');
            await sendMouse({ type: 'move', position: [Math.round(bounds.x + 12), Math.round(bounds.y + 12)] });
            expect(style.backgroundImage).not.to.equal('none');
            await whilePressed(() => {
                expect(style.boxShadow).to.include('inset');
                expect(style.boxShadow).not.to.equal(raised);
                expect(chosen.getBoundingClientRect().toJSON()).to.deep.equal(bounds.toJSON());
            });
            expect(style.boxShadow).to.equal(raised);
            const next = qs(shadow(host), '[data-tone="success"]');
            const color = getComputedStyle(next).color;
            next.click();
            await host.updateComplete;
            expect(getComputedStyle(next).color).to.equal(color);
            expect(getComputedStyle(next).boxShadow).to.include('inset');
            expect(style.boxShadow).to.equal('none');
        });
    });

    for (const orientation of ['horizontal', 'vertical']) {
        it(`${orientation} arrows skip disabled items and keep focus on the selected action`, async () => {
            const changes: string[] = [];
            const el = await fixture<TestEl>(html`
                <platform-segmented-control value="a" orientation=${orientation}
                    @change=${(event: CustomEvent<{ value: string }>) => changes.push(event.detail.value)}
                    .items=${[{ value: 'a', closable: true }, { value: 'b', disabled: true }, { value: 'c' }]}
                ></platform-segmented-control>
            `);
            const root = shadow(el);
            const [first, , last] = qsa(root, '.segment');
            if (!first || !last) throw new Error('Missing segments');
            first.focus();
            const vertical = orientation === 'vertical';
            await sendKeys({ press: vertical ? 'ArrowRight' : 'ArrowDown' });
            expect(changes).to.be.empty;
            await sendKeys({ press: vertical ? 'ArrowDown' : 'ArrowRight' });
            await el.updateComplete;
            expect(root.activeElement).to.equal(last);
            expect(last.getAttribute('aria-pressed')).to.equal('true');
            expect(first.getAttribute('aria-pressed')).to.equal('false');
            await sendKeys({ press: 'Home' });
            expect(root.activeElement).to.equal(first);
            await sendKeys({ press: vertical ? 'ArrowUp' : 'ArrowLeft' });
            expect(root.activeElement).to.equal(last);
            await sendKeys({ press: 'End' });
            expect(changes).to.deep.equal(['c', 'a', 'c']);
        });
    }

    it('follows visual direction in RTL and leaves modified arrows to the browser', async () => {
        const el = await fixture<TestEl>(html`
            <platform-segmented-control dir="rtl" value="a" .items=${[
                { value: 'a' }, { value: 'b' }, { value: 'c' },
            ]}></platform-segmented-control>
        `);
        const root = shadow(el);
        const [first, second] = qsa(root, '.segment');
        if (!first || !second) throw new Error('Missing segments');
        first.focus();
        await sendKeys({ press: 'Shift+ArrowLeft' });
        expect(root.activeElement).to.equal(first);
        await sendKeys({ press: 'ArrowLeft' });
        expect(root.activeElement).to.equal(second);
    });

    it('renders items and marks active segment', async () => {
        const el = await fixture<TestEl>(html`
            <platform-segmented-control
                value="run"
                .items=${[
                    { value: 'edit', icon: 'edit', title: 'Edit' },
                    { value: 'run', icon: 'play', title: 'Run' },
                ]}
                icon-only
                density="dense"
            ></platform-segmented-control>
        `);
        const active = qs(shadow(el), '.segment[data-active="true"]');
        expect(active).to.exist;
        expect(active.getAttribute('aria-pressed')).to.equal('true');
    });

    it('emits change with selected value', async () => {
        const el = await fixture<TestEl>(html`
            <platform-segmented-control
                value="edit"
                .items=${[
                    { value: 'edit', label: 'Edit' },
                    { value: 'run', label: 'Run' },
                ]}
            ></platform-segmented-control>
        `);
        const segments = qsa(shadow(el), '.segment');
        const changes: string[] = [];
        el.addEventListener('change', event => changes.push((event as CustomEvent).detail.value));
        segments[0]!.click();
        expect(changes).to.be.empty;
        segments[1]!.click();
        segments[1]!.click();
        expect(changes).to.deep.equal(['run']);
    });

    it('emits segment-close for closable items', async () => {
        const el = await fixture<TestEl>(html`
            <platform-segmented-control
                value="b1"
                .items=${[
                    { value: 'base', label: 'Base' },
                    { value: 'b1', label: 'Branch 1', closable: true },
                ]}
            ></platform-segmented-control>
        `);
        const closeBtn = qs(shadow(el), '.segment-close');
        expect(closeBtn).to.exist;
        setTimeout(() => (closeBtn as TestEl).click());
        const ev = await oneEvent(el, 'segment-close');
        expect((ev as CustomEvent).detail.value).to.equal('b1');
    });

    it('passes colored to brand platform-icon', async () => {
        const el = await fixture<TestEl>(html`
            <platform-segmented-control
                value="javascript"
                icon-only
                .items=${[
                    { value: 'python', icon: 'python', colored: true, title: 'Python' },
                    { value: 'javascript', icon: 'javascript', colored: true, title: 'JavaScript' },
                ]}
            ></platform-segmented-control>
        `);
        const icons = qsa(shadow(el), 'platform-icon');
        expect(icons.length).to.equal(2);
        expect(icons[0]!.hasAttribute('colored')).to.equal(true);
        expect(icons[1]!.hasAttribute('colored')).to.equal(true);
    });

    it('keeps the brand colors and accessible name of icon-only items', async () => {
        const el = await fixture<TestEl>(html`
            <platform-segmented-control value="javascript" icon-only
                .items=${[{ value: 'javascript', title: 'JavaScript', icon: 'javascript', colored: true }]}>
            </platform-segmented-control>
        `);
        const segment = qs(shadow(el), '[aria-label="JavaScript"]');
        expect(qs(segment, 'platform-icon[colored]').getAttribute('name')).to.equal('javascript');
        for (const [density, size] of [['compact', 28], ['dense', 32], ['default', 36]] as const) {
            el.setAttribute('density', density);
            await elementUpdated(el);
            const touch = matchMedia('(pointer: coarse), (hover: none)').matches;
            const target = touch ? 48 : innerWidth <= 767 ? 44 : size;
            expect(segment.offsetHeight, density).to.equal(target);
            expect(segment.offsetWidth, density).to.equal(target);
        }
    });

    it('uses renderIcon instead of platform-icon when provided', async () => {
        const el = await fixture<TestEl>(html`
            <platform-segmented-control
                value="a"
                icon-only
                .items=${[
                    { value: 'a', title: 'A' },
                    { value: 'b', title: 'B' },
                ]}
                .renderIcon=${(item: any) => html`<span class="custom-icon" data-value=${(item as TestEl).value}>${(item as TestEl).value}</span>`}
            ></platform-segmented-control>
        `);
        expect(qsa(shadow(el), 'platform-icon').length).to.equal(0);
        const custom = qsa(shadow(el), '.custom-icon');
        expect(custom.length).to.equal(2);
        expect(custom[0]!.getAttribute('data-value')).to.equal('a');
    });
});
