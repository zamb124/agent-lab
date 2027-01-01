/**
 * Smoke: flows-floating-panel — рендер chrome, collapse, backdrop close, close emit,
 * assistant column resize.
 */

import { render } from 'lit';
import { executeServerCommand, setViewport } from '@web/test-runner-commands';
import { draftFeedbackStyles, renderDraftFeedback } from '../../../../apps/flows/ui/components/editor/draft-feedback.js';
import { fixture, fixtureCleanup, html, expect, elementUpdated } from '../helpers/render.js';
import { resetPlatformState } from '../helpers/reset.js';
import { bootstrapPlatformBus } from '@platform/lib/events/index.js';
import {
    ASSISTANT_COL_WIDTH_DEFAULT,
    FLOWS_EDITOR_PROPERTY_PANEL_PREFS_KEY,
} from '../../../../apps/flows/ui/_helpers/flows-editor-property-panel-prefs.js';
import '@platform/lib/components/platform-button.js';
import '../../../../apps/flows/ui/components/editor/flows-floating-panel.js';
import { ensureTokensLoaded, q, qs, qsa, shadow, type TestEl } from '../helpers/dom.js';

function panelButtonByIcon(el: TestEl, iconName: string) {
    const buttons = qsa(shadow(el), '.panel-actions platform-button');
    for (const btn of buttons) {
        if (q(btn!, `platform-icon[name="${iconName}"]`) !== null) {
            return btn;
        }
    }
    return null;
}

function clickPanelButton(btn: TestEl | null) {
    if (!btn) throw new Error('Missing panel button');
    const inner = qs(shadow(btn), 'button');
    if (inner instanceof HTMLButtonElement) {
        (inner as TestEl).click();
        return;
    }
    (btn as TestEl).click();
}

function readPrefsRoot() {
    const raw = window.localStorage.getItem(FLOWS_EDITOR_PROPERTY_PANEL_PREFS_KEY);
    if (raw === null) {
        return {};
    }
    return JSON.parse(raw);
}

describe('flows-floating-panel', () => {
    beforeEach(() => {
        resetPlatformState();
        bootstrapPlatformBus({ baseUrl: '', routes: [], slices: {}, effects: [] });
        window.localStorage.removeItem(FLOWS_EDITOR_PROPERTY_PANEL_PREFS_KEY);
    });
    afterEach(() => fixtureCleanup());

    it('рендерит header с title и icon', async () => {
        const el = await fixture<TestEl>(html`
            <flows-floating-panel panel-id="test-header-panel" header-icon="code" header-title="My Node" color-token="var(--accent)">
                <span>Body</span>
            </flows-floating-panel>
        `);
        const name = qs(shadow(el), '.panel-name');
        expect(name.textContent).to.contain('My Node');
        const slot = qs(shadow(el), 'slot');
        expect(slot).to.not.be.null;
    });

    it('после применения в шапке есть доступная отмена без смещения редактора', async function () {
        this.timeout(15_000);
        await ensureTokensLoaded();
        const previous = {width: innerWidth, height: innerHeight};
        const host = await fixture<HTMLElement>(html`<div></div>`);
        const parent = host.attachShadow({mode:'open'});
        const sheet = draftFeedbackStyles.styleSheet;
        if (!sheet) throw new Error('Missing draft styles');
        parent.adoptedStyleSheets = [sheet];
        let calls = 0;
        const feedback = renderDraftFeedback({target:'code', labels:['Код']},
            key => key.endsWith('undo') ? 'Отменить' : 'Lara · В черновике', () => { calls++; }, true);
        const show = (active: boolean) => render(html`
            <flows-floating-panel panel-id="review-undo" ai-enabled ai-active header-icon="code" header-title="docs_search">
                ${active ? feedback : null}
                <div slot="editor">Editor</div>
            </flows-floating-panel>`, parent);
        try {
            for (const width of [390, 1090]) {
                await setViewport({width, height: 720});
                show(false);
                const panel = qs(parent, 'flows-floating-panel');
                await elementUpdated(panel);
                for (const animation of panel.getAnimations()) await animation.finished;
                const header = qs(shadow(panel), '.panel-header');
                const height = header.getBoundingClientRect().height;
                show(true);
                await new Promise(requestAnimationFrame);
                const status = qs(parent, '.draft-feedback');
                expect(status.assignedSlot?.name).to.equal('header-status');
                expect(header.getBoundingClientRect().height).to.equal(height);
                expect(status.getBoundingClientRect().right).to.be.at.most(
                    qs(shadow(panel), '.panel-actions').getBoundingClientRect().left);
                expect(qs(shadow(panel), '.panel-name').getBoundingClientRect().width).to.be.greaterThan(0);
                await executeServerCommand('activate-button', { name: 'Отменить', touch: navigator.maxTouchPoints > 0 });
            }
            expect(calls).to.equal(2);
        } finally {
            await setViewport(previous);
        }
    });

    it('collapse toggle сворачивает body', async () => {
        const el = await fixture<TestEl>(html`
            <flows-floating-panel panel-id="test-collapse-panel" header-icon="code" header-title="X">
                <span>Body</span>
            </flows-floating-panel>
        `);
        await elementUpdated(el);
        const collapseBtn = panelButtonByIcon(el, 'minimize');
        expect(collapseBtn).to.not.equal(null);
        clickPanelButton(collapseBtn);
        await elementUpdated(el);
        expect(el.hasAttribute('data-collapsed')).to.equal(true);
    });

    it('backdrop click эмитит close только при show-backdrop', async () => {
        const el = await fixture<TestEl>(html`
            <flows-floating-panel
                panel-id="test-backdrop-panel"
                header-icon="code"
                header-title="X"
                show-backdrop
            ></flows-floating-panel>
        `);
        await elementUpdated(el);
        let closed = false;
        el.addEventListener('close', () => { closed = true; });
        const backdrop = qs(shadow(el), '.panel-backdrop');
        expect(backdrop).to.not.be.null;
        (backdrop as TestEl).click();
        expect(closed).to.equal(true);
    });

    it('без show-backdrop backdrop не рендерится', async () => {
        const el = await fixture<TestEl>(html`
            <flows-floating-panel panel-id="test-no-backdrop-panel" header-icon="code" header-title="X"></flows-floating-panel>
        `);
        expect(q(shadow(el), '.panel-backdrop')).to.be.null;
    });

    it('close-кнопка эмитит close', async () => {
        const el = await fixture<TestEl>(html`
            <flows-floating-panel panel-id="test-close-panel" header-icon="code" header-title="X"></flows-floating-panel>
        `);
        await elementUpdated(el);
        let closed = false;
        el.addEventListener('close', () => { closed = true; });
        const closeBtn = panelButtonByIcon(el, 'close');
        expect(closeBtn).to.not.equal(null);
        clickPanelButton(closeBtn);
        expect(closed).to.equal(true);
    });

    it('без ai-active handle ассистента не рендерится', async () => {
        const el = await fixture<TestEl>(html`
            <flows-floating-panel
                panel-id="assistant-closed"
                header-icon="code"
                header-title="X"
                ai-enabled
            ></flows-floating-panel>
        `);
        await elementUpdated(el);
        expect(q(shadow(el), '.assistant-resize-handle')).to.be.null;
    });

    it('при ai-active показывает handle и drag меняет ширину + localStorage', async () => {
        const el = await fixture<TestEl>(html`
            <flows-floating-panel
                panel-id="assistant-resize"
                header-icon="code"
                header-title="X"
                ai-enabled
                ai-active
            >
                <div slot="editor">Editor</div>
                <div slot="assistant">Chat</div>
            </flows-floating-panel>
        `);
        await elementUpdated(el);

        const handle = qs(shadow(el), '.assistant-resize-handle');
        expect(handle).to.not.be.null;
        expect(el.style.getPropertyValue('--panel-assistant-width')).to.equal(
            `${ASSISTANT_COL_WIDTH_DEFAULT}px`,
        );

        handle.setPointerCapture = () => {};
        handle.releasePointerCapture = () => {};
        handle.hasPointerCapture = () => false;

        el._panelViewport = () => ({ width: 1800, height: 1000 });
        el._applyFloatingPanelRect({
            left: 24,
            top: 24,
            width: 1400,
            height: 800,
        });
        const widthBefore = el._panelRect?.width;

        const startX = 900;
        handle.dispatchEvent(new PointerEvent('pointerdown', {
            pointerId: 21,
            button: 0,
            clientX: startX,
            clientY: 200,
            bubbles: true,
            cancelable: true,
        }));
        // Влево — шире чат за счёт editor; outer panel width не меняется
        window.dispatchEvent(new PointerEvent('pointermove', {
            pointerId: 21,
            clientX: startX - 70,
            clientY: 200,
        }));
        window.dispatchEvent(new PointerEvent('pointerup', {
            pointerId: 21,
            clientX: startX - 70,
            clientY: 200,
        }));
        await elementUpdated(el);

        const cssWidth = el.style.getPropertyValue('--panel-assistant-width');
        expect(cssWidth).to.equal('450px');
        expect(el._panelRect?.width).to.equal(widthBefore);
        const prefs = readPrefsRoot();
        expect(prefs.assistant_width).to.equal(450);
    });

    it('assistant slot ограничивает высоту slotted-контента под panel height', async () => {
        const el = await fixture<TestEl>(html`
            <flows-floating-panel
                panel-id="assistant-scroll-height"
                header-icon="code"
                header-title="X"
                ai-enabled
                ai-active
            >
                <div slot="editor">Editor</div>
                <div slot="assistant" id="assistant-fill" style="box-sizing:border-box">
                    <div style="height:2400px;flex-shrink:0">tall</div>
                </div>
            </flows-floating-panel>
        `);
        await elementUpdated(el);
        el._panelViewport = () => ({ width: 1800, height: 1000 });
        el._applyFloatingPanelRect({
            left: 24,
            top: 24,
            width: 1200,
            height: 640,
        });
        await elementUpdated(el);

        const sheetText = [...shadow(el).adoptedStyleSheets]
            .map((sheet) => [...sheet.cssRules].map((rule) => rule.cssText).join('\n'))
            .join('\n');
        expect(sheetText).to.match(/grid-template-rows:\s*minmax\(0(?:px)?, 1fr\)/);

        const assistantSlot = qs(shadow(el), '.panel-assistant slot');
        const assigned = assistantSlot.assignedElements({ flatten: true });
        expect(assigned.length).to.equal(1);
        const slotted = assigned[0];
        expect(slotted.clientHeight).to.be.lessThan(640);
        expect(slotted.clientHeight).to.be.greaterThan(0);
        expect(slotted.scrollHeight).to.be.greaterThan(slotted.clientHeight);
    });
});
