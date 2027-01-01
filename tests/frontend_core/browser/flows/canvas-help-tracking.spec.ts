/**
 * Справка холста: заголовки секций на общем трекинге,
 * все сочетания клавиш, длинные подписи и узкое окно.
 */

import { fixture, fixtureCleanup, html, expect, elementUpdated, waitUntil } from '../helpers/render.js';
import { resetPlatformState, bootstrapTestBus } from '../helpers/reset.js';
import { CoreEvents, getPlatformBus } from '@platform/lib/events/index.js';
import { setDefaultI18nNamespace } from '@platform/lib/utils/i18n-namespace.js';
import { executeServerCommand, setViewport } from '@web/test-runner-commands';
import { ensureTokensLoaded, type TestEl } from '../helpers/dom.js';
import flowsEn from '../../../../core/i18n/translations/en/flows.json' with { type: 'json' };
import '@platform/lib/components/platform-modal-stack.js';
import '../../../../apps/flows/ui/modals/flows-canvas-help-modal.js';

const SHOT = '/tmp/flows-canvas-help.png';
const SHOT_NARROW = '/tmp/flows-canvas-help-narrow.png';

const SHORTCUTS: Array<[string, string]> = [
    ['Space + Drag', 'Pan the canvas'],
    ['Ctrl/Cmd + A', 'Select all nodes'],
    ['Ctrl/Cmd + D', 'Duplicate selection'],
    ['Del / Backspace', 'Delete selection'],
    ['F2 / Enter', 'Open properties'],
    ['Esc', 'Clear selection'],
    ['↑ ↓ ← →', 'Move selection by 10 px'],
    ['Shift + S', 'Add sticky note'],
    ['Shift + Drag', 'Box selection'],
    ['Ctrl + Wheel', 'Zoom'],
];

function seedFlows() {
    const bus = getPlatformBus();
    const previous = bus.getState().i18n.translations.en;
    bus.dispatch(
        CoreEvents.I18N_LOCALE_LOADED,
        { locale: 'en', bundle: { ...previous, flows: flowsEn } },
        { source: 'system' },
    );
    bus.dispatch(
        CoreEvents.I18N_LOCALE_CHANGED,
        { locale: 'en', default_namespace: 'flows' },
        { source: 'system' },
    );
}

function modal(): HTMLElement {
    const el = document.querySelector('flows-canvas-help-modal');
    if (!(el instanceof HTMLElement) || el.shadowRoot === null) {
        throw new Error('canvas help modal required');
    }
    return el;
}

function openHelp() {
    getPlatformBus().dispatch(CoreEvents.UI_MODAL_OPEN, {
        kind: 'flows.canvas_help',
        props: { skipEnterMotion: true },
    });
}

async function shoot(path: string) {
    const panel = modal().shadowRoot?.querySelector('.modal');
    if (!(panel instanceof HTMLElement)) throw new Error('canvas help panel required');
    const box = panel.getBoundingClientRect();
    const height = box.bottom <= window.innerHeight - 8
        ? box.height
        : Math.min(box.height, window.innerHeight - box.top - 8);
    if (box.width < 200 || height < 120 || box.top < 0 || box.top + height > window.innerHeight) {
        throw new Error(`canvas help clip ${box.width}x${height} at ${box.top}`);
    }
    await executeServerCommand('review-screenshot', {
        path,
        x: box.x,
        y: box.y,
        width: box.width,
        height,
    });
}

describe('canvas help section tracking', function () {
    this.timeout(20_000);

    beforeEach(async () => {
        resetPlatformState();
        bootstrapTestBus();
        setDefaultI18nNamespace('flows');
        seedFlows();
        await ensureTokensLoaded();
        await setViewport({ width: 1100, height: 1400 });
        document.body.style.margin = '0';
        document.body.style.background = 'var(--bg-primary)';
    });

    afterEach(() => {
        document.querySelectorAll('flows-canvas-help-modal, platform-modal-stack').forEach((node) => node.remove());
        fixtureCleanup();
    });

    it('секции справки на общем трекинге, сочетания не вылезают', async () => {
        const stage = await fixture<TestEl>(html`
            <div>
                <span id="probe" style="display:none;font-size:var(--text-xs);font-weight:var(--font-semibold);letter-spacing:var(--tracking-wide);color:var(--text-tertiary);"></span>
                <platform-modal-stack></platform-modal-stack>
            </div>
        `);
        openHelp();
        await elementUpdated(stage);
        seedFlows();
        await waitUntil(() => {
            const host = document.querySelector('flows-canvas-help-modal');
            if (!(host instanceof HTMLElement) || host.shadowRoot === null) return false;
            const text = host.shadowRoot.textContent ?? '';
            return text.includes('Canvas help') && text.includes('Keyboard shortcuts') && text.includes('Pan the canvas');
        }, 'canvas help ready', { timeout: 4000 });

        const probe = document.querySelector('#probe');
        if (!(probe instanceof HTMLElement)) throw new Error('canvas help probe required');
        const titles = [...modal().shadowRoot!.querySelectorAll('.section-title')];
        expect(titles.map((el) => el.textContent?.trim())).to.deep.equal(['Keyboard shortcuts', 'Features']);
        for (const title of titles) {
            if (!(title instanceof HTMLElement)) throw new Error('section title required');
            expect(getComputedStyle(title).letterSpacing).to.equal(getComputedStyle(probe).letterSpacing);
            expect(getComputedStyle(title).fontSize).to.equal(getComputedStyle(probe).fontSize);
            expect(getComputedStyle(title).fontWeight).to.equal(getComputedStyle(probe).fontWeight);
            expect(getComputedStyle(title).color).to.equal(getComputedStyle(probe).color);
        }

        const rows = [...modal().shadowRoot!.querySelectorAll('.row')];
        expect(rows.length).to.equal(SHORTCUTS.length);
        rows.forEach((row, index) => {
            const [keys, label] = SHORTCUTS[index] ?? [];
            const kbd = row.querySelector('kbd');
            if (!(kbd instanceof HTMLElement) || keys === undefined || label === undefined) {
                throw new Error(`shortcut row ${index} required`);
            }
            expect(kbd.textContent).to.equal(keys);
            expect(getComputedStyle(kbd).borderRadius).to.equal('6px');
            expect(kbd.offsetHeight).to.equal(20);
            expect(row.textContent).to.contain(label);
            expect(kbd.scrollWidth).to.be.at.most(kbd.clientWidth + 1);
        });
        const features = [...modal().shadowRoot!.querySelectorAll('.feature-title')].map((el) => el.textContent?.trim());
        expect(features).to.deep.equal([
            'Smart guides',
            'Minimap',
            'Canvas sticky notes',
            'Drag-and-drop resources',
        ]);
        const hints = [...modal().shadowRoot!.querySelectorAll('.feature-hint')];
        expect(hints.map((el) => el.textContent?.trim())).to.deep.equal([
            'Nodes auto-align while you drag them around.',
            'Quick navigation across a large flow in the bottom-right corner.',
            'Shift+S drops a yellow note with free-form text.',
            'You can drag both nodes and resources from the sidebar onto the canvas.',
        ]);
        for (const hint of hints) {
            if (!(hint instanceof HTMLElement)) throw new Error('feature hint required');
            expect(hint.textContent?.includes('canvas.help.')).to.equal(false);
            expect(hint.scrollWidth).to.be.at.most(hint.clientWidth + 1);
        }
        await shoot(SHOT);

        const close = [...modal().shadowRoot!.querySelectorAll('platform-button')]
            .find((el) => el.textContent?.trim() === 'Close');
        if (!(close instanceof HTMLElement)) throw new Error('canvas help close required');
        close.click();
        await waitUntil(
            () => document.querySelector('flows-canvas-help-modal') === null,
            'canvas help closed',
            { timeout: 4000 },
        );
        void stage;
    });

    it('на узком экране сочетания остаются в колонке', async () => {
        await setViewport({ width: 420, height: 900 });
        const stage = await fixture<TestEl>(html`<platform-modal-stack></platform-modal-stack>`);
        openHelp();
        await elementUpdated(stage);
        seedFlows();
        await waitUntil(() => {
            const host = document.querySelector('flows-canvas-help-modal');
            return host instanceof HTMLElement
                && host.shadowRoot !== null
                && (host.shadowRoot.textContent ?? '').includes('Del / Backspace');
        }, 'narrow canvas help ready', { timeout: 4000 });
        const longKey = [...modal().shadowRoot!.querySelectorAll('kbd')]
            .find((el) => el.textContent === 'Del / Backspace');
        if (!(longKey instanceof HTMLElement)) throw new Error('long shortcut required');
        expect(longKey.scrollWidth).to.be.at.most(longKey.clientWidth + 1);
        const minimap = [...modal().shadowRoot!.querySelectorAll('.feature-hint')]
            .find((el) => el.textContent?.includes('bottom-right corner'));
        if (!(minimap instanceof HTMLElement)) throw new Error('minimap hint required');
        expect(minimap.scrollWidth).to.be.at.most(minimap.clientWidth + 1);
        expect(modal().getBoundingClientRect().width).to.be.at.most(420);
        await shoot(SHOT_NARROW);
    });
});
