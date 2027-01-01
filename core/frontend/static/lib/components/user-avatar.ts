/** Одна цепочка загрузки для меню, чипа и профиля. Имя доступно на родительском элементе. */
import { roundTile } from '../styles/shared/icon-tile.styles.js';
import { css, html, type ReactiveControllerHost, type TemplateResult } from 'lit';
import { keyed } from 'lit/directives/keyed.js';
import { DEFAULT_PLACEHOLDER_AVATAR_COLLECTION, PLACEHOLDER_FLOW_COLLECTION, resolveAvatarImageSrc } from '../utils/placeholder-avatar.js';

interface AvatarUser {
    user_id: string;
    name: string;
    avatar_url?: string | null | undefined;
    is_flow_employee?: boolean | undefined;
}

export function avatarFrame(size: 24 | 32 | 36 | 96) {
    return css`
        ${roundTile(size)}
        overflow: hidden;
        & > img {
            width: 100%;
            height: 100%;
            object-fit: cover;
            display: block;
        }
    `;
}

export const accountAvatarStyles = css`
    .user-avatar {
        ${avatarFrame(36)}
        background: var(--accent-gradient);
        color: white;
        font-weight: var(--font-bold);
        font-size: var(--text-base);
    }
    .user-avatar:has(img) { background: var(--glass-solid-subtle); }
`;

export class UserAvatar {
    private seed = '';
    private collection = '';
    private url = '';
    private failed = false;
    private source: ReturnType<typeof resolveAvatarImageSrc> | undefined;

    constructor(private readonly host: ReactiveControllerHost) {}

    renderAccount(user: AvatarUser): TemplateResult {
        return html`<span class="user-avatar" aria-hidden="true">${this.render(user)}</span>`;
    }

    render(user: AvatarUser): TemplateResult {
        return this.renderImage(user.user_id, user.name, user.avatar_url,
            user.is_flow_employee ? PLACEHOLDER_FLOW_COLLECTION : DEFAULT_PLACEHOLDER_AVATAR_COLLECTION);
    }

    renderImage(seed: string, name: string, avatarUrl: string | null | undefined, collection: string): TemplateResult {
        const url = typeof avatarUrl === 'string' ? avatarUrl.trim() : '';
        if (this.seed !== seed || this.url !== url || this.collection !== collection) {
            this.seed = seed;
            this.url = url;
            this.collection = collection;
            this.failed = false;
            this.source = resolveAvatarImageSrc({ seed, avatarUrl: url, collection });
        }
        const source = this.source;
        if (this.failed || !source) {
            const [initial] = Array.from(name.trim());
            return html`${initial ? initial.toUpperCase() : '?'}`;
        }
        // Старый img после смены пользователя или URL не должен скрыть новый.
        const onError = () => {
            if (this.source !== source) return;
            if (source.kind === 'remote') {
                this.source = resolveAvatarImageSrc({ seed, collection });
            } else {
                this.failed = true;
            }
            this.host.requestUpdate();
        };
        return html`${keyed(source, html`<img src=${source.src} alt="" @error=${onError}>`)}`;
    }
}
