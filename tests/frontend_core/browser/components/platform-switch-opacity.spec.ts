/**
 * Переключатель: выключенное состояние на общей непрозрачности,
 * клик, подпись, компактный размер и запрещённый размер.
 */

import { fixture, fixtureCleanup, html, expect, elementUpdated } from '../helpers/render.js';
import { resetPlatformState, bootstrapTestBus } from '../helpers/reset.js';
import { executeServerCommand, setViewport } from '@web/test-runner-commands';
import { ensureTokensLoaded, type TestEl } from '../helpers/dom.js';
import '@platform/lib/components/layout/platform-island.js';
import '@platform/lib/components/platform-switch.js';

const SHOT = '/tmp/platform-switch-states.png';

type SwitchEl = HTMLElement & {
    checked: boolean;
    disabled: boolean;
    label: string;
    size: string;
    updateComplete: Promise<boolean>;
};

function switches(): SwitchEl[] {
    return [...document.querySelectorAll('platform-switch')].filter((el): el is SwitchEl => el instanceof HTMLElement);
}

function byLabel(text: string): SwitchEl {
    const el = switches().find((item) => item.label === text);
    if (el === undefined || el.shadowRoot === null) throw new Error(`switch ${text} required`);
    return el;
}

function knob(el: SwitchEl): HTMLElement {
    const button = el.shadowRoot?.querySelector('.switch');
    if (!(button instanceof HTMLElement)) throw new Error('switch knob required');
    return button;
}

describe('platform switch disabled opacity', function () {
    this.timeout(20_000);

    beforeEach(async () => {
        resetPlatformState();
        bootstrapTestBus();
        await ensureTokensLoaded();
        await setViewport({ width: 900, height: 720 });
        document.body.style.margin = '0';
        document.body.style.background = 'var(--bg-primary)';
    });

    afterEach(() => {
        fixtureCleanup();
    });

    it('выключенный тумблер берёт общую непрозрачность и не щёлкается', async () => {
        const events: boolean[] = [];
        const stage = await fixture<TestEl>(html`
            <div style="padding:var(--space-6);">
                <span id="muted" style="display:none;opacity:var(--opacity-disabled);"></span>
                <platform-island style="display:block;width:420px;">
                    <div style="display:flex;flex-direction:column;gap:var(--space-4);">
                        <platform-switch label="Word boundary" @change=${(event: CustomEvent<{ value?: boolean }>) => {
                            if (typeof event.detail.value !== 'boolean') throw new Error('switch value required');
                            events.push(event.detail.value);
                        }}></platform-switch>
                        <platform-switch label="Case sensitive" checked @change=${(event: CustomEvent<{ value?: boolean }>) => {
                            if (typeof event.detail.value !== 'boolean') throw new Error('switch value required');
                            events.push(event.detail.value);
                        }}></platform-switch>
                        <platform-switch label="Locked off" disabled @change=${() => { throw new Error('disabled switch emitted change'); }}></platform-switch>
                        <platform-switch label="Locked on" checked disabled @change=${() => { throw new Error('disabled switch emitted change'); }}></platform-switch>
                        <platform-switch label="Compact" size="sm" checked></platform-switch>
                        <platform-switch size="sm"></platform-switch>
                    </div>
                </platform-island>
            </div>
        `);
        const muted = document.querySelector('#muted');
        if (!(muted instanceof HTMLElement)) throw new Error('switch opacity probe required');
        await elementUpdated(byLabel('Word boundary'));

        const off = byLabel('Word boundary');
        const on = byLabel('Case sensitive');
        const lockedOff = byLabel('Locked off');
        const lockedOn = byLabel('Locked on');
        const compact = byLabel('Compact');
        const bare = switches().find((item) => item.label === '' && item.size === 'sm');
        if (bare === undefined || bare.shadowRoot === null) throw new Error('bare switch required');

        expect(off.checked).to.equal(false);
        expect(knob(off).getAttribute('aria-checked')).to.equal('false');
        expect(getComputedStyle(knob(off)).opacity).to.equal('1');
        expect(on.checked).to.equal(true);
        expect(knob(on).getAttribute('aria-checked')).to.equal('true');
        expect(getComputedStyle(knob(lockedOff)).opacity).to.equal(getComputedStyle(muted).opacity);
        expect(getComputedStyle(knob(lockedOn)).opacity).to.equal(getComputedStyle(muted).opacity);
        expect(lockedOn.checked).to.equal(true);
        expect(knob(lockedOff).hasAttribute('disabled')).to.equal(true);
        expect(knob(lockedOn).hasAttribute('disabled')).to.equal(true);
        expect(off.shadowRoot?.querySelector('.label')?.textContent).to.equal('Word boundary');
        expect(bare.shadowRoot?.querySelector('.label')).to.equal(null);
        expect(compact.getAttribute('size')).to.equal('sm');
        for (const [control, width] of [[compact, 36], [off, 44]] as const) {
            const track = knob(control).querySelector('.track');
            if (!track) throw new Error('Missing switch track');
            expect(track.getBoundingClientRect().width).to.equal(width);
            expect(getComputedStyle(track, '::after').width).to.equal(width === 36 ? '14px' : '20px');
            expect(knob(control).getBoundingClientRect().width).to.be.greaterThan(width);
        }

        const island = document.querySelector('platform-island');
        if (!(island instanceof HTMLElement)) throw new Error('switch island required');
        const box = island.getBoundingClientRect();
        if (box.width < 200 || box.height < 80 || box.bottom > window.innerHeight) {
            throw new Error(`switch clip ${box.width}x${box.height}`);
        }
        await executeServerCommand('review-screenshot', {
            path: SHOT,
            x: box.x,
            y: box.y,
            width: box.width,
            height: box.height,
        });

        knob(lockedOff).click();
        lockedOff.shadowRoot?.querySelector('.label')?.dispatchEvent(new MouseEvent('click', { bubbles: true }));
        await elementUpdated(lockedOff);
        expect(lockedOff.checked).to.equal(false);

        knob(lockedOn).click();
        await elementUpdated(lockedOn);
        expect(lockedOn.checked).to.equal(true);

        off.shadowRoot?.querySelector('.label')?.dispatchEvent(new MouseEvent('click', { bubbles: true }));
        await elementUpdated(off);
        expect(off.checked).to.equal(true);
        expect(events).to.deep.equal([true]);

        knob(on).click();
        await elementUpdated(on);
        expect(on.checked).to.equal(false);
        expect(events).to.deep.equal([true, false]);
        void stage;
    });

    it('неизвестный размер падает', async () => {
        const el = await fixture<SwitchEl>(html`<platform-switch></platform-switch>`);
        el.size = 'lg';
        let thrown = '';
        try {
            await el.updateComplete;
        } catch (err) {
            thrown = err instanceof Error ? err.message : String(err);
        }
        if (!thrown.includes('size must be')) {
            throw new Error(`platform-switch: expected size error, got "${thrown}"`);
        }
    });
});
