import { mockApiFetch } from '../helpers/fake-fetch.js';
/**
 * Вход: скелет и выключенные кнопки на общей непрозрачности,
 * демо без пароля, отказ провайдера и пустое имя провайдера.
 */

import { fixture, fixtureCleanup, html, expect, elementUpdated, waitUntil } from '../helpers/render.js';
import { resetPlatformState, bootstrapTestBus } from '../helpers/reset.js';
import { CoreEvents, getPlatformBus } from '@platform/lib/events/index.js';
import { CoreAuthEvents } from '@platform/lib/events/effects/auth.effect.js';
import { setDefaultI18nNamespace } from '@platform/lib/utils/i18n-namespace.js';
import { executeServerCommand, setViewport } from '@web/test-runner-commands';
import { ensureTokensLoaded, shadow, type TestEl } from '../helpers/dom.js';
import authRu from '../../../../core/i18n/translations/ru/auth.json' with { type: 'json' };
import platformRu from '../../../../core/i18n/translations/ru/platform.json' with { type: 'json' };
import '@platform/lib/components/platform-modal-stack.js';
import '@platform/lib/components/auth-modal.js';

const READY_SHOT = '/tmp/auth-modal-ready.png';
const DISABLED_SHOT = '/tmp/auth-modal-disabled.png';
const ERROR_SHOT = '/tmp/auth-modal-error.png';
const SKELETON_SHOT = '/tmp/auth-modal-skeleton.png';

function seedAuthCopy(): void {
    const bus = getPlatformBus();
    const previous = bus.getState().i18n.translations.ru;
    bus.dispatch(
        CoreEvents.I18N_LOCALE_LOADED,
        { locale: 'ru', bundle: { ...previous, auth: authRu, platform: platformRu } },
        { source: 'system' },
    );
    bus.dispatch(
        CoreEvents.I18N_LOCALE_CHANGED,
        { locale: 'ru', default_namespace: 'auth' },
        { source: 'system' },
    );
}

function seedSession(): void {
    const bus = getPlatformBus();
    bus.dispatch(CoreAuthEvents.PROVIDERS_LOADED, {
        items: [
            { name: 'yandex' },
            { name: 'google' },
            { name: 'github' },
            { name: 'apple' },
        ],
    });
    bus.dispatch(CoreAuthEvents.DEMO_STATUS_LOADED, {
        enabled: true,
        email: 'demo@example.com',
    });
}

function modal(): HTMLElement {
    const el = document.querySelector('auth-modal');
    if (!(el instanceof HTMLElement) || el.shadowRoot === null) throw new Error('auth modal required');
    return el;
}

function panel(root: HTMLElement): HTMLElement {
    const node = shadow(root).querySelector('.modal');
    if (!(node instanceof HTMLElement)) throw new Error('auth panel required');
    return node;
}

function titleOf(root: HTMLElement): HTMLElement {
    const node = shadow(root).querySelector('.modal-title');
    if (!(node instanceof HTMLElement) || node.textContent === null) throw new Error('auth title required');
    return node;
}

function providerButtons(root: HTMLElement): HTMLButtonElement[] {
    const list = shadow(root).querySelector('.providers');
    if (!(list instanceof HTMLElement)) throw new Error('auth providers required');
    return [...list.querySelectorAll('button.provider-button')].filter(
        (node): node is HTMLButtonElement => node instanceof HTMLButtonElement,
    );
}

function buttonByText(root: HTMLElement, text: string): HTMLButtonElement {
    const found = [...shadow(root).querySelectorAll('button')].find((node) => {
        return node instanceof HTMLButtonElement && node.textContent?.trim() === text;
    });
    if (!(found instanceof HTMLButtonElement)) throw new Error(`auth button ${text} required`);
    return found;
}

function errorText(root: HTMLElement): string {
    const node = shadow(root).querySelector('.error');
    if (!(node instanceof HTMLElement) || node.textContent === null) throw new Error('auth error required');
    return node.textContent.trim();
}

async function shoot(root: HTMLElement, path: string): Promise<void> {
    expect(shadow(root).querySelector('a[href="/terms"]')?.textContent?.trim()).to.equal(platformRu.agreement.show);
    expect(shadow(root).querySelector('a[href="/policy"]')?.textContent?.trim()).to.equal(platformRu.agreement.privacy);
    const box = panel(root).getBoundingClientRect();
    if (box.width < 280 || box.height < 200 || box.top < 0 || box.bottom > window.innerHeight) {
        throw new Error(`auth clip ${path} ${box.x},${box.y} ${box.width}x${box.height}`);
    }
    await executeServerCommand('review-screenshot', {
        path,
        x: box.x,
        y: box.y,
        width: box.width,
        height: box.height,
    });
}

function readStart(payload: unknown): { provider: string; return_path: string } {
    if (typeof payload !== 'object' || payload === null) throw new Error('oauth payload required');
    if (!('provider' in payload) || typeof payload.provider !== 'string' || payload.provider.length === 0) {
        throw new Error('oauth provider required');
    }
    if (!('return_path' in payload) || typeof payload.return_path !== 'string' || payload.return_path.length === 0) {
        throw new Error('oauth return path required');
    }
    return { provider: payload.provider, return_path: payload.return_path };
}

describe('auth modal disabled opacity', function () {
    this.timeout(30_000);
    let restoreFetch = (): void => {};

    beforeEach(async () => {
        resetPlatformState();
        setDefaultI18nNamespace('auth');
        bootstrapTestBus();
        seedAuthCopy();
        restoreFetch = mockApiFetch(() => new Promise(() => {}));
        await ensureTokensLoaded();
        await setViewport({ width: 1100, height: 1200 });
        document.body.style.margin = '0';
        document.body.style.background = 'var(--bg-primary)';
    });

    afterEach(() => {
        restoreFetch();
        document.querySelectorAll('auth-modal, platform-modal-stack').forEach((node) => node.remove());
        fixtureCleanup();
    });

    for (const [provider, label] of [['vk', 'Продолжить с VK ID'], ['sber', 'Войти по Сбер ID']] as const) {
        it(`обновляет российский список и запускает ${provider} с обратным путём`, async () => {
            const bus = getPlatformBus();
            bus.dispatch(CoreAuthEvents.PROVIDERS_LOADED, { items: [{ name: 'google' }] });
            bus.dispatch(CoreAuthEvents.DEMO_STATUS_LOADED, { enabled: false });
            const starts: Array<{ provider: string; return_path: string }> = [];
            bus.subscribeType(CoreAuthEvents.OAUTH_START_REQUESTED, (event) => starts.push(readStart(event.payload)));
            const stack = await fixture<TestEl>(html`<platform-modal-stack></platform-modal-stack>`);
            bus.dispatch(CoreEvents.UI_MODAL_OPEN, {
                kind: 'auth.login',
                props: { skipEnterMotion: true, returnPath: '/dashboard' },
            });
            await elementUpdated(stack);
            seedAuthCopy();
            const root = modal();
            expect(bus.getState().auth.providers.loading).to.equal(true);
            expect(providerButtons(root)).to.have.length(0);
            bus.dispatch(CoreAuthEvents.PROVIDERS_LOADED, { items: [{ name: 'yandex' }, { name: 'vk' }, { name: 'sber' }] });
            await waitUntil(() => providerButtons(root).length === 3);
            await elementUpdated(root);
            expect(providerButtons(root).map((button) => button.textContent?.trim()))
                .to.deep.equal(['Продолжить с Яндексом', 'Продолжить с VK ID', 'Войти по Сбер ID']);
            const sber = buttonByText(root, 'Войти по Сбер ID');
            expect(getComputedStyle(sber).backgroundColor).to.equal('rgb(33, 160, 56)');
            expect(getComputedStyle(sber).color).to.equal('rgb(255, 255, 255)');
            if (provider === 'sber') await shoot(root, '/tmp/auth-modal-ru-providers.png');
            buttonByText(root, label).click();
            expect(starts).to.deep.equal([{ provider, return_path: '/dashboard' }]);
        });
    }

    it('кнопки входа в процессе берут общую непрозрачность', async () => {
        const starts: Array<{ provider: string; return_path: string }> = [];
        getPlatformBus().subscribeType(CoreAuthEvents.OAUTH_START_REQUESTED, (event) => {
            starts.push(readStart(event.payload));
        });
        const stack = await fixture<TestEl>(html`<platform-modal-stack></platform-modal-stack>`);
        getPlatformBus().dispatch(CoreEvents.UI_MODAL_OPEN, {
            kind: 'auth.login',
            props: { skipEnterMotion: true, returnPath: '/networkle' },
        });
        await elementUpdated(stack);
        const root = modal();
        seedSession();
        await waitUntil(
            () => {
                const title = titleOf(root).textContent.trim();
                return title === 'Войти или создать аккаунт' || title === 'Sign in or create an account' || title === 'auth.title';
            },
            'auth copy',
            { timeout: 5000 },
        );
        seedAuthCopy();
        await waitUntil(() => titleOf(root).textContent.trim() === 'Войти или создать аккаунт', 'auth ru', { timeout: 3000 });
        await waitUntil(() => buttonByText(root, 'Продолжить с Яндексом').textContent !== null, 'yandex button', { timeout: 3000 });

        const muted = document.createElement('span');
        muted.id = 'muted';
        muted.style.display = 'none';
        muted.style.opacity = 'var(--opacity-disabled)';
        document.body.appendChild(muted);
        const mutedOpacity = getComputedStyle(muted).opacity;

        const content = shadow(root).querySelector('.modal-content');
        if (!(content instanceof HTMLElement)) throw new Error('auth content required');
        expect(getComputedStyle(content).paddingTop).to.equal('16px');
        expect(getComputedStyle(content).paddingLeft).to.equal('16px');
        const heading = titleOf(root);
        expect(heading.textContent.trim()).to.equal('Войти или создать аккаунт');
        expect(heading.scrollWidth).to.be.at.most(heading.clientWidth + 1);
        expect(heading.scrollHeight).to.be.at.most(heading.clientHeight + 1);
        expect(shadow(root).querySelector('.modal-subtitle')?.textContent?.trim()).to.equal('Вход и создание аккаунта бесплатны');
        expect(providerButtons(root).map((button) => button.textContent?.trim())).to.deep.equal([
            'Продолжить с Яндексом',
            'Продолжить с Google',
            'Продолжить с GitHub',
            'Продолжить с Apple',
        ]);
        const yandex = buttonByText(root, 'Продолжить с Яндексом');
        const yandexIcon = yandex.querySelector('platform-icon');
        if (!(yandexIcon instanceof HTMLElement)) throw new Error('yandex icon required');
        expect(yandexIcon.hasAttribute('colored')).to.equal(true);
        const githubIcon = buttonByText(root, 'Продолжить с GitHub').querySelector('platform-icon');
        if (!(githubIcon instanceof HTMLElement)) throw new Error('github icon required');
        expect(githubIcon.hasAttribute('colored')).to.equal(false);
        for (const button of providerButtons(root)) {
            expect(button.disabled).to.equal(false);
            expect(getComputedStyle(button).opacity).to.equal('1');
        }
        const email = shadow(root).querySelector('#demo-email');
        const password = shadow(root).querySelector('#demo-password');
        if (!(email instanceof HTMLInputElement) || !(password instanceof HTMLInputElement)) {
            throw new Error('demo fields required');
        }
        expect(email.disabled).to.equal(true);
        expect(email.value).to.equal('demo@example.com');
        expect(password.disabled).to.equal(false);
        expect(password.value).to.equal('');
        expect(shadow(root).querySelector('.provider-button--skeleton')).to.equal(null);
        const help = shadow(root).querySelector('a.header-btn');
        if (!(help instanceof HTMLAnchorElement)) throw new Error('support link required');
        expect(help.pathname).to.equal('/support');
        expect(help.target).to.equal('_blank');
        expect(help.rel).to.equal('noopener noreferrer');
        expect(help.getAttribute('aria-label')).to.equal('Страница поддержки');

        await shoot(root, READY_SHOT);

        const form = shadow(root).querySelector('form.demo-form');
        if (!(form instanceof HTMLFormElement)) throw new Error('demo form required');
        form.requestSubmit();
        await elementUpdated(root);
        expect(errorText(root)).to.equal('Не удалось войти. Проверьте email и пароль.');
        expect(yandex.disabled).to.equal(false);

        password.value = 'secret';
        password.dispatchEvent(new InputEvent('input', { bubbles: true }));
        await elementUpdated(root);
        expect(password.value).to.equal('secret');

        yandex.click();
        await elementUpdated(root);
        expect(starts).to.deep.equal([{ provider: 'yandex', return_path: '/networkle' }]);
        expect(shadow(root).querySelector('.error')).to.equal(null);
        const submit = buttonByText(root, 'Войти в демо');
        await waitUntil(
            () => getComputedStyle(submit).opacity === mutedOpacity,
            'auth buttons faded',
            { timeout: 1000 },
        );
        for (const button of [...providerButtons(root), submit]) {
            expect(button.disabled).to.equal(true);
            expect(getComputedStyle(button).opacity).to.equal(mutedOpacity);
            expect(getComputedStyle(button).cursor).to.equal('not-allowed');
        }
        yandex.click();
        expect(starts).to.have.length(1);

        await shoot(root, DISABLED_SHOT);

        getPlatformBus().dispatch(CoreAuthEvents.OAUTH_FAILED, { message: 'Сервис входа недоступен' });
        await elementUpdated(root);
        await waitUntil(
            () => getComputedStyle(buttonByText(root, 'Продолжить с Яндексом')).opacity === '1',
            'auth buttons restored',
            { timeout: 1000 },
        );
        expect(errorText(root)).to.equal('Сервис входа недоступен');
        for (const button of providerButtons(root)) {
            expect(button.disabled).to.equal(false);
            expect(getComputedStyle(button).opacity).to.equal('1');
        }
        await shoot(root, ERROR_SHOT);

        getPlatformBus().dispatch(CoreAuthEvents.PROVIDERS_LOADED, {
            items: [{ name: 'okta' }],
        });
        await elementUpdated(root);
        expect(providerButtons(root).map((button) => button.textContent?.trim())).to.deep.equal(['okta']);
    });

    it('сбой демо не блокирует провайдеров, повторный запрос возвращает форму', async () => {
        const bus = getPlatformBus();
        bus.dispatch(CoreAuthEvents.DEMO_STATUS_REQUESTED, null);
        const stack = await fixture<TestEl>(html`<platform-modal-stack></platform-modal-stack>`);
        bus.dispatch(CoreEvents.UI_MODAL_OPEN, { kind: 'auth.login', props: { skipEnterMotion: true } });
        await elementUpdated(stack);
        const root = modal();
        seedAuthCopy();
        bus.dispatch(CoreAuthEvents.PROVIDERS_LOADED, { items: [{ name: 'google' }] });
        bus.dispatch(CoreAuthEvents.DEMO_STATUS_FAILED, { message: '503' });
        await elementUpdated(root);
        const retry = shadow(root).querySelector('button:not(.providers button).provider-button');
        if (!(retry instanceof HTMLButtonElement)) throw new Error('demo retry required');
        expect(retry.textContent?.trim()).to.equal('Не удалось загрузить демо. Повторить');
        expect(providerButtons(root).length).to.equal(1);
        expect(shadow(root).querySelector('.provider-button--skeleton')).to.equal(null);
        await shoot(root, '/tmp/auth-modal-retry.png');
        retry.click();
        await elementUpdated(root);
        expect(bus.getState().auth.demo.status).to.equal('loading');
        expect(shadow(root).querySelector('.demo-slot .provider-button--skeleton')).not.to.equal(null);
        bus.dispatch(CoreAuthEvents.DEMO_STATUS_LOADED, { enabled: true, email: 'demo@example.com' });
        await elementUpdated(root);
        expect(shadow(root).querySelectorAll('platform-field-shell').length).to.equal(2);
        const password = shadow(root).querySelector('#demo-password');
        if (!(password instanceof HTMLInputElement)) throw new Error('demo password required');
        expect(password.autocomplete).to.equal('current-password');
        expect(password.disabled).to.equal(false);
        expect(password.form).to.equal(shadow(root).querySelector('form.demo-form'));
    });

    it('скелет провайдеров берёт ту же непрозрачность, пустое имя падает', async () => {
        const stack = await fixture<TestEl>(html`<platform-modal-stack></platform-modal-stack>`);
        getPlatformBus().dispatch(CoreEvents.UI_MODAL_OPEN, {
            kind: 'auth.login',
            props: { skipEnterMotion: true },
        });
        await elementUpdated(stack);
        const root = modal();
        await waitUntil(
            () => shadow(root).querySelectorAll('.providers .provider-button--skeleton').length === 4,
            'auth skeleton',
            { timeout: 3000 },
        );
        seedAuthCopy();
        await elementUpdated(root);
        const muted = document.createElement('span');
        muted.style.display = 'none';
        muted.style.opacity = 'var(--opacity-disabled)';
        document.body.appendChild(muted);
        const bars = [...shadow(root).querySelectorAll('.providers .provider-button--skeleton')];
        expect(bars.length).to.equal(4);
        for (const bar of bars) {
            if (!(bar instanceof HTMLElement)) throw new Error('skeleton row required');
            expect(getComputedStyle(bar).opacity).to.equal(getComputedStyle(muted).opacity);
            expect(getComputedStyle(bar).cursor).to.equal('default');
            expect(bar.getAttribute('aria-hidden')).to.equal('true');
            expect(bar.querySelector('.provider-skeleton-bar')).to.not.equal(null);
        }
        expect(providerButtons(root).length).to.equal(0);
        const demoSkeleton = shadow(root).querySelector('.demo-slot .provider-button--skeleton');
        if (!(demoSkeleton instanceof HTMLElement)) throw new Error('demo skeleton required');
        expect(getComputedStyle(demoSkeleton).opacity).to.equal(getComputedStyle(muted).opacity);
        await shoot(root, SKELETON_SHOT);

        getPlatformBus().dispatch(CoreAuthEvents.PROVIDERS_LOADED, { items: [{ name: '' }] });
        let thrown: unknown = null;
        if (!('updateComplete' in root) || !(root.updateComplete instanceof Promise)) {
            throw new Error('auth update required');
        }
        try {
            await root.updateComplete;
        } catch (error) {
            thrown = error;
        }
        if (!(thrown instanceof Error) || !thrown.message.includes('provider item.name')) {
            throw new Error('empty provider name must throw');
        }
    });
});
