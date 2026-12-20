import { contrast } from '../helpers/contrast.js';
import { executeServerCommand, setViewport } from '@web/test-runner-commands';
import { fixture, html, expect, elementUpdated } from '../helpers/render.js';
import { CoreEvents, getPlatformBus } from '@platform/lib/events/index.js';
import { resetPlatformState, bootstrapTestBus } from '../helpers/reset.js';
import { ensureTokensLoaded, qs, shadow, type TestEl } from '../helpers/dom.js';
import '@platform/lib/components/fields/platform-field.js';
import '@platform/lib/components/platform-button.js';

describe('Linnex controls in context', () => {
    beforeEach(async () => {
        resetPlatformState();
        bootstrapTestBus();
        await ensureTokensLoaded();
        document.body.style.margin = '0';
    });

    for (const theme of ['light', 'dark']) {
        for (const width of [320, 390, 1440]) {
            it(`${theme} / ${width} — aligns controls, keeps contrast and full labels`, async () => {
                document.documentElement.dataset.theme = theme;
                await setViewport({ width, height: 1600 });
                const sizes = [['default', 44, 10], ['compact', 36, 9], ['dense', 32, 8]] as const;
                const root = await fixture<TestEl>(html`
                    <section style="background:var(--bg-surface);color:var(--text-primary);padding:24px;max-width:960px;font-family:var(--font-sans)">
                        <h2 style="font-size:22px;margin:0 0 24px">Параметры запуска</h2>
                        ${sizes.map(([density]) => html`
                            <div data-size=${density} style="display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,160px),1fr));gap:14px;align-items:end;margin-bottom:24px">
                                <platform-field label="Название" mode="edit" value="Анализ заявок" pill-density=${density}></platform-field>
                                <platform-field label="Сценарий" mode="edit" type="enum" value="Поддержка"
                                    .config=${{values: ['Поддержка', 'Продажи']}} pill-density=${density}></platform-field>
                                <platform-field label="Лимит" mode="edit" type="integer" .value=${0} pill-density=${density}></platform-field>
                                <platform-field label="Срок" mode="edit" type="date" .value=${'2026-12-18'} pill-density=${density}></platform-field>
                                <platform-button density=${density}>Сохранить</platform-button>
                            </div>`)}
                        <platform-field mode="edit" label="Адрес электронной почты для уведомлений о завершении обработки"
                            input-type="email" value="team@" error="Укажите домен после @"></platform-field>
                    </section>`);
                await elementUpdated(root);
                await document.fonts.ready;
                const bus = getPlatformBus();
                bus.dispatch(CoreEvents.I18N_LOCALE_CHANGED, { locale: 'ru', default_namespace: 'platform' }, { source: 'system' });
                await elementUpdated(root);
                const date = qs(shadow(qs(root, 'platform-field[type="date"]')), 'platform-field-date');
                const picker = qs(shadow(date), 'platform-date-picker');
                await elementUpdated(picker);
                expect(qs(shadow(picker), '.trigger-text').textContent?.trim()).to.equal('18.12.2026');
                for (const [density, height, radius] of sizes) {
                    const row = qs(root, `[data-size="${density}"]`);
                    const button = qs(shadow(qs(row, 'platform-button')), 'button');
                    const face = getComputedStyle(button);
                    expect(contrast(face.color, face.backgroundColor)).to.be.at.least(4.5);
                    expect(button.getBoundingClientRect().height).to.equal(height);
                    expect(face.borderRadius).to.equal(`${radius}px`);
                    for (const field of row.querySelectorAll('platform-field')) {
                        const box = qs(shadow(qs(shadow(field), 'platform-field-shell')), 'fieldset');
                        const css = getComputedStyle(box);
                        const context = `${density} / ${field.getAttribute('label')}`;
                        expect(box.getBoundingClientRect().height, context).to.equal(height);
                        expect(css.borderRadius, context).to.equal(face.borderRadius);
                        expect(contrast(css.borderTopColor, css.backgroundColor), context).to.be.at.least(3);
                        if (width === 1440) {
                            expect(box.getBoundingClientRect().bottom, context).to.equal(button.getBoundingClientRect().bottom);
                        }
                    }
                }
                expect(document.documentElement.scrollWidth).to.be.at.most(width);
                const caption = qs(shadow(qs(shadow(qs(root, 'section > platform-field')), 'platform-field-shell')), '.field-pill-label');
                expect(caption.scrollWidth).to.be.at.most(caption.clientWidth + 1);
                const first = shadow(qs(root, 'platform-field'));
                const field = qs(shadow(qs(first, 'platform-field-shell')), 'fieldset');
                const input = qs<HTMLInputElement>(shadow(qs(first, 'platform-field-string')), 'input');
                const before = field.getBoundingClientRect();
                input.focus();
                await Promise.allSettled(field.getAnimations().map(animation => animation.finished));
                const focused = getComputedStyle(field);
                expect(field.matches(':focus-within')).to.equal(true);
                expect(focused.outlineOffset).to.equal('0px');
                expect(focused.boxShadow).to.match(/0px 0px 0px 2px$/);
                expect(field.getBoundingClientRect().toJSON()).to.deep.equal(before.toJSON());
                const box = root.getBoundingClientRect();
                await executeServerCommand('review-screenshot', {
                    path: `/tmp/linnex-controls-${theme}-${width}.png`,
                    x: box.x, y: box.y, width: box.width, height: box.height,
                });
            });
        }
    }
});
