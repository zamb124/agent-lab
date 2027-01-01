import '@platform/lib/components/layout/page-header.js';
import { renderIndexingUpload } from '@platform/lib/components/layout/indexing-upload.js';
import { cardFrame, cardSurface, cardStack, compactCardStack } from '@platform/lib/styles/shared/glass.styles.js';
import { responsiveColumns } from '@platform/lib/styles/shared/grid.styles.js';
import { categoryStrip, filterGroupStyles, renderFilterTag } from '@platform/lib/components/filter-tag.js';
import { thumbnail } from '@platform/lib/styles/shared/thumbnail.styles.js';
import { photoPickerStyles, renderPhotoPicker } from '@platform/lib/components/photo-picker.js';
import { avatarFrame } from '@platform/lib/components/user-avatar.js';
import { iconTile } from '@platform/lib/styles/shared/icon-tile.styles.js';
import '@platform/lib/components/platform-icon.js';
import '@platform/lib/components/platform-empty-state.js';
import { renderConversationSkeleton, renderSkeletonRows } from '@platform/lib/components/loading-skeleton.js';
import { skeletonStyles } from '@platform/lib/styles/shared/motion.styles.js';
import '@platform/lib/components/platform-metric-card.js';
import { progressStyles, renderMeter, renderProgress } from '@platform/lib/components/progress.js';
import { FileDropZone, fileDropZoneStyles } from '@platform/lib/components/file-drop-zone.js';
/** Геометрия одной команды и поля в форме и на панели с мышью и сенсорным вводом. */
import { fixture, html, expect } from '../helpers/render.js';
import { resetPlatformState, bootstrapTestBus } from '../helpers/reset.js';
import { ensureTokensLoaded, qsa, qs, shadow, type TestEl } from '../helpers/dom.js';
import { FLOW_UI_HTML_THEME_FALLBACKS, readThemeTokens } from '@platform/lib/flow-ui/runtime/html-sandbox.js';
import '@platform/lib/components/fields/platform-field.js';
import '@platform/lib/components/platform-button.js';
import '@platform/lib/components/platform-price-chip.js';
import { expectControlSpacing, expectToolbarGeometry } from '../helpers/control-geometry.js';
import { buttonStyles, compactIconAction, regularIconAction, toolbarIconAction } from '@platform/lib/styles/shared/button.styles.js';
import '@platform/lib/components/platform-menu.js';
import { choiceRow, menuItem, menuList, menuStack, menuSurface, suggestionItem, suggestionList } from '@platform/lib/styles/shared/action-menu.styles.js';
import '@platform/lib/components/platform-segmented-control.js';
import '@platform/lib/components/platform-switch.js';
import { blockStyles } from '@platform/lib/flow-ui/blocks/block.styles.js';
import { compactControl, denseControl } from '@platform/lib/styles/shared/control.styles.js';
import { chipLabel, chipRemove, removableChip } from '@platform/lib/styles/shared/chip.styles.js';
import { baseStyles } from '@platform/lib/platform-element/styles.js';
import { countBadge, labelBadge, outlinedBadge, overlayCountBadge, statusDot, stepNumberBadge, updateIndicator } from '@platform/lib/styles/shared/badge.styles.js';
import '@platform/lib/components/platform-file-table.js';
import { memberDirectoryStyles, memberPanelStyles, responsiveTableStyles, formAlert, infoBanner, infoPanel, inlineAlert, inlineNotice, inlineSuccess, inlineWarning } from '@platform/lib/styles/shared/records.styles.js';
import { priceActionStyles } from '@platform/lib/styles/shared/price-action.styles.js';

describe('Геометрия элементов UI Kit', () => {
    beforeEach(async () => {
        resetPlatformState();
        bootstrapTestBus();
        await ensureTokensLoaded();
    });

    for (const dir of ['ltr', 'rtl']) {
        it(`автономные страницы выравнивают кнопки, ссылки и поля без основной темы при направлении ${dir}`, async () => {
            const response = await fetch('/core/frontend/static/assets/css/standalone-controls.css');
            expect(response.ok).to.equal(true);
            const host = await fixture<HTMLElement>(html`<div dir=${dir}>
                <select><option>Проект</option></select><button>Выбрать</button>
                <a class="btn" href="#">Перейти</a><input type="search"><button hidden>Ещё</button>
            </div>`);
            const root = host.attachShadow({ mode: 'open' });
            const sheet = new CSSStyleSheet();
            sheet.replaceSync(`:host { --control-height: initial; --control-radius: initial; } ${await response.text()}`);
            root.adoptedStyleSheets = [sheet];
            root.append(...Array.from(host.children));
            const height = matchMedia('(pointer: coarse), (hover: none)').matches ? 48 : 44;
            for (const control of root.querySelectorAll<HTMLElement>('select, button:not([hidden]), a, input')) {
                expect(control.offsetHeight).to.equal(height);
                expect(getComputedStyle(control).borderRadius).to.equal('10px');
            }
            expect(getComputedStyle(qs(root, 'select')).direction).to.equal(dir);
            expect(qs(root, '[hidden]').offsetHeight).to.equal(0);
        });

        it(`тумблеры Flow UI и платформы совпадают при направлении ${dir}`, async () => {
            const panel = await fixture<HTMLElement>(html`
                <section dir=${dir}>
                    <style>${blockStyles.cssText}</style>
                    <platform-switch checked></platform-switch>
                    <platform-switch size="sm" checked></platform-switch>
                    <label class="fu-toggle">
                        <input class="visually-hidden" type="checkbox" role="switch" checked>
                        <span class="fu-switch-track"></span>
                    </label>
                </section>
            `);
            const normal = shadow(qs(panel, 'platform-switch'));
            const small = shadow(qs(panel, 'platform-switch[size="sm"]'));
            const flow = qs(panel, '.fu-switch-track');
            for (const track of [qs(normal, '.track'), flow, qs(small, '.track')]) {
                const compact = track.getRootNode() === small;
                const thumb = getComputedStyle(track, '::after');
                expect(track.offsetWidth).to.equal(compact ? 36 : 44);
                expect(track.offsetHeight).to.equal(compact ? 20 : 26);
                expect(thumb.width).to.equal(compact ? '14px' : '20px');
                expect(thumb.insetInlineStart).to.equal('3px');
                expect(new DOMMatrix(thumb.transform).m41).to.equal((dir === 'rtl' ? -1 : 1) * (compact ? 16 : 18));
            }
            if (matchMedia('(pointer: coarse), (hover: none)').matches) {
                for (const target of [qs(normal, 'button'), qs(small, 'button'), qs(panel, 'label')]) {
                    expect(target.offsetHeight).to.be.at.least(48);
                    expect(target.offsetWidth).to.be.at.least(48);
                }
            }
        });
    }

    it('в RTL шкала заполняется справа и сохраняет пропорции торца', async () => {
        const panel = await fixture<HTMLElement>(html`
            <section dir="rtl" style="width: 200px">
                <style>${progressStyles.cssText}</style>
                ${renderMeter('Записи', 25)}
            </section>
        `);
        const track = qs(panel, '[role=meter]').getBoundingClientRect();
        const fill = qs(panel, '[role=meter] > span').getBoundingClientRect();
        expect(fill.width).to.equal(track.width);
        expect(track.right - fill.left).to.equal(50);
    });

    for (const theme of ['light', 'dark']) {
        it(`сетка карточек сохраняет радиусы и переносит длинные имена в теме ${theme}`, async () => {
            const panel = await fixture<HTMLElement>(html`
                <section class="grid-test" data-theme=${theme}>
                    <style>
                        .grid-test { display: grid; width: 176px; gap: 8px; ${responsiveColumns('auto-fit', 240).cssText} }
                        .grid-test.fill { ${responsiveColumns('auto-fill', 240).cssText} }
                        .grid-test .frame { ${cardFrame.cssText} }
                        .grid-test .surface { ${cardSurface.cssText} }
                        .grid-test .stack { ${cardStack.cssText} }
                        .grid-test .compact { ${compactCardStack.cssText} }
                    </style>
                    ${['frame', 'surface', 'stack', 'compact'].map(name => html`
                        <article class=${name}>${'LongCompanyName'.repeat(4)}</article>
                    `)}
                </section>
            `);
            const cards = Array.from(panel.querySelectorAll('article'));
            expect(panel.scrollWidth).to.equal(panel.clientWidth);
            for (const card of cards) {
                expect(getComputedStyle(card).borderRadius).to.equal('16px');
                expect(card.scrollWidth).to.equal(card.clientWidth);
            }
            panel.style.width = '488px';
            expect(cards[1]!.offsetTop).to.equal(cards[0]!.offsetTop);
            expect(cards[2]!.offsetTop).to.be.greaterThan(cards[0]!.offsetTop);
            cards.slice(1).forEach(card => card.remove());
            expect(cards[0]!.offsetWidth).to.equal(488);
            panel.classList.add('fill');
            expect(cards[0]!.offsetWidth).to.equal(240);
        });

        it(`сообщения в узкой панели переносят текст и сохраняют форму в теме ${theme}`, async () => {
            const panel = await fixture<HTMLElement>(html`
                <section class="notice-test" data-theme=${theme}>
                    <style>
                        .notice-test { width: 240px; padding: 12px; background: var(--bg-primary); font-family: var(--font-sans); }
                        .notice-test .help { ${infoBanner.cssText} }
                        .notice-test .panel { ${infoPanel.cssText} }
                        .notice-test .success { ${inlineSuccess.cssText} }
                        .notice-test .warning { ${inlineWarning.cssText} }
                        .notice-test .pending { ${inlineNotice.cssText} }
                        .notice-test .failure { ${inlineAlert.cssText} }
                        .notice-test .form-failure { ${formAlert.cssText} }
                        .notice-test > div + div { margin-block-start: var(--space-2); }
                    </style>
                    <div class="help">Ключ доступа виден только при создании.</div>
                    <div class="panel">Подробнее о настройках ${'a'.repeat(60)}</div>
                    <div class="success">Подключение установлено.</div>
                    <div class="pending">Сохраняем изменения…</div>
                    <div class="warning"><platform-icon name="alert-triangle" size="16"></platform-icon>
                        <span>Файл ${'a'.repeat(42)}.pdf недоступен.</span>
                    </div>
                    <div class="failure"><platform-icon name="alert-circle" size="16"></platform-icon>
                        <span>Ошибка сохранения файла ${'a'.repeat(42)}.pdf</span>
                    </div>
                    <div class="form-failure">Не удалось войти. Повторите попытку.</div>
                </section>
            `);
            for (const message of qsa(panel, 'div')) {
                expect(getComputedStyle(message).borderRadius).to.equal('12px');
                expect(message.scrollWidth).to.be.at.most(message.clientWidth);
            }
            const warning = getComputedStyle(qs(panel, '.warning'));
            expect(warning.padding).to.equal(getComputedStyle(qs(panel, '.pending')).padding);
            expect(warning.padding).to.equal(getComputedStyle(qs(panel, '.success')).padding);
            expect(getComputedStyle(qs(panel, '.panel')).marginBottom).to.equal('0px');
            expect(warning.padding).to.equal(getComputedStyle(qs(panel, '.failure')).padding);
            for (const icon of qsa(panel, 'platform-icon')) {
                expect(icon.getBoundingClientRect().width).to.equal(16);
            }
        });
    }

    for (const theme of ['light', 'dark']) {
        it(`метки с удалением сохраняют высоту и видимость кнопки в теме ${theme}`, async () => {
            const panel = await fixture<HTMLElement>(html`
                <section class="chips-test" data-theme=${theme}>
                    <style>
                        .chips-test { display: grid; grid-template-columns: minmax(0, 1fr); justify-items: start;
                            gap: 8px; width: 232px; padding: 12px; font-family: var(--font-sans);
                            background: var(--bg-primary); color: var(--text-primary); }
                        .chips-test div { ${removableChip.cssText} background: var(--glass-solid-medium); }
                        .chips-test .outlined { border: 1px solid var(--border-subtle); }
                        .chips-test span { ${chipLabel.cssText} }
                        .chips-test button { ${chipRemove.cssText} }
                    </style>
                    ${['Мария Смирнова', 'Соглашение_о_сотрудничестве_финал.pdf'].map((name, i) => html`
                        <div class=${i ? 'outlined' : ''}>
                            <platform-icon name=${i ? 'attach' : 'user'} size="14"></platform-icon>
                            <span>${name}</span>
                            <button type="button" aria-label="Удалить"><platform-icon name="close" size="14"></platform-icon></button>
                        </div>
                    `)}
                </section>
            `);
            const chips = qsa(panel, 'div');
            expect(chips[0]!.offsetHeight).to.equal(chips[1]!.offsetHeight);
            expect(panel.scrollWidth).to.equal(panel.clientWidth);
            const touch = matchMedia('(pointer: coarse), (hover: none)').matches;
            for (const chip of chips) {
                const remove = qs(chip, 'button');
                expect(remove.offsetWidth).to.equal(touch ? 48 : 24);
                expect(remove.offsetHeight).to.equal(remove.offsetWidth);
                expect(remove.getBoundingClientRect().right).to.be.at.most(chip.getBoundingClientRect().right);
                expect(getComputedStyle(remove).borderRadius).to.equal('9999px');
                expect(getComputedStyle(chip).borderRadius).to.equal('9999px');
            }
        });

        it(`подсказки сохраняют отступы и переносят длинные адреса в теме ${theme}`, async () => {
            const panel = await fixture<HTMLElement>(html`
                <section class="suggest-test" data-theme=${theme}>
                    <style>
                        .suggest-test { ${suggestionList.cssText} width: 220px; font-family: var(--font-sans); }
                        .suggest-test button { ${suggestionItem.cssText} }
                        .suggest-test small { color: var(--text-secondary); font-size: var(--text-xs); }
                    </style>
                    <button type="button" class="active">Мария Смирнова</button>
                    <button type="button"><span>Алексей Иванов</span><small>alexey.ivanov@engineering.example.org</small></button>
                    <button type="button">Анна Крылова</button>
                </section>
            `);
            const options = qsa(panel, 'button');
            const style = getComputedStyle(panel);
            expect(style.borderRadius).to.equal('16px');
            expect(panel.scrollWidth).to.equal(panel.clientWidth);
            expect(options[0]!.offsetHeight).to.equal(options[2]!.offsetHeight);
            expect(options[1]!.offsetTop - options[0]!.offsetTop - options[0]!.offsetHeight).to.be.at.least(4);
            for (const option of options) {
                expect(getComputedStyle(option).borderRadius).to.equal('8px');
                expect(option.offsetHeight).to.be.at.least(parseFloat(style.getPropertyValue('--toolbar-action-height')));
            }
        });

        it(`вкладки Flow UI и сегменты сохраняют общий размер и промежуток в теме ${theme}`, async () => {
            const panel = await fixture<HTMLElement>(html`
                <section data-theme=${theme} style="padding: 16px; width: 270px; display: grid; gap: 12px; background: var(--bg-primary); font-family: var(--font-sans);">
                    <style>${blockStyles.cssText}</style>
                    <platform-segmented-control value="a" .items=${[
                        { value: 'a', label: 'Обзор' }, { value: 'b', label: 'История' },
                    ]}></platform-segmented-control>
                    <div class="fu-tabs"><nav role="tablist">
                        <button role="tab" aria-selected="true">Обзор</button>
                        <button role="tab" aria-selected="false">История</button>
                    </nav></div>
                </section>
            `);
            const group = qs(shadow(qs(panel, 'platform-segmented-control')), '.root');
            const nav = qs(panel, 'nav');
            const expected = matchMedia('(pointer: coarse), (hover: none)').matches ? 48 : 44;
            expect(getComputedStyle(nav).backgroundColor).to.equal(getComputedStyle(group).backgroundColor);
            const selected = getComputedStyle(qs(group, 'button'));
            for (const row of [group, nav]) {
                expect(row.offsetHeight).to.equal(expected);
                expect(getComputedStyle(row).borderRadius).to.equal('9999px');
                const [first, second] = row.querySelectorAll('button');
                expect(getComputedStyle(first!).borderRadius).to.equal('9999px');
                expect(getComputedStyle(first!).color).to.equal(selected.color);
                expect(getComputedStyle(first!).backgroundColor).to.equal(selected.backgroundColor);
                expect(first!.offsetHeight).to.equal(second!.offsetHeight);
                expect(second!.getBoundingClientRect().left - first!.getBoundingClientRect().right).to.be.closeTo(4, 0.1);
            }
        });

        it(`общие размеры пунктов меню и длинные названия в теме ${theme}`, async () => {
            const panel = await fixture<HTMLElement>(html`
                <section data-theme=${theme} style="padding: 16px; width: 240px; background: var(--bg-primary); font-family: var(--font-sans);">
                    <style>.menu-sample { ${menuList.cssText} } .menu-sample > button { ${menuItem.cssText} }</style>
                    <div class="menu-sample">
                        <button type="button"><platform-icon name="edit" size="16"></platform-icon>Переименовать</button>
                        <platform-button menu-item block variant="ghost"><platform-icon name="share" size="16"></platform-icon>Поделиться</platform-button>
                        <button type="button"><platform-icon name="copy" size="16"></platform-icon>Копировать ссылку</button>
                    </div>
                    <platform-menu style="margin-top: 12px; background: var(--glass-solid-strong); border-radius: var(--radius-lg);" .items=${[
                        { id: 'open', label: 'Открыть', icon: 'folder' },
                        { id: 'move', label: 'Переместить в другое пространство', icon: 'arrow-right' },
                    ]}></platform-menu>
                </section>
            `);
            const commands = qs(panel, '.menu-sample');
            const native = qs(commands, 'button');
            const action = qs(shadow(qs(commands, 'platform-button')), 'button');
            const menu = shadow(qs(panel, 'platform-menu'));
            const regular = qs(menu, '[data-menu-item=open]');
            const long = qs(menu, '[data-menu-item=move]');
            const expected = matchMedia('(pointer: coarse), (hover: none)').matches
                ? 48 : matchMedia('(max-width: 767px)').matches ? 44 : 36;
            for (const row of [native, action, regular]) {
                expect(row.offsetHeight).to.equal(expected);
                expect(getComputedStyle(row).borderRadius).to.equal('8px');
                expect(getComputedStyle(row).columnGap).to.equal('8px');
                expect(getComputedStyle(row).fontSize).to.equal(getComputedStyle(native).fontSize);
                expect(getComputedStyle(row).fontWeight).to.equal(getComputedStyle(native).fontWeight);
            }
            expect(action.getBoundingClientRect().top - native.getBoundingClientRect().bottom).to.equal(4);
            expect(long.offsetHeight).to.be.greaterThan(expected);
            expect(long.scrollWidth).to.equal(long.clientWidth);
        });

        it(`категории меняют форму при переходе из колонки в горизонтальную ленту в теме ${theme}`, async () => {
            const panel = await fixture<HTMLElement>(html`
                <section data-theme=${theme} style="width: 176px;">
                    <style>
                        ${filterGroupStyles.map(style => style.cssText).join('\n')}
                        .strip { ${categoryStrip.cssText} }
                    </style>
                    <nav class="category-list">
                        ${renderFilterTag('Все', true, () => {})}
                        ${renderFilterTag('ДлиннаяКатегория'.repeat(4), false, () => {})}
                    </nav>
                </section>
            `);
            const list = qs(panel, 'nav');
            const first = qs(list, 'button');
            const last = qs(list, 'button:last-child');
            expect(getComputedStyle(first).borderRadius).to.equal('12px');
            expect(list.scrollWidth).to.equal(list.clientWidth);
            expect(last.getBoundingClientRect().top - first.getBoundingClientRect().bottom).to.equal(8);
            list.classList.add('strip');
            expect(getComputedStyle(first).borderRadius).to.equal('9999px');
            expect(last.getBoundingClientRect().height).to.equal(first.getBoundingClientRect().height);
            expect(last.getBoundingClientRect().left - first.getBoundingClientRect().right).to.equal(8);
            expect(list.scrollWidth).to.be.greaterThan(list.clientWidth);
            expect(panel.scrollWidth).to.equal(panel.clientWidth);
        });

        it(`фильтры с иконками и без них сохраняют высоту и отступ при переносе в теме ${theme}`, async () => {
            let selected = '';
            const panel = await fixture<HTMLElement>(html`
                <section data-theme=${theme} style="padding: 12px; width: 280px; background: var(--bg-primary); font-family: var(--font-sans);">
                    <style>${filterGroupStyles.map(style => style.cssText).join('\n')}</style>
                    <div class="filter-group">
                        ${renderFilterTag('Все', false, () => { selected = 'all'; })}
                        ${renderFilterTag(html`<platform-icon name="building" size="14"></platform-icon>Компании`, true, () => {})}
                        ${renderFilterTag('Люди', false, () => {})}
                        ${renderFilterTag('На проверке', false, () => {})}
                        ${renderFilterTag('Обработаны', false, () => {})}
                    </div>
                </section>
            `);
            const filters = qsa(panel, '.filter-tag');
            const height = matchMedia('(pointer: coarse), (hover: none)').matches
                ? 48 : matchMedia('(max-width: 767px)').matches ? 44 : 36;
            for (const tag of filters) {
                expect(tag.getBoundingClientRect().height).to.equal(height);
                expect(getComputedStyle(tag).borderRadius).to.equal('9999px');
            }
            const first = qs(panel, '[aria-pressed=false]');
            const chosen = qs(panel, '[aria-pressed=true]');
            expect(chosen.getBoundingClientRect().left - first.getBoundingClientRect().right).to.equal(8);
            expect(qs(panel, '.filter-tag:last-child').getBoundingClientRect().top - first.getBoundingClientRect().bottom).to.equal(8);
            expect(panel.scrollWidth).to.equal(panel.clientWidth);
            first.click();
            expect(selected).to.equal('all');
        });

        it(`фото и заглушки сохраняют контур и раздельный выбор в теме ${theme}`, async () => {
            const changes: string[] = [];
            const preview = 'data:image/svg+xml,' + encodeURIComponent(
                '<svg xmlns="http://www.w3.org/2000/svg" width="160" height="100"><path fill="#bac9fc" d="M0 0H160V100H0Z"/><circle fill="#fff" cx="110" cy="33" r="13"/><path fill="#6275bc" d="M0 100V75L55 33L160 100Z"/><path fill="#394787" d="M45 100L122 54L160 85V100Z"/></svg>',
            );
            const panel = await fixture<HTMLElement>(html`
                <section data-theme=${theme} style="padding: 12px; width: 264px; background: var(--bg-primary); font-family: var(--font-sans);">
                    <style>
                        ${photoPickerStyles.cssText}
                        .test-photos { display: flex; align-items: center; gap: var(--space-2); }
                        .test-photos > .sample { ${thumbnail(84).cssText} border: 1px solid var(--border-default); }
                    </style>
                    <div class="test-photos">
                        <img class="sample" src=${preview} alt="">
                        ${renderPhotoPicker({ layout: 'compact', id: 'preview', label: 'Фото', busy: false,
                            preview, onChange: () => changes.push('preview') })}
                        ${renderPhotoPicker({ layout: 'compact', id: 'empty', label: 'Загрузить', busy: false,
                            preview: '', onChange: () => changes.push('empty') })}
                        ${renderPhotoPicker({ layout: 'compact', id: 'busy', label: 'Загрузка', busy: true,
                            preview: '', onChange: () => changes.push('busy') })}
                    </div>
                    <div style="margin-top: 12px;">
                        ${renderPhotoPicker({ layout: 'banner', id: 'banner', label: 'Фото баннера', busy: false,
                            preview: '', onChange: () => changes.push('banner') })}
                    </div>
                </section>
            `);
            const photos = qsa(panel, '.test-photos button');
            expect(qsa(panel, '.photo-picker:disabled platform-spinner')).to.have.length(1);
            const side = qs(panel, '.test-photos button').getBoundingClientRect().width;
            for (const photo of photos) {
                expect(photo.getBoundingClientRect().height).to.equal(side);
                expect(getComputedStyle(photo).borderRadius).to.equal('8px');
            }
            expect(qs(panel, '.sample').getBoundingClientRect().width).to.equal(84);
            expect(panel.scrollWidth).to.equal(panel.clientWidth);
            for (const input of qsa(panel, 'input')) {
                input.addEventListener('click', event => {
                    event.preventDefault();
                    input.dispatchEvent(new Event('change'));
                });
            }
            for (const photo of photos) photo.click();
            expect(changes).to.deep.equal(['preview', 'empty']);
        });

        it(`рамки таблиц и карточки строк совпадают в теме ${theme}`, async () => {
            const panel = await fixture<HTMLElement>(html`
                <section data-theme=${theme} style="width: 288px; container-type: inline-size;">
                    <style>${responsiveTableStyles.cssText}</style>
                    <platform-file-table .columns=${[{ label: 'Документ' }]}></platform-file-table>
                    <div class="records-table-scroll">
                        <table class="records-table"><tbody><tr><td data-label="Файл">Отчёт</td></tr></tbody></table>
                    </div>
                </section>
            `);
            const files = shadow(qs(panel, 'platform-file-table'));
            expect(getComputedStyle(qs(files, '.table-wrap')).borderRadius).to.equal('16px');
            expect(getComputedStyle(qs(files, '.table-wrap')).overflow).to.equal('clip');
            expect(getComputedStyle(qs(panel, '.records-table-scroll')).borderRadius).to.equal('16px');
            expect(getComputedStyle(qs(panel, 'tr')).borderRadius).to.equal('16px');
            expect(panel.scrollWidth).to.equal(panel.clientWidth);
        });

        it(`длинная таблица файлов прокручивается до последней строки в теме ${theme}`, async () => {
            const area = await fixture<HTMLElement>(html`
                <div data-theme=${theme} style="height: 120px; width: 288px; display: flex; flex-direction: column; overflow: auto;">
                    <platform-file-table>
                        ${Array.from({ length: 10 }, (_, i) => html`<div style="height: 44px;">${i}</div>`)}
                    </platform-file-table>
                </div>
            `);
            area.scrollTop = area.scrollHeight;
            expect(area.scrollTop).to.be.greaterThan(0);
            const last = qs(area, 'platform-file-table > div:last-child').getBoundingClientRect();
            const bounds = area.getBoundingClientRect();
            expect(last.bottom).to.be.closeTo(bounds.bottom, 2);
            expect(last.top).to.be.greaterThan(bounds.top);
        });

        it(`строки участников и кандидатов не сжимаются при прокрутке в теме ${theme}`, async () => {
            for (const styles of [memberDirectoryStyles, memberPanelStyles]) {
                const panel = await fixture<HTMLElement>(html`
                    <section data-theme=${theme} style="width: 220px;">
                        <style>${styles.cssText}</style>
                        <div class="members-list" style="max-height: 72px; overflow-y: auto;">
                            ${[1, 2, 3].map(id => html`<div class="member-row">Участник ${id}</div>`)}
                        </div>
                        ${styles === memberDirectoryStyles ? html`<button class="candidate-row">Кандидат</button>` : null}
                    </section>
                `);
                const list = qs(panel, '.members-list');
                expect(list.scrollHeight).to.be.greaterThan(list.clientHeight);
                for (const row of qsa(panel, '.member-row, .candidate-row')) {
                    expect(row.offsetHeight).to.equal(44);
                    expect(getComputedStyle(row).borderRadius).to.equal('12px');
                }
                panel.remove();
            }
        });

        it(`строки выбора сохраняют высоту и переносят длинное имя в теме ${theme}`, async () => {
            const panel = await fixture<HTMLElement>(html`
                <section class="choice-test" data-theme=${theme} style="font-family:var(--font-sans); width: 240px; background:var(--bg-primary); padding:12px">
                    <style>.choice-test { ${menuStack.cssText} } .choice-test button { ${choiceRow.cssText} }</style>
                    <button aria-current="true"><platform-icon name="check" size="16"></platform-icon><span>Все документы</span></button>
                    <button><span>Отчёты отдела планирования и развития за декабрь</span><span class="choice-count">247</span></button>
                    <button><span>${'Архив'.repeat(10)}</span></button>
                </section>
            `);
            const buttons = qsa(panel, 'button');
            const size = matchMedia('(pointer: coarse), (hover: none)').matches ? 48 : 44;
            expect(buttons[0]!.offsetHeight).to.equal(size);
            expect(buttons[2]!.offsetHeight).to.be.greaterThan(size);
            const count = qs(panel, '.choice-count');
            expect(getComputedStyle(count).whiteSpace).to.equal('nowrap');
            expect(count.scrollWidth).to.equal(count.clientWidth);
            expect(getComputedStyle(panel).rowGap).to.equal('4px');
            for (const row of buttons) {
                expect(getComputedStyle(row).borderRadius).to.equal('12px');
                expect(row.scrollWidth).to.equal(row.clientWidth);
            }
        });

        it(`пустые списки используют шкалу подложек в теме ${theme}`, async () => {
            const panel = await fixture<HTMLElement>(html`
                <section data-theme=${theme} style="width: 240px;">
                    <platform-empty-state icon="folder" title="Нет файлов"></platform-empty-state>
                    <platform-empty-state compact icon="folder" title="Нет файлов"></platform-empty-state>
                </section>
            `);
            const short = matchMedia('(max-height: 480px)').matches;
            for (const state of qsa(panel, 'platform-empty-state')) {
                const tile = qs(shadow(state), '.icon');
                const size = state.hasAttribute('compact') ? 36 : short ? 44 : 48;
                expect(tile.offsetWidth).to.equal(size);
                expect(tile.offsetHeight).to.equal(size);
                expect(getComputedStyle(tile).borderRadius).to.equal(size <= 44 ? '12px' : '16px');
            }
            expect(panel.scrollWidth).to.equal(panel.clientWidth);
        });

        it(`подложки иконок сохраняют размеры с рамкой в теме ${theme}`, async () => {
            const panel = await fixture<HTMLElement>(html`
                <section data-theme=${theme} style="display: grid; grid-template-columns: repeat(3, 64px);
                    gap: 12px; place-items: center; padding: 16px; width: max-content; background: var(--bg-primary);">
                    <style>
                        .tile-test { color: var(--accent); background: var(--accent-subtle); border: 1px solid var(--border-default); }
                    </style>
                    ${([24, 28, 32, 36, 40, 44, 48, 56, 64] as const).map(size => html`
                        <span class="tile-test" data-size=${size} style=${iconTile(size).cssText}>
                            <platform-icon name="building" size=${Math.round(size / 2)}></platform-icon>
                        </span>
                    `)}
                </section>
            `);
            const tiles = qsa(panel, '.tile-test');
            expect(tiles).to.have.length(9);
            for (const tile of tiles) {
                const size = Number(tile.dataset.size);
                const box = tile.getBoundingClientRect();
                expect(box.width).to.equal(size);
                expect(box.height).to.equal(size);
                expect(getComputedStyle(tile).borderRadius).to.equal(size <= 28 ? '8px' : size <= 44 ? '12px' : '16px');
            }
            expect(panel.scrollWidth).to.equal(panel.clientWidth);
        });

        it(`аватары и номера шагов сохраняют диаметр с рамкой в теме ${theme}`, async () => {
            const sizes = [24, 32, 36, 96] as const;
            const panel = await fixture<HTMLElement>(html`
                <section class="frame-test" data-theme=${theme}>
                    <style>
                        .frame-test { display: flex; align-items: center; flex-wrap: wrap; gap: 8px;
                            padding: 12px; background: var(--bg-primary); color: var(--accent); }
                        .frame-test span { border: 1px solid var(--border-default); }
                        .frame-test .step { ${stepNumberBadge.cssText} }
                        ${sizes.map(size =>
                            `.frame-test .a${size} { ${avatarFrame(size).cssText} }`)}
                    </style>
                    ${sizes.map(size => html`<span class=${`a${size}`} data-size=${size}>А</span>`)}
                    <span class="step">1</span><span class="step">123</span>
                </section>
            `);
            for (const avatar of qsa(panel, '[data-size]')) {
                const size = Number(avatar.dataset.size);
                expect(avatar.offsetWidth).to.equal(size);
                expect(avatar.offsetHeight).to.equal(size);
                expect(getComputedStyle(avatar).borderRadius).to.equal('50%');
            }
            const steps = qsa(panel, '.step');
            expect(steps.map(el => el.offsetHeight)).to.deep.equal([24, 24]);
            expect(steps[0]!.offsetWidth).to.equal(24);
            expect(steps[1]!.offsetWidth).to.be.greaterThan(24);
        });

        it(`единые заглушки списков и чатов в теме ${theme}`, async () => {
            const panel = await fixture<HTMLElement>(html`
                <section data-theme=${theme} style="width: 264px; padding: 12px; background: var(--bg-primary);">
                    <style>${skeletonStyles.cssText}</style>
                    ${renderConversationSkeleton('Загрузка')}
                    <hr style="margin: 16px 0; border: 0; border-top: 1px solid var(--border-default);">
                    ${renderSkeletonRows(2, 'Загрузка диалогов')}
                    <div class="motion-skeleton" data-shape="line" style="width: 55%; margin-top: 12px;"></div>
                </section>
            `);
            const bubbles = qsa(panel, '.skeleton-conversation > div');
            expect(getComputedStyle(qs(panel, '[data-shape="outgoing"]')).borderBottomRightRadius).to.equal('6px');
            expect(getComputedStyle(qs(panel, '[data-shape="incoming"]')).borderBottomLeftRadius).to.equal('6px');
            expect(getComputedStyle(qs(panel, '[data-shape="incoming"]')).borderTopRightRadius).to.equal('24px');
            expect(qs(panel, '.skeleton-rows[role="status"]').getAttribute('aria-label')).to.equal('Загрузка диалогов');
            const rows = qsa(panel, '.skeleton-rows > div');
            expect(rows).to.have.length(2);
            for (const row of rows) {
                expect(getComputedStyle(row).height).to.equal('44px');
                expect(getComputedStyle(row).borderRadius).to.equal('12px');
            }
            expect(getComputedStyle(qs(panel, '[data-shape="line"]')).height).to.equal('12px');
            expect(getComputedStyle(qs(panel, '.skeleton-rows')).rowGap).to.equal('8px');
            const pulse = matchMedia('(prefers-reduced-motion: reduce)').matches ? 'none' : 'platformSkeletonPulse';
            for (const group of qsa(panel, '.motion-skeleton-group')) {
                expect(getComputedStyle(group).animationName).to.equal(pulse);
            }
            for (const child of [...rows, ...bubbles]) expect(getComputedStyle(child).animationName).to.equal('none');
            expect(panel.scrollWidth).to.equal(panel.clientWidth);
        });

        it(`метрики выравнивают числа при переносе подписей в теме ${theme}`, async () => {
            const panel = await fixture<HTMLElement>(html`
                <section data-theme=${theme} style="width: 288px; display: grid; grid-template-columns: repeat(3, minmax(0, 1fr));
                    gap: var(--space-2); padding: 8px; background: var(--bg-primary);">
                    <platform-metric-card grouped density="compact" label="Строк за смену" display-value="128"></platform-metric-card>
                    <platform-metric-card grouped density="compact" label="Единиц" display-value="592"></platform-metric-card>
                    <platform-metric-card grouped density="compact" label="Строк/час" display-value="16"></platform-metric-card>
                </section>
            `);
            const metrics = qsa(panel, 'platform-metric-card');
            expect(metrics).to.have.length(3);
            for (const selector of ['.label', '.value']) {
                const tops = metrics.map(metric => qs(shadow(metric), selector).getBoundingClientRect().top);
                expect(new Set(tops).size).to.equal(1);
            }
            for (const metric of metrics) {
                const card = qs(shadow(metric), '.card');
                expect(getComputedStyle(card).borderRadius).to.equal('12px');
                expect(card.scrollWidth).to.be.at.most(card.clientWidth);
                expect(card.scrollHeight).to.be.at.most(card.clientHeight);
            }
            expect(panel.scrollWidth).to.equal(panel.clientWidth);
        });

        it(`клавиши и точки статуса сохраняют форму в узкой строке в теме ${theme}`, async () => {
            const panel = await fixture<HTMLElement>(html`
                <section data-theme=${theme} class="shortcut-test">
                    <style>
                        ${baseStyles.cssText}
                        .shortcut-test { width: 220px; padding: 12px; font: 14px var(--font-sans);
                            background: var(--bg-primary); color: var(--text-primary); }
                        .shortcut-test div { display: flex; position: relative; align-items: center;
                            gap: 8px; padding-block: 4px; }
                        .shortcut-test kbd { box-sizing: border-box; margin-inline-start: auto; }
                        .shortcut-test i { ${statusDot.cssText} background: var(--success); }
                        .shortcut-test b { ${updateIndicator.cssText} }
                    </style>
                    <div><i></i>Поиск<kbd slot="suffix">Ctrl K</kbd></div>
                    <div><i></i>Переименовать<kbd>F2</kbd></div>
                    <div><i></i>Завершить<kbd>Shift + F5</kbd></div>
                </section>
            `);
            const keys = qsa(panel, 'kbd');
            expect(keys).to.have.length(3);
            for (const key of keys) {
                expect(key.offsetHeight).to.equal(20);
                expect(getComputedStyle(key).borderRadius).to.equal('6px');
            }
            const first = qs(panel, 'div');
            first.style.width = '68px';
            for (const marker of qsa(panel, 'i')) {
                expect(marker.offsetWidth).to.equal(8);
                expect(marker.offsetHeight).to.equal(8);
                expect(getComputedStyle(marker).borderRadius).to.equal('50%');
            }
            first.style.width = '';
            const update = first.appendChild(document.createElement('b'));
            expect(update.offsetHeight).to.equal(8);
            expect(getComputedStyle(update).pointerEvents).to.equal('none');
            const long = keys[2]!;
            long.style.maxInlineSize = '60px';
            long.style.fontSize = '18px';
            expect(long.offsetHeight).to.be.greaterThan(20);
            expect(long.scrollWidth).to.be.at.most(long.clientWidth);
            expect(panel.scrollWidth).to.equal(panel.clientWidth);
        });

        it(`шкалы сохраняют высоту и единицы измерения в теме ${theme}`, async () => {
            const panel = await fixture<HTMLElement>(html`
                <section class="track-test" data-theme=${theme}>
                    <style>
                        ${progressStyles.cssText}
                        .track-test { display: grid; width: 260px; gap: 10px; padding: 16px;
                            background: var(--bg-primary); color: var(--text-primary); font: 14px var(--font-sans); }
                        .track-test > div { display: flex; justify-content: space-between; }
                    </style>
                    <div>Импорт <span>3 / 4</span></div>
                    ${renderProgress('Импорт', { value: 3, max: 4 })}
                    <div>Поиски <span>50 / 200</span></div>
                    ${renderMeter('Поиски', { value: 50, max: 200 })}
                    <div>Записи <span>100 / 100</span></div>
                    ${renderMeter('Записи', { value: 100, max: 100 }, 'error')}
                </section>
            `);
            const tracks = qsa(panel, '.progress-track');
            expect(tracks).to.have.length(3);
            for (const track of tracks) {
                expect(track.offsetHeight).to.equal(6);
                expect(getComputedStyle(track).borderRadius).to.equal('9999px');
                expect(getComputedStyle(qs(track, 'span')).borderRadius).to.equal('9999px');
            }
            expect(qs(panel, '[role=meter]').getAttribute('aria-valuemax')).to.equal('200');
            expect(qs(panel, '[role=meter]').getAttribute('aria-valuenow')).to.equal('50');
            for (const [i, visible] of [195, 65, 260].entries()) {
                const track = tracks[i]!;
                const rect = track.getBoundingClientRect();
                const fill = qs(track, 'span').getBoundingClientRect();
                expect(fill.width).to.equal(rect.width);
                expect(fill.right - rect.left).to.equal(visible);
            }
        });

        it(`сохраняет геометрию зоны загрузки при перетаскивании в теме ${theme}`, async () => {
            const batches: string[][] = [];
            const picker = new FileDropZone({ onFiles: files => batches.push(Array.from(files, file => file.name)) });
            const panel = await fixture<HTMLElement>(html`
                <section data-theme=${theme} style="width: 270px; padding: 12px; background: var(--bg-primary); font-family: var(--font-sans)">
                    <style>${fileDropZoneStyles.map(style => style.cssText).join('\n')}</style>
                    ${picker.renderButton({ label: 'Загрузить файлы', hint: 'Перетащите их сюда', disabled: false })}
                    ${picker.renderInput(false)}
                    ${picker.renderInput(false, { directory: true })}
                </section>
            `);
            const drop = qs(panel, '.drop-zone');
            const target = qs(panel, '.file-drop-target');
            const folder = panel.querySelector<HTMLInputElement>('input[webkitdirectory]')!;
            expect(folder.multiple).to.equal(true);
            const transfer = new DataTransfer();
            transfer.items.add(new File(['a'], 'a.txt'));
            transfer.items.add(new File(['b'], 'b.txt'));
            folder.files = transfer.files;
            folder.dispatchEvent(new Event('change'));
            const initial = drop.getBoundingClientRect();
            for (const type of ['dragover', 'drop']) {
                drop.dispatchEvent(new DragEvent(type, { dataTransfer: transfer, bubbles: true, cancelable: true }));
                expect(target.hasAttribute('data-drag')).to.equal(type === 'dragover');
                expect(getComputedStyle(drop).borderRadius).to.equal('20px');
                expect(drop.getBoundingClientRect().height).to.equal(initial.height);
                expect(panel.scrollWidth).to.equal(panel.clientWidth);
            }
            expect(batches).to.deep.equal([['a.txt', 'b.txt'], ['a.txt', 'b.txt']]);
        });

        it(`выравнивает счётчики и статусы с рамкой и без неё в теме ${theme}`, async () => {
            const panel = await fixture<HTMLElement>(html`
                <section class="badge-test" data-theme=${theme}>
                    <style>
                        .badge-test { display: flex; align-items: center; gap: 8px; flex-wrap: wrap;
                            width: 250px; padding: 12px; background: var(--bg-primary); font-family: var(--font-sans); }
                        .badge-test .count { ${countBadge.cssText} background: var(--accent); color: var(--text-on-accent); }
                        .badge-test .label { ${labelBadge.cssText} color: var(--text-secondary); background: var(--glass-solid-medium); }
                        .badge-test .anchor { position: relative; width: 36px; height: 36px; }
                        .badge-test .overlay { ${overlayCountBadge.cssText} top: 0; right: 0;
                            background: var(--accent); color: var(--text-on-accent); }
                        .badge-test .outlined { ${outlinedBadge.cssText} }
                    </style>
                    <span class="count">3</span>
                    <span class="count">99+</span>
                    <span class="label">Черновик</span>
                    <span class="outlined"><platform-icon name="check" size="12"></platform-icon>Активен</span>
                    <span class="label">Дополнительные параметры автоматизации</span>
                    <span class="outlined">АвтоматизацияБезПробеловДляПроверкиПереноса</span>
                    <div class="anchor"><span class="overlay">1</span></div>
                    <div class="anchor"><span class="overlay">99+</span></div>
                </section>
            `);
            const badges = qsa(panel, ':scope > span');
            for (const badge of badges) {
                expect(getComputedStyle(badge).borderRadius).to.equal('9999px');
                expect(badge.scrollWidth).to.be.at.most(badge.clientWidth);
            }
            expect(badges.slice(0, 4).map(b => b.offsetHeight)).to.deep.equal([20, 20, 20, 20]);
            expect(badges[0]!.offsetWidth).to.equal(20);
            expect(badges[1]!.offsetWidth).to.be.greaterThan(20);
            expect(badges[4]!.offsetHeight).to.be.greaterThan(20);
            expect(badges[5]!.offsetHeight).to.be.greaterThan(20);
            const overlays = qsa(panel, '.overlay');
            expect(overlays.map(b => b.offsetHeight)).to.deep.equal([16, 16]);
            expect(overlays[0]!.offsetWidth).to.equal(16);
            expect(overlays[1]!.offsetWidth).to.be.greaterThan(16);
            for (const badge of overlays) {
                expect(getComputedStyle(badge).pointerEvents).to.equal('none');
                expect(badge.scrollWidth).to.be.at.most(badge.clientWidth);
            }
        });
    }

    it('passes the host control, thumbnail and chip radii to HTML blocks', async () => {
        const host = await fixture<HTMLElement>(html`<div></div>`);
        for (const [name, token] of [
            ['--flow-ui-radius', '--radius-2xl'],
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

    for (const [density, shape] of [['compact', compactControl], ['dense', denseControl]] as const) {
        it(`согласует нативные элементы с кнопкой формы ${density}`, async () => {
            const row = await fixture<HTMLElement>(html`<div class="form-test">
                <style>.form-test > :is(button, input) { ${shape.cssText} }</style>
                <input aria-label="Title">
                <button type="button">Save</button>
                <platform-button density="${density}">Save</platform-button>
            </div>`);
            const reference = qs(shadow(qs(row, 'platform-button')), 'button');
            for (const control of [qs(row, 'button'), qs(row, 'input')]) {
                expect(control.offsetHeight).to.equal(reference.offsetHeight);
                expect(getComputedStyle(control).borderRadius).to.equal(getComputedStyle(reference).borderRadius);
            }
        });
    }

    it('сохраняет геометрию меню и переносит длинные подписи в узкой панели', async () => {
        const panel = await fixture<HTMLElement>(html`<div class="menu-test" dir="rtl">
            <style>
                .menu-test { ${menuSurface.cssText} width: 176px; }
                .menu-test button { ${menuItem.cssText} }
            </style>
            <button type="button">Открыть</button>
            <button type="button"><span>ОченьДлинноеНазваниеБезПробеловДляПроверки</span></button>
        </div>`);
        const short = qs(panel, 'button:first-of-type');
        const long = qs(panel, 'button:last-of-type');
        expect(getComputedStyle(panel).borderRadius).to.equal('16px');
        for (const item of [short, long]) {
            expect(getComputedStyle(item).borderRadius).to.equal('8px');
            expect(item.scrollWidth).to.be.at.most(item.clientWidth);
            expect(item.clientHeight).to.be.at.least(36);
        }
        expect(long.clientHeight).to.be.greaterThan(short.clientHeight);
        expect(panel.scrollWidth).to.equal(panel.clientWidth);
    });

    it('сохраняет одинаковую высоту нативных и платформенных команд панели с рамкой и без неё', async () => {
        const row = await fixture<HTMLElement>(html`<div class="toolbar-test">
            <style>
                .toolbar-test { display: flex; align-items: center; gap: var(--toolbar-action-gap); }
                .toolbar-test > :is(button, a) { ${toolbarIconAction.cssText} }
                .toolbar-test > a { border: 1px solid; }
            </style>
            <button type="button" aria-label="Close">×</button>
            <a href="#help" aria-label="Help">?</a>
            <platform-button toolbar density="compact" icon-only icon="plus" aria-label="Add"></platform-button>
        </div>`);
        const controls = [qs(row, 'button'), qs(row, 'a'), qs(shadow(qs(row, 'platform-button')), 'button')];
        expectToolbarGeometry(controls);
        expectControlSpacing(controls, 4);
        const size = parseFloat(getComputedStyle(row).getPropertyValue('--toolbar-action-height'));
        for (const control of controls) {
            expect(control.offsetHeight).to.equal(size);
            expect(control.offsetWidth).to.equal(size);
        }
    });

    it('полноразмерные команды сохраняют одинаковый диаметр с рамкой и без неё', async () => {
        const row = await fixture<HTMLElement>(html`<div class="regular-test">
            <style>
                .regular-test { display: flex; gap: var(--toolbar-action-gap); }
                .regular-test > button { ${regularIconAction.cssText} }
            </style>
            <button type="button" style="border: 1px solid" aria-label="Attach">+</button>
            <button type="button" disabled style="border: 0" aria-label="Send">→</button>
        </div>`);
        const size = matchMedia('(pointer: coarse), (hover: none)').matches ? 48 : 44;
        const buttons = qsa(row, 'button');
        expectToolbarGeometry(buttons);
        expectControlSpacing(buttons, 4);
        for (const button of buttons) {
            expect(button.offsetWidth).to.equal(size);
            expect(button.offsetHeight).to.equal(size);
            expect(getComputedStyle(button).borderRadius).to.equal(getComputedStyle(row).getPropertyValue('--radius-full').trim());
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

    for (const iconOnly of [false, true]) {
        it(`шапка выравнивает загрузку и цену с соседней кнопкой (iconOnly=${iconOnly})`, async () => {
            let uploads = 0;
            const header = await fixture<HTMLElement>(html`
                <page-header title="Документы" style="width: 1100px">
                    <style>${priceActionStyles.cssText}</style>
                    ${renderIndexingUpload('Загрузить', () => uploads++, { iconOnly })}
                    <platform-button slot="actions" icon-only density="compact" icon="plus" aria-label="Создать"></platform-button>
                </page-header>
            `);
            const upload = qs(shadow(qs(header, '[icon=upload]')), 'button');
            const price = qs(shadow(qs(header, 'platform-price-chip')), 'button');
            const create = qs(shadow(qs(header, '[icon=plus]')), 'button');
            for (const width of [1100, 480, 1100]) {
                header.style.width = width + 'px';
                await new Promise(requestAnimationFrame);
                const size = create.offsetHeight;
                expect(size).to.be.greaterThan(0);
                expect(upload.offsetHeight).to.equal(size);
                expect(price.offsetHeight).to.equal(size);
                expect(price.offsetWidth).to.equal(size);
                if (iconOnly || width === 480) expect(upload.offsetWidth).to.equal(size);
                else expect(upload.offsetWidth).to.be.greaterThan(size);
                expect(upload.getBoundingClientRect().right).to.equal(price.getBoundingClientRect().left);
                expectControlSpacing([price, create], 4);
            }
            upload.click();
            expect(uploads).to.equal(1);
        });
    }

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

    it('встроенная строка сохраняет сенсорную область без внешней рамки', async () => {
        const field = await fixture<TestEl>(html`
            <platform-field type="string" mode="edit" pill-density="dense" pill-embed></platform-field>
        `);
        const input = qs(shadow(qs(shadow(field), 'platform-field-string')), 'input');
        const touch = matchMedia('(pointer: coarse), (hover: none)').matches;
        expect(input.offsetHeight).to.equal(touch ? 48 : 28);
    });

    for (const density of ['default', 'compact', 'dense']) {
        it(`${density} сохраняет радиус формы и общую высоту капсул панели`, async () => {
            const row = await fixture<TestEl>(html`
                <div>
                    <platform-field type="string" mode="edit" pill-density="${density}"></platform-field>
                    <platform-field type="string" mode="edit" input-type="search" pill-density="${density}" toolbar></platform-field>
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
            for (const [index, field] of qsa(row, 'platform-field').entries()) {
                const frame = fields[index]!.getBoundingClientRect();
                const input = qs(shadow(qs(shadow(field), 'platform-field-string')), 'input').getBoundingClientRect();
                expect(input.top + input.height / 2, 'input center').to.be.closeTo(frame.top + frame.height / 2, 0.5);
            }
            expect(fields.map(radius)).to.deep.equal([form, full]);
            expect(buttons.map(radius)).to.deep.equal([form, full, full]);
            const commands = buttons.slice(1).map(el => el.getBoundingClientRect());
            expect(commands[1]?.width).to.equal(commands[1]?.height);
            expect(commands[1]?.height).to.equal(commands[0]?.height);
            expect(fields[1]?.getBoundingClientRect().height).to.equal(commands[0]?.height);
        });
    }
});
