import { css, html, nothing } from 'lit';
import type { TemplateResult } from 'lit';
import type { AuthProvidersState } from '../events/reducers/auth.js';
import type { PlatformElement } from '../platform-element/index.js';

export const loginProviderStyles = css`
    .provider-button[data-provider="sber"] {
        color: var(--auth-sber-text);
        background: var(--auth-sber-bg);
        border-color: var(--auth-sber-bg);
    }
    .provider-button[data-provider="sber"]:hover:not(:disabled) {
        background: var(--auth-sber-hover);
        border-color: var(--auth-sber-hover);
    }
`;

const labels = new Map([
    ['yandex', 'auth.yandex'],
    ['vk', 'auth.vk'],
    ['sber', 'auth.sber'],
    ['google', 'auth.google'],
    ['github', 'auth.github'],
    ['apple', 'auth.apple'],
]);

/** Порядок и доступность определяет сервер, включая вход по приглашению. */
export function loginProviderButtons(
    host: PlatformElement,
    providers: AuthProvidersState,
    busy: boolean,
    start: (name: string) => void,
    embedded = false,
): TemplateResult[] {
    return providers.list.map(({ name }) => {
        if (typeof name !== 'string' || name === '') throw new Error('Login provider item.name required');
        const key = labels.get(name);
        const colored = name !== 'github' && name !== 'apple' && name !== 'sber';
        return html`
            <button type="button" class="provider-button" data-provider=${name} ?disabled=${busy} @click=${() => start(name)}>
                <platform-icon name=${name} size="24" ?colored=${colored}></platform-icon>
                <span>${key === undefined ? name : host.t(key)}</span>
                ${embedded && name !== 'yandex'
                    ? html`<platform-icon name="external-link" size="16" aria-label=${host.t('auth.in_browser')}></platform-icon>`
                    : nothing}
            </button>
        `;
    });
}
