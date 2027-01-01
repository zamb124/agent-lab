/** Геометрия одной команды и поля в форме и на панели с мышью и сенсорным вводом. */
import { fixture, html, expect } from '../helpers/render.js';
import { resetPlatformState, bootstrapTestBus } from '../helpers/reset.js';
import { ensureTokensLoaded, qsa, qs, shadow, type TestEl } from '../helpers/dom.js';
import { FLOW_UI_HTML_THEME_FALLBACKS, readThemeTokens } from '@platform/lib/flow-ui/runtime/html-sandbox.js';
import '@platform/lib/components/fields/platform-field.js';
import '@platform/lib/components/platform-button.js';
import '@platform/lib/components/platform-price-chip.js';
import { expectControlSpacing, expectToolbarGeometry } from '../helpers/control-geometry.js';
import { buttonStyles, compactIconAction } from '@platform/lib/styles/shared/button.styles.js';
import { priceActionStyles } from '@platform/lib/styles/shared/price-action.styles.js';

describe('Геометрия элементов UI Kit', () => {
    beforeEach(async () => {
        resetPlatformState();
        bootstrapTestBus();
        await ensureTokensLoaded();
    });

    it('passes the host control, thumbnail and chip radii to HTML blocks', async () => {
        const host = await fixture<HTMLElement>(html`<div></div>`);
        for (const [name, token] of [
            ['--flow-ui-control-radius', '--control-radius'],
            ['--flow-ui-radius-sm', '--radius-sm'],
            ['--flow-ui-radius-md', '--radius-md'],
            ['--flow-ui-radius-full', '--radius-full'],
        ] as const) {
            const value = getComputedStyle(document.documentElement).getPropertyValue(token).trim();
            expect(value).not.to.equal('');
            expect(FLOW_UI_HTML_THEME_FALLBACKS[name]).to.equal(value);
            host.style.setProperty(name, '13px');
            expect(readThemeTokens(host)[name]).to.equal('13px');
        }
    });

    it('выравнивает ссылку, нативную и платформенную кнопки в строке', async () => {
        const row = await fixture<HTMLElement>(html`<div class="row-test">
            <style>
                .row-test { display: flex; align-items: center; gap: var(--toolbar-action-gap); }
                .row-test > :is(a, button) { ${compactIconAction.cssText} }
            </style>
            <a href="#qr" aria-label="QR">↗</a>
            <button type="button" aria-label="Remove">×</button>
            <platform-button icon-only density="compact" icon="refresh" aria-label="Refresh"></platform-button>
        </div>`);
        const controls = [qs(row, 'a'), qs(row, 'button'), qs(shadow(qs(row, 'platform-button')), 'button')];
        expectToolbarGeometry(controls);
        expectControlSpacing(controls, 4);
        const touch = matchMedia('(pointer: coarse), (hover: none)').matches;
        for (const control of controls) {
            const size = touch ? 48 : 32;
            expect(control.getBoundingClientRect().width).to.equal(size);
            expect(control.getBoundingClientRect().height).to.equal(size);
        }
    });

    it('сохраняет круглую форму нативных кнопок при растяжении строки', async () => {
        const row = await fixture<HTMLElement>(html`<div style="display:flex;height:88px">
            <style>${buttonStyles.cssText}</style>
            <button class="btn btn-ghost icon-only" aria-label="Close">×</button>
            <button class="btn btn-secondary sm icon-only" aria-label="Back">←</button>
        </div>`);
        const box = row.getBoundingClientRect();
        for (const button of qsa(row, 'button')) {
            const rect = button.getBoundingClientRect();
            expect(rect.width).to.be.greaterThan(0);
            expect(rect.width).to.equal(rect.height);
            expect(rect.top + rect.height / 2).to.be.closeTo(box.top + box.height / 2, 0.5);
            expect(getComputedStyle(button).borderRadius).to.equal('9999px');
        }
    });

    for (const dir of ['ltr', 'rtl']) {
        it(`${dir} keeps both price targets flush and rounds only the outer edges`, async () => {
            const row = await fixture<HTMLElement>(html`<div dir=${dir}>
                <style>${buttonStyles.cssText} ${priceActionStyles.cssText}</style>
                <span class="price-action"><button class="btn sm">Format</button>
                    <platform-price-chip action="formatting" compact></platform-price-chip></span>
                <span class="price-action"><platform-button icon-only icon="upload" aria-label="Upload"></platform-button>
                    <platform-price-chip action="indexing" compact></platform-price-chip></span>
                <span class="price-action"><platform-button toolbar>Check</platform-button>
                    <platform-price-chip action="sandbox" compact></platform-price-chip></span>
            </div>`);
            const full = getComputedStyle(row).getPropertyValue('--radius-full').trim();
            const corners = (el: Element) => {
                const s = getComputedStyle(el);
                return [s.borderStartStartRadius, s.borderEndStartRadius, s.borderStartEndRadius, s.borderEndEndRadius];
            };
            for (const group of qsa(row, '.price-action')) {
                const host = qs(group, 'button, platform-button');
                const command = host.shadowRoot ? qs(host.shadowRoot, 'button') : host;
                const price = qs(shadow(qs(group, 'platform-price-chip')), 'button');
                expect(corners(command), host.outerHTML).to.deep.equal([full, full, '0px', '0px']);
                expect(corners(price)).to.deep.equal(['0px', '0px', full, full]);
            }
        });
    }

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
