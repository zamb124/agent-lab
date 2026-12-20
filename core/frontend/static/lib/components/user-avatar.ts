/** Одна цепочка загрузки для меню, чипа и профиля. Имя доступно на родительском элементе. */
import { html, type ReactiveControllerHost, type TemplateResult } from 'lit';
import { keyed } from 'lit/directives/keyed.js';
import { resolveAvatarImageSrc } from '../utils/placeholder-avatar.js';

interface AvatarUser {
    user_id: string;
    name: string;
    avatar_url?: string | null | undefined;
}

export class UserAvatar {
    private userId = '';
    private url = '';
    private failed = false;
    private source: ReturnType<typeof resolveAvatarImageSrc> | undefined;

    constructor(private readonly host: ReactiveControllerHost) {}

    render(user: AvatarUser): TemplateResult {
        const url = user.avatar_url?.trim() ?? '';
        if (this.userId !== user.user_id || this.url !== url) {
            this.userId = user.user_id;
            this.url = url;
            this.failed = false;
            this.source = resolveAvatarImageSrc({ seed: this.userId, avatarUrl: url });
        }
        const source = this.source;
        if (this.failed || !source) {
            return html`${Array.from(user.name.trim())[0]?.toUpperCase() ?? '?'}`;
        }
        // Старый img после смены пользователя или URL не должен скрыть новый.
        const onError = () => {
            if (this.source !== source) return;
            if (source.kind === 'remote') {
                this.source = resolveAvatarImageSrc({ seed: this.userId });
            } else {
                this.failed = true;
            }
            this.host.requestUpdate();
        };
        return html`${keyed(source, html`<img src=${source.src} alt="" @error=${onError}>`)}`;
    }
}
