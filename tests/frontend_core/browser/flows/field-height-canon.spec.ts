import { fixture, fixtureCleanup, html, expect, nextFrame } from '../helpers/render.js';
import { resetPlatformState, bootstrapTestBus } from '../helpers/reset.js';
import '@platform/lib/components/fields/platform-field.js';
import '@platform/lib/components/platform-date-picker.js';
import '@platform/lib/components/platform-searchable-combobox.js';
import { ensureTokensLoaded, qs, shadow, type TestEl } from '../helpers/dom.js';

describe('flows filters field height canon', () => {
    beforeEach(async () => { resetPlatformState(); bootstrapTestBus(); await ensureTokensLoaded(); });
    afterEach(() => fixtureCleanup());

    it('labeled compact filter controls share the same height', async () => {
        const el = await fixture<TestEl>(html`
            <div
                style="
                    --field-pill-bg: rgba(15, 23, 42, 0.04);
                    --field-pill-border: rgba(15, 23, 42, 0.06);
                    --field-pill-padding-y: 14px;
                    --field-pill-padding-x: 18px;
                    --field-pill-gap: 8px;
                    --field-pill-label-size: 11px;
                    --field-pill-label-line: 1.1;
                    --field-pill-label-weight: 600;
                    --field-pill-label-letter: 0.04em;
                    --field-pill-input-size: 17px;
                    --field-pill-input-weight: 600;
                    --field-pill-input-line: 1.45;
                    --field-pill-compact-padding-y: 6px;
                    --field-pill-compact-padding-x: 12px;
                    --field-pill-compact-gap: 4px;
                    --field-pill-compact-input-size: 13px;
                    --field-pill-compact-input-weight: 500;
                    --field-pill-number-spin-height: 40px;
                    display: flex;
                    gap: 8px;
                    align-items: flex-start;
                    width: 960px;
                "
            >
                <platform-searchable-combobox
                    density="compact"
                    .label=${'user_id'}
                    .placeholder=${'user_id'}
                ></platform-searchable-combobox>
                <platform-field
                    type="string"
                    mode="edit"
                    pill-density="compact"
                    .label=${'branch_id'}
                    .placeholder=${'branch_id'}
                ></platform-field>
                <platform-date-picker
                    compact
                    mode="datetime"
                    .label=${'Создано от'}
                ></platform-date-picker>
            </div>
        `);
        await nextFrame();

        const controls = [
            qs(el!, 'platform-searchable-combobox'),
            qs(el!, 'platform-field'),
            qs(el!, 'platform-date-picker'),
        ];
        const radius = getComputedStyle(el).getPropertyValue('--control-radius-compact').trim();
        for (const control of controls) {
            const shell = qs(shadow(control), 'platform-field-shell');
            expect(getComputedStyle(qs(shadow(shell), '.field-pill')).borderRadius).to.equal(radius);
        }
        const heights = controls.map((control) => control.getBoundingClientRect().height);
        const delta = Math.max(...heights) - Math.min(...heights);
        expect(delta, `combobox, field, date picker: ${heights.join(', ')}`).to.be.lessThan(1);
    });
});
