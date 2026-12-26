import { syncSupportResolveOp } from '@platform/lib/events/resources/sync-support.resource.js';
import { setViewport } from '@web/test-runner-commands';
import { PlatformServiceNavigation } from '@platform/lib/components/layout/platform-service-navigation.js';
import { getPlatformBus } from '@platform/lib/events/index.js';
import { storageRemove } from '@platform/lib/utils/platform-storage.js';
import {
    COMPACT_SIDEBAR_COLLAPSED_STORAGE_KEY,
    SHELL_SIDEBAR_COLLAPSED_STORAGE_KEY,
    readShellSidebarCollapsed,
} from '@platform/lib/utils/shell-sidebar-preference.js';
import { expect, fixture, fixtureCleanup, html, waitUntil } from '../../../../frontend_core/browser/helpers/render.js';
import { bootstrapTestBus, resetPlatformState } from '../../../../frontend_core/browser/helpers/reset.js';
import { ensureTokensLoaded, qs, shadow } from '../../../../frontend_core/browser/helpers/dom.js';

class TestNavigation extends PlatformServiceNavigation {
    override render() {
        return this.renderServiceSidebar('flows', 'Test', html`<button>Home</button>`);
    }
}
customElements.define('test-service-navigation', TestNavigation);

describe('platform-service-sidebar', () => {
    const viewport = { width: innerWidth, height: innerHeight };

    beforeEach(async () => {
        resetPlatformState();
        bootstrapTestBus({ factories: [syncSupportResolveOp] });
        await ensureTokensLoaded();
    });

    afterEach(async () => {
        fixtureCleanup();
        storageRemove(COMPACT_SIDEBAR_COLLAPSED_STORAGE_KEY);
        storageRemove(SHELL_SIDEBAR_COLLAPSED_STORAGE_KEY);
        await setViewport(viewport);
    });

    it('keeps keyboard focus and changes width in one layout pass', async () => {
        await setViewport({ width: 1280, height: 800 });
        const nav = await fixture<TestNavigation>(html`<test-service-navigation></test-service-navigation>`);
        const sidebar = qs(shadow(qs(shadow(nav), 'platform-service-sidebar')), 'platform-sidebar');
        expect(qs(shadow(sidebar), '.sidebar-logo-hit').getAttribute('aria-haspopup')).to.equal('dialog');
        expect(qs(shadow(sidebar), '.sidebar-logo-icon img').getAttribute('src')).to.equal('/static/core/assets/service_logos/agents_logo.svg');
        const button = qs(shadow(sidebar), '.collapse-btn');
        button.focus();
        for (const width of [72, 320]) {
            button.click();
            await new Promise<void>(resolve => requestAnimationFrame(() => requestAnimationFrame(() => resolve())));
            expect(shadow(sidebar).activeElement).to.equal(button);
            expect(sidebar.offsetWidth).to.equal(width);
            const bounds = button.getBoundingClientRect();
            expect(bounds.left).to.be.at.least(sidebar.getBoundingClientRect().left);
            expect(bounds.right).to.be.at.most(sidebar.getBoundingClientRect().right);
        }
        await setViewport({ width: 390, height: 700 });
        expect(sidebar.offsetWidth).to.equal(0);
    });

    it('keeps the same navigation and profile while remembering independent widths', async () => {
        await setViewport({ width: 1024, height: 700 });
        const nav = await fixture<TestNavigation>(html`<test-service-navigation></test-service-navigation>`);
        const shell = qs(shadow(nav), 'platform-service-sidebar');
        const sidebar = qs(shadow(shell), 'platform-sidebar');
        const check = async (collapsed: boolean) => {
            await waitUntil(() => [nav, shell, sidebar].every(el => el.hasAttribute('collapsed') === collapsed)
                && getPlatformBus().getState().ui.sidebar.collapsed === collapsed);
            expect(readShellSidebarCollapsed()).to.equal(collapsed);
            expect(qs(shadow(sidebar), '.collapse-btn').getAttribute('aria-expanded')).to.equal(String(!collapsed));
        };
        const toggle = () => qs(shadow(sidebar), '.collapse-btn').click();
        expect(qs(shell, 'platform-user > platform-notification-manager').slot).to.equal('user-toolbar');
        expect(qs(shell, 'platform-deployment-version').hasAttribute('footer')).to.equal(true);
        await check(false);
        await setViewport({ width: 768, height: 600 });
        await check(true);
        toggle();
        await check(false);
        await setViewport({ width: 1280, height: 800 });
        await check(false);
        toggle();
        await check(true);
        await setViewport({ width: 1023, height: 700 });
        await check(false);
        await setViewport({ width: 1024, height: 700 });
        await check(true);
    });
});
