import { expect, fixture, html } from '../../../../frontend_core/browser/helpers/render.js';
import { ensureTokensLoaded, shadow } from '../../../../frontend_core/browser/helpers/dom.js';
import { bootstrapTestBus, resetPlatformState } from '../../../../frontend_core/browser/helpers/reset.js';
import { installFetchMock } from '../../../../frontend_core/browser/helpers/fake-fetch.js';
import { contrast } from '../../../../frontend_core/browser/helpers/contrast.js';
import { COLOR_PALETTE } from '@platform/lib/utils/color-palette.js';
import type { PlatformCalendar } from '@platform/lib/components/platform-calendar.js';
import '@platform/lib/components/platform-calendar.js';

describe('platform-calendar-modal', () => {
    let api: ReturnType<typeof installFetchMock>;
    afterEach(() => api.uninstall());
    beforeEach(async () => {
        resetPlatformState();
        bootstrapTestBus();
        await ensureTokensLoaded();
        api = installFetchMock();
        api.respondJson('GET', '/api/team/members', { items: [] });
        api.respondJson('GET', '/api/mail/bindings/me', { items: [], can_admin: false });
        api.respondJson('POST', '/api/calendar/events/list', { events: [] });
    });

    for (const theme of ['light', 'dark']) {
        it(`preserves timed event positioning and palette contrast in ${theme}`, async () => {
            document.documentElement.dataset.theme = theme;
            const calendar = await fixture<PlatformCalendar>(html`<platform-calendar></platform-calendar>`);
            const chip = document.createElement('button');
            chip.className = 'day-event-block event-chip';
            shadow(calendar).append(chip);
            for (const { key, dot } of COLOR_PALETTE) {
                chip.style.cssText = calendar._eventStyle({
                    event_id: key, timezone: 'UTC', start_at: '2026-12-18T09:00:00Z', end_at: '2026-12-18T10:00:00Z',
                    metadata: { event_color: key },
                });
                // Read the actual palette endpoint, not a transient interpolation between two colors.
                chip.style.transition = 'none';
                expect(chip.style.getPropertyValue('--event-color').trim()).to.equal(dot);
                const { color, backgroundColor, position } = getComputedStyle(chip);
                expect(position).to.equal('absolute');
                expect(contrast(color, backgroundColor), key).to.be.at.least(4.5);
            }
        });
    }
});
