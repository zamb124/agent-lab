/**
 * Заголовки листа переключателя сервисов используют общий широкий трекинг.
 */

import { fixture, fixtureCleanup, html, expect, elementUpdated, waitUntil } from '../helpers/render.js';
import { resetPlatformState, bootstrapTestBus } from '../helpers/reset.js';
import { CoreEvents, getPlatformBus } from '@platform/lib/events/index.js';
import { setDefaultI18nNamespace } from '@platform/lib/utils/i18n-namespace.js';
import { executeServerCommand, setViewport } from '@web/test-runner-commands';
import { ensureTokensLoaded, type TestEl } from '../helpers/dom.js';
import { FRONTEND_ROUTES } from '../../../../apps/frontend/ui/app/frontend-routes.js';
import platformRu from '../../../../core/i18n/translations/ru/platform.json' with { type: 'json' };
import platformEn from '../../../../core/i18n/translations/en/platform.json' with { type: 'json' };
import '@platform/lib/components/platform-bottom-sheet-stack.js';
import '@platform/lib/components/sheets/platform-service-switcher-sheet.js';

const SHOT = '/tmp/service-switcher-title-tracking.png';

function seedPlatform() {
    const bus = getPlatformBus();
    const previous = bus.getState().i18n.translations.en;
    bus.dispatch(
        CoreEvents.I18N_LOCALE_LOADED,
        { locale: 'en', bundle: { ...previous, platform: platformEn } },
        { source: 'system' },
    );
    bus.dispatch(
        CoreEvents.I18N_LOCALE_CHANGED,
        { locale: 'en', default_namespace: 'platform' },
        { source: 'system' },
    );
}

function sheetRoot(): HTMLElement {
    const sheet = document.querySelector('platform-service-switcher-sheet');
    if (!(sheet instanceof HTMLElement) || sheet.shadowRoot === null) {
        throw new Error('service switcher required');
    }
    return sheet;
}

describe('service switcher title tracking', function () {
    this.timeout(20_000);

    beforeEach(async () => {
        resetPlatformState();
        setDefaultI18nNamespace('platform');
        bootstrapTestBus({ factories: [] });
        seedPlatform();
        await ensureTokensLoaded();
        await setViewport({ width: 420, height: 860 });
        document.body.style.margin = '0';
        document.body.style.background = 'var(--bg-primary)';
    });

    afterEach(() => {
        document.querySelectorAll('platform-service-switcher-sheet, platform-bottom-sheet-stack').forEach((node) => node.remove());
        fixtureCleanup();
    });

    it('заголовки меню стоят на общем трекинге', async () => {
        const stage = await fixture<TestEl>(html`
            <div>
                <span id="probe" style="display:none;font-size:var(--text-xs);letter-spacing:var(--tracking-wide);"></span>
                <platform-bottom-sheet-stack></platform-bottom-sheet-stack>
            </div>
        `);
        getPlatformBus().dispatch(CoreEvents.UI_BOTTOM_SHEET_OPEN_REQUESTED, {
            kind: 'platform.service_switcher',
            props: {},
        });
        await elementUpdated(stage);
        seedPlatform();
        await waitUntil(() => {
            const sheet = document.querySelector('platform-service-switcher-sheet');
            const text = sheet instanceof HTMLElement ? sheet.shadowRoot?.textContent ?? '' : '';
            return text.includes('Menu') && text.includes('Services') && text.includes('Quick access');
        }, 'service switcher ready', { timeout: 4000 });

        const probe = document.querySelector('#probe');
        const title = sheetRoot().shadowRoot?.querySelector('.section-title');
        if (!(probe instanceof HTMLElement) || !(title instanceof HTMLElement)) {
            throw new Error('service switcher title required');
        }
        expect(getComputedStyle(title).letterSpacing).to.equal(getComputedStyle(probe).letterSpacing);

        await waitUntil(() => {
            const panel = sheetRoot().shadowRoot?.querySelector('.panel');
            return panel instanceof HTMLElement && panel.getBoundingClientRect().top < 200;
        }, 'service switcher on screen', { timeout: 4000 });
        const panel = sheetRoot().shadowRoot?.querySelector('.panel');
        const quick = [...(sheetRoot().shadowRoot?.querySelectorAll('.section-title') ?? [])]
            .find((node) => node.textContent === 'Quick access');
        const links = quick instanceof HTMLElement ? quick.parentElement?.querySelector('.links') : null;
        const lastLink = links instanceof HTMLElement ? links.querySelector('.link-btn:last-child') : null;
        if (!(panel instanceof HTMLElement) || !(lastLink instanceof HTMLElement)) {
            throw new Error('service switcher panel required');
        }
        // Measure the settled panel, since the capture command finishes active transitions.
        await Promise.all(panel.getAnimations().map(animation => animation.finished));
        const panelBox = panel.getBoundingClientRect();
        const lastBox = lastLink.getBoundingClientRect();
        const height = Math.min(
            Math.ceil(lastBox.bottom - panelBox.top + 8),
            panelBox.height,
        );
        if (panelBox.y < 0 || height < 80) {
            throw new Error(`switcher box ${panelBox.x},${panelBox.y} ${panelBox.width}x${height}`);
        }
        await executeServerCommand('review-screenshot', {
            path: SHOT,
            x: panelBox.x,
            y: Math.max(0, panelBox.y),
            width: panelBox.width,
            height,
        });

        const bus = getPlatformBus();
        const sheet = sheetRoot();
        const anchors = [...(sheet.shadowRoot?.querySelectorAll<HTMLAnchorElement>('a.link-btn') ?? [])];
        const expected = ['dashboard', 'team', 'billing', 'api-keys'].map(key =>
            '/' + FRONTEND_ROUTES.find(route => route.key === key)?.path);
        expect(anchors.map(link => new URL(link.href).pathname)).to.deep.equal(['/sync/support', ...expected]);
        expect(anchors[0]?.getAttribute('data-menu-action')).to.equal('support');
        expect(anchors[0]?.rel).to.equal('noopener noreferrer');
        const command = getComputedStyle(lastLink);
        for (const anchor of anchors) {
            const style = getComputedStyle(anchor);
            expect(style.color).to.equal(command.color);
            expect(style.fontSize).to.equal(command.fontSize);
        }
        bus.dispatch(CoreEvents.I18N_LOCALE_LOADED, { locale: 'ru', bundle: { platform: platformRu } });
        bus.dispatch(CoreEvents.I18N_LOCALE_CHANGED, { locale: 'ru', default_namespace: 'platform' });
        await elementUpdated(sheet);
        expect(sheet.shadowRoot?.querySelector('.heading')?.textContent).to.equal(platformRu.service_switcher.heading);
        expect(panel.getAttribute('aria-label')).to.equal(platformRu.service_switcher.heading);
        expect(sheet.shadowRoot?.querySelector('.user-card platform-notification-manager')).to.exist;
        await setViewport({width: 320, height: 750});
        for (const button of sheet.shadowRoot?.querySelectorAll('.link-btn') ?? []) {
            expect(button.scrollWidth).to.be.at.most(button.clientWidth + 1);
        }
    });
});
