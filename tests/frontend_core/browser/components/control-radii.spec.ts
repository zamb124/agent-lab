/** Геометрия одной команды и поля в форме и на панели с мышью и сенсорным вводом. */
import { fixture, html, expect } from '../helpers/render.js';
import { resetPlatformState, bootstrapTestBus } from '../helpers/reset.js';
import { ensureTokensLoaded, qsa, qs, shadow, type TestEl } from '../helpers/dom.js';
import '@platform/lib/components/fields/platform-field.js';
import '@platform/lib/components/platform-button.js';

describe('Геометрия элементов UI Kit', () => {
    beforeEach(async () => {
        resetPlatformState();
        bootstrapTestBus();
        await ensureTokensLoaded();
    });

    for (const density of ['default', 'compact', 'dense']) {
        it(`${density} сохраняет радиус формы и общую высоту капсул панели`, async () => {
            const row = await fixture<TestEl>(html`
                <div>
                    <platform-field type="string" mode="edit" pill-density="${density}"></platform-field>
                    <platform-field type="string" mode="edit" pill-density="${density}" toolbar></platform-field>
                    <platform-button density="${density}">Save</platform-button>
                    <platform-button toolbar density="${density}">Run</platform-button>
                    <platform-button toolbar density="${density}" icon-only icon="plus" aria-label="Add"></platform-button>
                </div>
            `);
            const theme = getComputedStyle(row);
            const full = theme.getPropertyValue('--radius-full').trim();
            const token = density === 'default' ? '--control-radius' : `--control-radius-${density}`;
            const form = theme.getPropertyValue(token).trim();
            const fields = qsa(row, 'platform-field').map(field =>
                qs(shadow(qs(shadow(field), 'platform-field-shell')), 'fieldset.field-pill'),
            );
            const buttons = qsa(row, 'platform-button').map(el => qs(shadow(el), 'button'));
            const radius = (el: Element) => getComputedStyle(el).borderRadius;
            expect(fields.map(radius)).to.deep.equal([form, full]);
            expect(buttons.map(radius)).to.deep.equal([form, full, full]);
            const commands = buttons.slice(1).map(el => el.getBoundingClientRect());
            expect(commands[1]?.width).to.equal(commands[1]?.height);
            expect(commands[1]?.height).to.equal(commands[0]?.height);
            expect(fields[1]?.getBoundingClientRect().height).to.equal(commands[0]?.height);
        });
    }
});
