import { isI18nBundleReady } from '@platform/lib/events/effects/i18n.effect.js';
import { fixture, html, expect, waitUntil } from '../helpers/render.js';
import { bootstrapTestBus, resetPlatformState } from '../helpers/reset.js';
import { CoreEvents, getPlatformBus } from '@platform/lib/events/index.js';
import { PlatformElement } from '@platform/lib/platform-element/index.js';
import { renderSandboxTime, sandboxTimeStyles } from '@platform/lib/components/sandbox-time.js';
import ru from '../../../../core/i18n/translations/ru/platform.json' with { type: 'json' };
import en from '../../../../core/i18n/translations/en/platform.json' with { type: 'json' };

class SandboxTimeHost extends PlatformElement {
    static i18nNamespace = 'platform';
}
customElements.define('sandbox-time-host', SandboxTimeHost);

describe('Company code time', () => {
    beforeEach(() => { resetPlatformState(); bootstrapTestBus(); });

    for (const [locale, platform, price, empty, date] of [
        ['ru', ru, '0,01 ₽/с', 'Бесплатное время закончилось', '1 января'],
        ['en', en, '₽0.01/s', 'Free time used up', 'January 1'],
    ] as const) {
        it(`shows a single rate and UTC renewal in ${locale}`, async () => {
            const host = await fixture<SandboxTimeHost>(html`<sandbox-time-host></sandbox-time-host>`);
            const bus = getPlatformBus();
            // Bootstrap loads its own locale asynchronously and can otherwise replace the test language.
            await waitUntil(() => isI18nBundleReady(bus.getState().i18n), 'initial locale ready');

            bus.dispatch(CoreEvents.I18N_LOCALE_LOADED, { locale, bundle: { platform } }, { source: 'system' });
            bus.dispatch(CoreEvents.I18N_LOCALE_CHANGED, { locale, default_namespace: 'platform' }, { source: 'system' });
            for (const remaining_ms of [600000, 300000, 50, 0]) {
                const quota = { included_ms: 600000, remaining_ms, price_per_second: 0.01, renews_at: '2027-01-01T00:00:00Z' };
                const root = await fixture<HTMLElement>(html`
                    <div style="width:280px">
                        <style>${sandboxTimeStyles.cssText}</style>
                        ${renderSandboxTime(host, quota)}
                    </div>
                `);
                const text = root.querySelector('section')?.textContent ?? '';
                expect(text).to.include('10').and.include(price).and.include(date);
                expect(text.includes(empty)).to.equal(remaining_ms === 0);
                if (remaining_ms === 50) expect(text).to.include(locale === 'ru' ? '0,05' : '0.05');
                expect(root.querySelector('[role=progressbar]')?.getAttribute('aria-valuenow'))
                    .to.equal(String(100 * remaining_ms / 600000));
                expect(root.scrollWidth).to.equal(root.clientWidth);
            }
        });
    }
});
