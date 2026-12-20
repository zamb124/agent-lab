/**
 * Диалог подтверждения платформы — дефолтные тексты на языке интерфейса.
 *
 * Глазами обычного пользователя: любое действие с подтверждением — удаление
 * страницы, слияние дублей, очистка формы — спрашивает тебя на языке
 * интерфейса. Раньше дефолтные тексты модали были зашиты по-русски: если
 * экран не передал свою подпись кнопки (так делает, например, удаление
 * wiki-страницы), английский пользователь видел «Нет, отменить».
 * Плюс синглтон наследовал тексты предыдущего диалога. Спека залочила канон:
 * каждый дефолт — из i18n, каждый вызов — с чистого листа.
 */

import { fixtureCleanup, html, fixture, expect, waitUntil } from '../helpers/render.js';
import { resetPlatformState, bootstrapTestBus } from '../helpers/reset.js';
import { CoreEvents, getPlatformBus } from '@platform/lib/events/index.js';
import { executeServerCommand, setViewport } from '@web/test-runner-commands';
import { ensureTokensLoaded, type TestEl } from '../helpers/dom.js';
import platformEn from '../../../../core/i18n/translations/en/platform.json' with { type: 'json' };
import { platformConfirm } from '@platform/lib/components/platform-confirm-modal.js';

const SHOT = '/tmp/confirm-modal-defaults.png';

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

describe('platform-confirm-modal дефолты на языке интерфейса', () => {
    before(async () => {
        await setViewport({ width: 1360, height: 900 });
    });
    beforeEach(() => {
        // resetPlatformState сносит bus — bootstrap строго после него
        resetPlatformState();
        bootstrapTestBus();
        seedPlatformCopy();
    });
    afterEach(() => {
        fixtureCleanup();
    });

    it('пользователь видит подтверждение без кастомных текстов — всё по-английски, ноль наследства', async function () {
        this.timeout(15_000);
        await ensureTokensLoaded();
        const stage = await fixture<TestEl>(html`<div style="padding:24px;"></div>`);
        void stage;

        // Экран просит подтверждение, не передавая никаких своих подписей —
        // ровно так работает большинство простых подтверждений платформы
        void platformConfirm('Delete this entry? This cannot be undone.');

        await waitUntil(() => {
            const modal = document.querySelector('platform-confirm-modal');
            return modal instanceof HTMLElement && modal.shadowRoot !== null
                && (modal as { open?: boolean }).open === true;
        }, 'confirm modal opened', { timeout: 6000 });
        // fade-in анимация — кадр только после завершения
        await new Promise((resolve) => setTimeout(resolve, 400));

        const modal = document.querySelector('platform-confirm-modal');
        if (!(modal instanceof HTMLElement) || !modal.shadowRoot) throw new Error('confirm modal required');
        const text = modal.shadowRoot.textContent ?? '';

        // Дефолты на языке интерфейса — ни одной зашитой кириллической строки
        expect(text).to.include('Confirm action');
        expect(text).to.include('Yes, continue');
        expect(text).to.include('Cancel');
        expect(text).to.include('Delete this entry? This cannot be undone.');
        expect(text).to.not.include('Подтверждение');
        expect(text).to.not.include('Да, продолжить');
        expect(text).to.not.include('Нет, отменить');
        expect(text).to.not.include('Вы уверены');

        await executeServerCommand('review-screenshot', {
            path: SHOT,
            x: 0,
            y: 0,
            width: 1360,
            height: 900,
        });
    });

    it('синглтон не наследует тексты предыдущего диалога — второй вызов с чистого листа', async function () {
        this.timeout(15_000);
        await ensureTokensLoaded();
        const stage = await fixture<TestEl>(html`<div style="padding:24px;"></div>`);
        void stage;

        // Первый диалог — с кастомными текстами опасного действия
        const first = platformConfirm('Merge these duplicates?', {
            title: 'Merge entities?',
            confirmText: 'Merge entities',
            cancelText: 'Keep both',
            confirmVariant: 'danger',
        });
        await waitUntil(() => {
            const modal = document.querySelector('platform-confirm-modal');
            return modal instanceof HTMLElement && (modal as { open?: boolean }).open === true;
        }, 'first dialog opened', { timeout: 6000 });

        // Пользователь отменяет — жмёт Cancel
        const modal = document.querySelector('platform-confirm-modal');
        if (!(modal instanceof HTMLElement) || !modal.shadowRoot) throw new Error('confirm modal required');
        const cancel = [...modal.shadowRoot.querySelectorAll('button.btn-secondary')]
            .find((b): b is HTMLButtonElement => b instanceof HTMLButtonElement);
        if (!(cancel instanceof HTMLButtonElement)) throw new Error('cancel button required');
        cancel.click();
        await first;
        await waitUntil(() => {
            const m = document.querySelector('platform-confirm-modal');
            return m !== null && (m as { open?: boolean }).open === false;
        }, 'first dialog closed', { timeout: 6000 });

        // Второй диалог — уже без кастомных текстов: ничего от слияния не наследуется
        void platformConfirm('Simple question?');
        await waitUntil(() => {
            const m = document.querySelector('platform-confirm-modal');
            return m instanceof HTMLElement && (m as { open?: boolean }).open === true;
        }, 'second dialog opened', { timeout: 6000 });

        const text = modal.shadowRoot.textContent ?? '';
        expect(text).to.include('Confirm action');
        expect(text).to.include('Yes, continue');
        expect(text).to.not.include('Merge entities');
        expect(text).to.not.include('Keep both');
        // и кнопка не остаётся опасной от предыдущего диалога
        const confirmButton = [...modal.shadowRoot.querySelectorAll('button.btn')]
            .filter((b): b is HTMLButtonElement => b instanceof HTMLButtonElement)
            .find((b) => !b.classList.contains('btn-secondary'));
        if (!(confirmButton instanceof HTMLButtonElement)) throw new Error('confirm button required');
        expect(confirmButton.classList.contains('btn-danger')).to.equal(false);
    });
    it('keeps long IDs and all three actions visible on a 320px phone', async () => {
        await ensureTokensLoaded();
        await setViewport({ width: 320, height: 640 });
        try {
            const result = platformConfirm('project_' + 'a'.repeat(96), {
                title: 'Save changes?',
                extraText: 'Discard changes',
                confirmText: 'Save and continue',
                cancelText: 'Cancel',
            });
            const modal = document.querySelector('platform-confirm-modal') as TestEl;
            await modal.updateComplete;
            const root = modal.shadowRoot!;
            const panel = root.querySelector<HTMLElement>('.platform-confirm-panel')!;
            expect(panel.offsetWidth).to.equal(document.documentElement.clientWidth);
            for (const selector of ['.modal-message', '.modal-actions', '.confirm-actions']) {
                const row = root.querySelector<HTMLElement>(selector)!;
                expect(row.scrollWidth, selector).to.equal(row.clientWidth);
            }
            const buttons = root.querySelectorAll<HTMLButtonElement>('.confirm-actions button');
            expect(buttons.length).to.equal(3);
            for (const button of buttons) {
                button.focus();
                expect(root.activeElement).to.equal(button);
                expect(button.offsetHeight).to.be.at.least(36);
            }
            buttons[1]!.click();
            expect(await result).to.equal('cancel');
        } finally {
            await setViewport({ width: 1360, height: 900 });
        }
    });

});
