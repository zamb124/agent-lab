/**
 * platform-user-chip — компактное представление пользователя по `user_id`.
 *
 * Источник данных:
 *   - state.auth.user (если userId совпадает с текущим пользователем);
 *   - state.team.members (участники активной компании).
 *
 * Чип сам триггерит загрузку списка участников при первом монтировании, если
 * команда ещё не загружена и пользователь аутентифицирован. Это даёт ровно один
 * GET /api/team/members на сервис, lookup которого закрывает все чипы на странице.
 *
 * Если member не найден (бывший участник, service-account, чужая компания) —
 * чип показывает только подпись user_chip.unknown и не реагирует на клик.
 *
 * Клик (interactive=true и пользователь найден) открывает core-модалку
 * platform.user_info (см. platform-user-info-modal.js).
 *
 * i18n namespace: 'platform'.
 */

import { html, css } from 'lit';
import type { CSSResultGroup, PropertyDeclarations, PropertyValues, TemplateResult } from 'lit';
import { PlatformElement } from '../platform-element/index.js';
import { TEAM_EVENTS } from '../events/reducers/team.js';
import type { TeamState } from '../events/reducers/team.js';
import type { AuthState } from '../events/reducers/auth.js';
import type { SelectController } from '../events/select-controller.js';
import { UserAvatar } from './user-avatar.js';
import { surfaceActionStyles } from '../styles/shared/button.styles.js';
import { isPlainRecord } from '../events/payload.js';

interface WorkCountsView {
    total_open_count?: number;
}

function workCountsView(value: unknown): WorkCountsView | undefined {
    if (value === undefined) return undefined;
    if (!isPlainRecord(value)) {
        throw new Error('platform-user-chip: work item counts must be an object');
    }
    const total = value.total_open_count;
    if (total !== undefined && typeof total !== 'number') {
        throw new Error('platform-user-chip: total_open_count must be a number');
    }
    const view: WorkCountsView = {};
    if (typeof total === 'number') view.total_open_count = total;
    return view;
}

function userRaw(value: unknown): Record<string, unknown> {
    if (value === undefined || value === null) {
        const empty: Record<string, unknown> = {};
        return empty;
    }
    if (!isPlainRecord(value)) {
        throw new Error('platform-user-chip: auth user raw must be an object');
    }
    return value;
}

const ALLOWED_SIZES = new Set(['sm', 'md']);

interface ChipUser {
    user_id: string;
    name: string;
    email: string | null;
    avatar_url: string | null;
    is_self: boolean;
    is_flow_employee?: boolean;
}

export class PlatformUserChip extends PlatformElement {
    static i18nNamespace = 'platform';

    static override properties: PropertyDeclarations = {
        userId: { type: String, attribute: 'user-id' },
        size: { type: String },
        interactive: { type: Boolean },
        showWorkCount: { type: Boolean, attribute: 'show-work-count' },
    };

    declare userId: string;
    declare size: string;
    declare interactive: boolean;
    declare showWorkCount: boolean;
    private readonly avatar = new UserAvatar(this);

    _teamSel: SelectController<TeamState>;
    _authSel: SelectController<AuthState>;
    _workCountsSel: SelectController<WorkCountsView | undefined>;
    _loadDispatched: boolean;

    static override styles: CSSResultGroup = [
        PlatformElement.styles,
        surfaceActionStyles,
        css`
            :host {
                display: inline-flex;
                align-items: center;
                gap: var(--space-2);
                max-width: 100%;
                min-width: 0;
            }

            .chip {
                display: inline-flex;
                align-items: center;
                gap: var(--space-2);
                padding: 2px 8px 2px 2px;
                background: transparent;
                border: 1px solid transparent;
                border-radius: var(--radius-full);
                color: var(--text-primary);
                font: inherit;
                cursor: default;
                max-width: 100%;
                min-width: 0;
                text-align: left;
                transition: background var(--motion-duration-micro) ease,
                            border-color var(--motion-duration-micro) ease;
            }

            .chip.interactive {
                cursor: pointer;
                --_surface-hover: var(--glass-tint-medium);
                --_surface-hover-border: var(--glass-border-subtle);
            }

            .avatar {
                flex-shrink: 0;
                display: inline-flex;
                align-items: center;
                justify-content: center;
                width: 24px;
                height: 24px;
                border-radius: 50%;
                background: var(--accent-subtle);
                color: var(--accent);
                font-size: var(--text-xs);
                font-weight: var(--font-semibold);
                overflow: hidden;
            }

            .avatar img {
                width: 100%;
                height: 100%;
                object-fit: cover;
                border-radius: 50%;
            }

            .body {
                display: inline-flex;
                flex-direction: column;
                min-width: 0;
                line-height: 1.2;
            }

            .name {
                color: var(--text-primary);
                font-size: var(--text-sm);
                font-weight: var(--font-medium);
                white-space: nowrap;
                overflow: hidden;
                text-overflow: ellipsis;
            }

            .email {
                color: var(--text-tertiary);
                font-size: var(--text-xs);
                white-space: nowrap;
                overflow: hidden;
                text-overflow: ellipsis;
            }

            .unknown .name {
                color: var(--text-tertiary);
                font-style: italic;
            }

            :host([size="md"]) .avatar {
                width: 32px;
                height: 32px;
                font-size: var(--text-sm);
            }

            .work-count {
                flex-shrink: 0;
                display: inline-flex;
                align-items: center;
                justify-content: center;
                text-decoration: none;
                box-sizing: border-box;
                min-width: 20px;
                height: 20px;
                padding: 0 6px;
                border-radius: var(--radius-full);
                background: var(--accent);
                color: var(--text-on-accent);
                font-size: var(--text-xs);
                font-weight: var(--font-semibold);
                border: none;
                cursor: pointer;
            }

            @media (hover: hover) and (pointer: fine) {
                .work-count:hover { background: var(--accent-hover); }
            }
            .work-count:focus-visible { outline: var(--focus-outline); }
            .work-count:active { box-shadow: var(--platform-btn-edge-pressed); }
            @media (pointer: coarse), (hover: none) {
                .work-count {
                    min-width: var(--control-min-tap-target);
                    min-height: var(--control-min-tap-target);
                }
            }
        `,
    ];

    constructor() {
        super();
        this.userId = '';
        this.size = 'sm';
        this.interactive = true;
        this.showWorkCount = false;
        this._teamSel = this.select((s) => s.team);
        this._authSel = this.select((s) => s.auth);
        this._workCountsSel = this.select((s) => workCountsView(s.worktrackerWorkItemCounts));
        this._loadDispatched = false;
    }

    override willUpdate(changed: PropertyValues<this>): void {
        super.willUpdate(changed);
        if (!ALLOWED_SIZES.has(this.size)) {
            throw new Error(`platform-user-chip: invalid size "${this.size}" (allowed: sm | md)`);
        }
        const auth = this._authSel.value;
        const team = this._teamSel.value;
        if (
            !this._loadDispatched
            && !this._resolveUser()?.is_self
            && auth.status === 'authenticated'
            && team.members.length === 0
            && team.loading === false
        ) {
            this._loadDispatched = true;
            this.dispatch(TEAM_EVENTS.MEMBERS_LOAD_REQUESTED, null);
        }
    }

    _resolveUser(): ChipUser | null {
        const userId = this.userId;
        if (typeof userId !== 'string' || userId.length === 0) {
            throw new Error('platform-user-chip: user-id required (non-empty string)');
        }
        const auth = this._authSel.value;
        const currentUser = auth.user;
        if (currentUser) {
            const raw = userRaw(currentUser.raw);
            const currentId = raw.user_id || currentUser.id;
            if (currentId === userId) {
                return {
                    user_id: userId,
                    name: String(currentUser.name || raw.name || this.t('user_chip.you')),
                    email: Array.isArray(raw.emails) && raw.emails.length > 0 ? String(raw.emails[0]) : null,
                    avatar_url: typeof raw.avatar_url === 'string' && raw.avatar_url.length > 0 ? raw.avatar_url : null,
                    is_self: true,
                };
            }
        }
        const team = this._teamSel.value;
        const member = team.members.find((m) => m.user_id === userId);
        if (member) {
            return {
                user_id: String(member.user_id),
                name: typeof member.name === 'string' && member.name.trim() ? member.name : this.t('user_chip.unknown'),
                email: typeof member.email === 'string' ? member.email : null,
                avatar_url: typeof member.avatar_url === 'string' ? member.avatar_url : null,
                is_flow_employee: member.is_flow_employee === true,
                is_self: false,
            };
        }
        return null;
    }

    _onClick(): void {
        if (!this.interactive) return;
        const user = this._resolveUser();
        if (!user) return;
        this.openLinkedObject({ kind: 'user', id: user.user_id });
    }

    _renderWorkCountBadge(user: ChipUser): TemplateResult | null {
        if (!this.showWorkCount || !user.is_self) {
            return null;
        }
        const counts = this._workCountsSel.value;
        if (counts === undefined) {
            throw new Error('platform-user-chip: work counts missing');
        }
        const total = typeof counts.total_open_count === 'number' ? counts.total_open_count : 0;
        if (total <= 0) {
            return null;
        }
        return html`
            <a href="/worktracker/inbox" class="work-count"
                title=${this.t('user_chip.work_count_title')}
                aria-label=${this.t('user_chip.work_count_aria')}
                @click=${(event: MouseEvent) => event.stopPropagation()}
            >${total > 99 ? '99+' : total}</a>
        `;
    }

    override render(): TemplateResult {
        const user = this._resolveUser();
        if (!user) {
            return html`
                <span class="chip unknown">
                    <span class="avatar" aria-hidden="true">?</span>
                    <span class="body">
                        <span class="name">${this.t('user_chip.unknown')}</span>
                    </span>
                </span>
            `;
        }
        const interactive = this.interactive;
        const showEmail = this.size === 'md' && user.email;
        return html`
            <button
                type="button"
                class=${interactive ? 'chip interactive surface-action' : 'chip'}
                ?disabled=${!interactive}
                title=${user.name}
                @click=${this._onClick}
            >
                <span class="avatar" aria-hidden="true">${this.avatar.render(user)}</span>
                <span class="body">
                    <span class="name">${user.name}</span>
                    ${showEmail ? html`<span class="email">${user.email}</span>` : null}
                </span>
            </button>
            ${this._renderWorkCountBadge(user)}
        `;
    }
}

customElements.define('platform-user-chip', PlatformUserChip);
