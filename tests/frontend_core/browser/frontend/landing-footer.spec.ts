import { setViewport } from '@web/test-runner-commands';
import { PLATFORM_LOCALE_STORAGE_KEY } from '@platform/lib/utils/i18n-initial-locale.js';
import { expect, fixture, fixtureCleanup, html, nextFrame, waitUntil } from '../helpers/render.js';
import { ensureTokensLoaded, qs, shadow } from '../helpers/dom.js';
import { bootstrapTestBus, resetPlatformState } from '../helpers/reset.js';
import { publicSiteBundleOp } from '../../../../apps/frontend/ui/events/resources/public-site.resource.js';
import { cookieConsentSlice } from '../../../../apps/frontend/ui/events/resources/cookie-consent.resource.js';
import '../../../../apps/frontend/ui/pages/about-page.js';

describe('Отчёт о проверке Linnex MCP', function () {
    this.timeout(30000);
    const initialLocale = localStorage.getItem(PLATFORM_LOCALE_STORAGE_KEY);
    const initialPath = location.href;
    beforeEach(() => resetPlatformState());
    afterEach(async () => {
        fixtureCleanup();
        resetPlatformState();
        history.replaceState({}, '', initialPath);
        if (initialLocale === null) localStorage.removeItem(PLATFORM_LOCALE_STORAGE_KEY);
        else localStorage.setItem(PLATFORM_LOCALE_STORAGE_KEY, initialLocale);
        await setViewport({ width: 1360, height: 900 });
    });

    for (const locale of ['ru', 'en']) {
        it(`отделяет инструкцию от отчёта и показывает источник оценки (${locale})`, async () => {
            const prefix = locale === 'en' ? '/en' : '';
            localStorage.setItem(PLATFORM_LOCALE_STORAGE_KEY, locale);
            history.replaceState({}, '', `${prefix}/about`);
            await ensureTokensLoaded();
            const bus = bootstrapTestBus({ factories: [publicSiteBundleOp, cookieConsentSlice] });
            await waitUntil(() => Boolean(bus.getState().i18n.translations[locale]?.landing));
            const page = await fixture<HTMLElement>(html`<about-page></about-page>`);
            const root = shadow(qs(shadow(page), 'landing-footer'));
            const header = shadow(qs(shadow(page), 'landing-header'));
            const support = prefix + '/support';
            for (const link of [qs<HTMLAnchorElement>(header, '.nav-link[href$="/support"]'),
                qs<HTMLAnchorElement>(header, '.mobile-secondary-link[href$="/support"]'),
                qs<HTMLAnchorElement>(root, '.footer-link[href$="/support"]')]) {
                expect(link.pathname).to.equal(support);
                expect(link.textContent?.trim()).to.equal(locale === 'ru' ? 'Поддержка' : 'Support');
            }
            expect(qs<HTMLAnchorElement>(root, '.footer-email').href).to.equal('mailto:support@linnex.io');
            const docs = `/documentation${prefix}/`;
            expect(qs<HTMLAnchorElement>(root, 'a[href$="/mcp/"]').pathname).to.equal(docs + 'mcp/');
            const report = qs<HTMLAnchorElement>(root, '.mcp-report');
            expect(report.href).to.equal(`https://agentbouncer.io/${locale}/scan/linnex-io-mcp`);
            expect(report.textContent).to.contain('AgentBouncer');
            const badge = qs<HTMLImageElement>(report, 'img');
            expect(badge.getAttribute('src')).to.equal(docs + 'assets/images/linnex-mcp-security.svg');
            await badge.decode();
            expect(badge.naturalWidth).to.be.greaterThan(0);
            expect(badge.alt).to.contain('Linnex MCP').and.contain('100/100').and.contain('A+');
            await document.fonts.ready;
            for (const width of [1440, 768, 390]) {
                await setViewport({ width, height: width === 390 ? 844 : 1024 });
                await nextFrame();
                const rect = report.getBoundingClientRect();
                expect(rect.height).to.be.at.least(44);
                expect(rect.left).to.be.at.least(0);
                expect(rect.right).to.be.at.most(width);
                report.focus({ preventScroll: true });
                expect(root.activeElement).to.equal(report);
            }
        });
    }
});
