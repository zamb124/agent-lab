/**
 * Диалог выбора даты — платформенный пикер на человеческом языке.
 *
 * Глазами обычного пользователя: в любой форме платформы — фильтры сущностей,
 * дата заметки, период отчёта — кликаешь в поле даты, и раскрывается календарь.
 * Всё в нём обязано говорить на языке интерфейса: кнопки «Today»/«Clear»,
 * подсказка «Select start date first», месяц и дни недели, лейблы времени.
 * Раньше здесь были зашитые русские строки: в английском интерфейсе пикер
 * отвечал по-русски. Спека залочила канон: каждая строка — из i18n-бандла.
 */

import { fixture, fixtureCleanup, html, expect, waitUntil } from '../helpers/render.js';
import { resetPlatformState, bootstrapTestBus } from '../helpers/reset.js';
import { CoreEvents, getPlatformBus } from '@platform/lib/events/index.js';
import { isI18nBundleReady } from '@platform/lib/events/effects/i18n.effect.js';
import { executeServerCommand, setViewport } from '@web/test-runner-commands';
import { ensureTokensLoaded, shadow, qs, type TestEl } from '../helpers/dom.js';
import platformEn from '../../../../core/i18n/translations/en/platform.json' with { type: 'json' };
import '@platform/lib/components/platform-date-picker.js';

const RANGE_SHOT = '/tmp/date-picker-range-dialog.png';
const TIME_SHOT = '/tmp/date-picker-time-dialog.png';

function seedPlatformCopy(): void {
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

function picker(): HTMLElement {
    const el = document.querySelector('platform-date-picker');
    if (!(el instanceof HTMLElement) || el.shadowRoot === null) throw new Error('date picker required');
    return el;
}

function popupText(): string {
    const popup = shadow(picker()).querySelector('.dp-portal-popup');
    if (!(popup instanceof HTMLElement)) throw new Error('picker popup required');
    return popup.textContent ?? '';
}

describe('platform-date-picker диалог на языке интерфейса', function () {
    this.timeout(15_000);
    before(async () => {
        await setViewport({ width: 1360, height: 900 });
    });
    beforeEach(async () => {
        // resetPlatformState сносит bus — bootstrap строго после него
        resetPlatformState();
        const bus = bootstrapTestBus();
        await waitUntil(() => isI18nBundleReady(bus.getState().i18n), 'initial locale loaded', { timeout: 10_000 });
        seedPlatformCopy();
    });
    afterEach(() => {
        fixtureCleanup();
    });

    it('keeps the range footer in view below a compact field on a short phone', async () => {
        await ensureTokensLoaded();
        await setViewport({ width: 320, height: 640 });
        try {
            const field = await fixture<TestEl>(html`
                <platform-date-picker compact selection="range"
                    style="position:fixed;left:8px;top:239px;width:304px"></platform-date-picker>
            `);
            const root = shadow(field);
            const shell = qs(root, 'platform-field-shell');
            const touch = matchMedia('(pointer: coarse), (hover: none)').matches;
            expect(qs(shadow(shell), 'fieldset').offsetHeight).to.equal(touch ? 48 : 36);
            qs(root, '.trigger').click();
            const surface = qs(shadow(qs(root, 'platform-popover')), '.surface');
            await waitUntil(() => surface.clientHeight > 100, 'calendar visible', { timeout: 4000 });
            await document.fonts.ready;
            expect(surface.scrollHeight).to.equal(surface.clientHeight);
            expect(surface.scrollWidth).to.equal(surface.clientWidth);
            expect(qs(root, '.footer-actions').getBoundingClientRect().bottom).to.be.at.most(640);
        } finally {
            await setViewport({ width: 1360, height: 900 });
        }
    });

    it('пользователь выбирает период: календарь, подсказки и кнопки говорят по-английски', async () => {
        await ensureTokensLoaded();
        const stage = await fixture<TestEl>(html`
            <div style="padding:24px;width:520px;">
                <platform-date-picker selection="range" style="display:block;"></platform-date-picker>
            </div>
        `);
        void stage;

        // Пользователь кликает в поле даты — календарь раскрывается
        const trigger = shadow(picker()).querySelector('.trigger');
        if (!(trigger instanceof HTMLElement)) throw new Error('picker trigger required');
        trigger.click();
        await waitUntil(() => {
            const popup = shadow(picker()).querySelector('.dp-portal-popup');
            return popup instanceof HTMLElement && popup.getBoundingClientRect().height > 100;
        }, 'picker popup opened', { timeout: 4000 });

        // Футер и подсказка — словами интерфейса, а не зашитой кириллицей
        const text = popupText();
        expect(text).to.include('Today');
        expect(text).to.include('Clear');
        expect(text).to.include('Select start date first');
        expect(text).to.not.include('Сегодня');
        expect(text).to.not.include('Выберите');
        // Навигация месяцев озвучена для скринридера на языке интерфейса
        const navButtons = [...shadow(picker()).querySelectorAll('.nav-buttons button')];
        const ariaLabels = navButtons.map((b) => b.getAttribute('aria-label') ?? '');
        expect(ariaLabels).to.include('Previous month');
        expect(ariaLabels).to.include('Next month');

        // Пользователь кликает первый день периода — подсказка ведёт дальше
        const dayButtons = [...shadow(picker()).querySelectorAll('button.day-btn')]
            .filter((b): b is HTMLButtonElement => b instanceof HTMLButtonElement
                && !b.classList.contains('muted'));
        const target = dayButtons[10];
        if (!(target instanceof HTMLButtonElement)) throw new Error('day cell required');
        target.click();
        await waitUntil(() => popupText().includes('Select end date'), 'range start accepted', { timeout: 4000 });
        expect(popupText()).to.not.include('конечную');

        // Месяц и будни — английские через locale компонента
        const monthLabel = shadow(picker()).querySelector('.month-label');
        expect(monthLabel?.textContent ?? '').to.match(/[A-Z][a-z]+ \d{4}/);
        const weekdays = [...shadow(picker()).querySelectorAll('.weekday')].map((w) => (w.textContent ?? '').trim());
        expect(weekdays.some((w) => /^Mon|^Tue|^Wed/.test(w))).to.equal(true);

        const box = picker().getBoundingClientRect();
        const popup = shadow(picker()).querySelector('.dp-portal-popup');
        const popupBox = popup instanceof HTMLElement ? popup.getBoundingClientRect() : box;
        await executeServerCommand('review-screenshot', {
            path: RANGE_SHOT,
            x: Math.max(0, Math.min(box.x, popupBox.x)),
            y: Math.max(0, box.y),
            width: Math.min(Math.max(box.width, popupBox.width) + 40, 900),
            height: Math.min(popupBox.bottom - box.y + 16, 720),
        });
    });

    it('пользователь задаёт время: лейблы полей и суффиксы часов на языке интерфейса', async () => {
        await ensureTokensLoaded();
        const stage = await fixture<TestEl>(html`
            <div style="padding:24px;width:520px;">
                <platform-date-picker mode="datetime" style="display:block;"></platform-date-picker>
            </div>
        `);
        void stage;

        const trigger = shadow(picker()).querySelector('.trigger');
        if (!(trigger instanceof HTMLElement)) throw new Error('picker trigger required');
        trigger.click();
        await waitUntil(() => {
            const popup = shadow(picker()).querySelector('.dp-portal-popup');
            return popup instanceof HTMLElement && popup.getBoundingClientRect().height > 100;
        }, 'picker popup opened', { timeout: 4000 });

        // Секция времени: лейбл поля, суффиксы единиц и кнопка Apply — английские
        const timeLabel = [...shadow(picker()).querySelectorAll('.time-label')]
            .map((n) => (n.textContent ?? '').trim());
        expect(timeLabel).to.include('Time');
        const dividers = [...shadow(picker()).querySelectorAll('.time-field .divider')]
            .map((n) => (n.textContent ?? '').trim());
        expect(dividers).to.include('h');
        expect(dividers).to.include('m');
        expect(dividers).to.not.include('ч');
        const text = popupText();
        expect(text).to.include('Apply');
        expect(text).to.not.include('Применить');

        const box = picker().getBoundingClientRect();
        const popup = shadow(picker()).querySelector('.dp-portal-popup');
        const popupBox = popup instanceof HTMLElement ? popup.getBoundingClientRect() : box;
        await executeServerCommand('review-screenshot', {
            path: TIME_SHOT,
            x: Math.max(0, Math.min(box.x, popupBox.x)),
            y: Math.max(0, box.y),
            width: Math.min(Math.max(box.width, popupBox.width) + 40, 900),
            height: Math.min(popupBox.bottom - box.y + 16, 760),
        });
    });
});
