/**
 * Круглые кнопки шапки flow: выключенное закрытие на общей непрозрачности.
 * Разворот и закрытие шлют свои события, без кнопки разворота остаётся только закрытие.
 */

import { fixture, fixtureCleanup, html, expect, elementUpdated, waitUntil } from '../helpers/render.js';
import { resetPlatformState, bootstrapTestBus } from '../helpers/reset.js';
import { executeServerCommand, setViewport } from '@web/test-runner-commands';
import { ensureTokensLoaded, shadow, type TestEl } from '../helpers/dom.js';
import '@platform/lib/components/layout/platform-island.js';
import '@platform/lib/flow-ui/components/flow-ui-drawer-controls.js';

const READY_SHOT = '/tmp/chrome-icon-ready.png';
const BUSY_SHOT = '/tmp/chrome-icon-disabled.png';
const FLOW_TOKENS_HREF = '/core/frontend/static/lib/flow-ui/shell/tokens.css';

type DrawerControls = HTMLElement & {
    expanded: boolean;
    showExpand: boolean;
    locale: string;
    updateComplete: Promise<boolean>;
};

function isDrawer(el: Element): el is DrawerControls {
    return el instanceof HTMLElement
        && 'expanded' in el
        && typeof el.expanded === 'boolean'
        && 'showExpand' in el
        && 'locale' in el
        && 'updateComplete' in el
        && el.updateComplete instanceof Promise;
}

function controls(): DrawerControls {
    const el = document.querySelector('flow-ui-drawer-controls');
    if (el === null || !isDrawer(el)) throw new Error('drawer controls required');
    return el;
}

function buttons(root: DrawerControls): HTMLButtonElement[] {
    return [...shadow(root).querySelectorAll('button.chrome-icon-btn')].filter(
        (node): node is HTMLButtonElement => node instanceof HTMLButtonElement,
    );
}

function byLabel(root: DrawerControls, label: string): HTMLButtonElement {
    const found = buttons(root).find((button) => button.getAttribute('aria-label') === label);
    if (found === undefined) throw new Error(`chrome button ${label} required`);
    return found;
}

function loadFlowTokens(): Promise<void> {
    const existing = document.querySelector(`link[rel="stylesheet"][href="${FLOW_TOKENS_HREF}"]`);
    if (existing instanceof HTMLLinkElement) return Promise.resolve();
    return new Promise((resolve, reject) => {
        const link = document.createElement('link');
        link.rel = 'stylesheet';
        link.href = FLOW_TOKENS_HREF;
        link.onload = () => resolve();
        link.onerror = () => reject(new Error(`flow tokens: ${FLOW_TOKENS_HREF}`));
        document.head.appendChild(link);
    });
}

async function shoot(el: HTMLElement, path: string): Promise<void> {
    const box = el.getBoundingClientRect();
    if (box.width < 280 || box.height < 60 || box.top < 0 || box.bottom > window.innerHeight) {
        throw new Error(`chrome clip ${path} ${box.x},${box.y} ${box.width}x${box.height}`);
    }
    await executeServerCommand('review-screenshot', {
        path,
        x: box.x,
        y: box.y,
        width: box.width,
        height: box.height,
    });
}

describe('chrome icon opacity', function () {
    this.timeout(20_000);

    beforeEach(async () => {
        resetPlatformState();
        bootstrapTestBus();
        await ensureTokensLoaded();
        await loadFlowTokens();
        await setViewport({ width: 1100, height: 720 });
        document.body.style.margin = '0';
        document.body.style.background = 'var(--bg-primary)';
        document.documentElement.lang = 'ru';
    });

    afterEach(() => {
        fixtureCleanup();
    });

    it('закрытие в простое гаснет общей непрозрачностью', async () => {
        let expands = 0;
        let closes = 0;
        await fixture<TestEl>(html`
            <span id="muted" style="display:none;opacity:var(--opacity-disabled);"></span>
            <div style="padding:24px;">
                <platform-island data-shot="chrome" style="display:block;width:640px;">
                    <div style="display:flex;align-items:center;justify-content:space-between;min-height:52px;gap:6px;">
                        <span style="font-weight:650;font-size:14px;letter-spacing:-0.01em;">Сессия верфи</span>
                        <flow-ui-drawer-controls locale="ru" show-expand @drawer-expand-toggle=${() => { expands += 1; }} @drawer-close=${() => { closes += 1; }}></flow-ui-drawer-controls>
                    </div>
                </platform-island>
            </div>
        `);
        const muted = document.querySelector('#muted');
        if (!(muted instanceof HTMLElement)) throw new Error('chrome opacity probe required');
        const mutedOpacity = getComputedStyle(muted).opacity;
        const root = controls();
        await elementUpdated(root);
        await waitUntil(() => buttons(root).length === 2, 'chrome buttons', { timeout: 3000 });

        const island = document.querySelector('platform-island[data-shot="chrome"]');
        if (!(island instanceof HTMLElement) || island.shadowRoot === null) throw new Error('chrome island required');
        const content = island.shadowRoot.querySelector('.island-content');
        if (!(content instanceof HTMLElement)) throw new Error('island content required');
        expect(getComputedStyle(content).paddingTop).to.equal('24px');
        expect(getComputedStyle(content).paddingLeft).to.equal('24px');

        const expand = byLabel(root, 'На весь экран');
        const close = byLabel(root, 'Закрыть');
        expect(expand.disabled).to.equal(false);
        expect(close.disabled).to.equal(false);
        expect(expand.getAttribute('aria-pressed')).to.equal('false');
        expect(getComputedStyle(expand).width).to.equal('36px');
        expect(getComputedStyle(expand).height).to.equal('36px');
        expect(getComputedStyle(expand).borderRadius).to.equal('50%');
        expect(getComputedStyle(expand).opacity).to.equal('1');
        expect(getComputedStyle(close).opacity).to.equal('1');
        expand.click();
        close.click();
        expect(expands).to.equal(1);
        expect(closes).to.equal(1);
        await shoot(island, READY_SHOT);

        root.expanded = true;
        await elementUpdated(root);
        const collapse = byLabel(root, 'Свернуть');
        expect(collapse.getAttribute('aria-pressed')).to.equal('true');
        collapse.click();
        expect(expands).to.equal(2);

        root.locale = 'en';
        await elementUpdated(root);
        expect(byLabel(root, 'Collapse').disabled).to.equal(false);
        expect(byLabel(root, 'Close').disabled).to.equal(false);
        root.locale = 'ru';
        await elementUpdated(root);

        root.showExpand = false;
        await elementUpdated(root);
        expect(buttons(root).length).to.equal(1);
        expect(byLabel(root, 'Закрыть').disabled).to.equal(false);
        byLabel(root, 'Закрыть').click();
        expect(closes).to.equal(2);
        root.showExpand = true;
        root.expanded = false;
        await elementUpdated(root);

        const idleClose = byLabel(root, 'Закрыть');
        idleClose.disabled = true;
        await waitUntil(() => getComputedStyle(byLabel(root, 'Закрыть')).opacity === mutedOpacity, 'close fade', { timeout: 3000 });
        expect(getComputedStyle(byLabel(root, 'Закрыть')).cursor).to.equal('default');
        expect(getComputedStyle(byLabel(root, 'На весь экран')).opacity).to.equal('1');
        byLabel(root, 'Закрыть').click();
        expect(closes).to.equal(2);
        await shoot(island, BUSY_SHOT);
    });
});
