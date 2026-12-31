/**
 * platform-user — кросс-сервисный компонент пользовательского меню.
 *
 * Канон: PlatformElement + Event Sourcing.
 *   - чтение: this.select(...) по auth/companies/theme/i18n
 *   - действия: this.dispatch(...), this.switchCompany(...), this.setTheme(...),
 *     this.setLocale(...), this.openModal(...)
 *   - смена компании: dispatch AUTH_COMPANY_SWITCH_REQUESTED → AUTH_COMPANY_SWITCHED
 *     (auth-company-navigation.effect: редирект на subdomain).
 *     Между вкладками: storage-ключ COMPANY_SWITCH_STORAGE_KEY + storage listener.
 *   - меню: пункт Apps (модалка `platform.services`), затем Профиль
 *     (открывает `platform.user_info` модалку с формой профиля),
 *     Компания (если есть хотя бы одна в списке; «Создать компанию» — только
 *     при роли owner текущей компании), Календарь, Документация, язык (en|ru),
 *     переключатель темы, Выйти.
 *   - меню живёт в `platform-popover` (top layer), поэтому одинаково работает
 *     в развёрнутом и свёрнутом sidebar и не обрезается его `overflow`.
 *
 * i18n namespace: 'platform' (см. core/i18n/translations/{ru,en}/platform.json).
 */

import { html, css } from 'lit';
import type { CSSResultGroup, PropertyDeclarations, PropertyValues, TemplateResult } from 'lit';
import { classMap } from 'lit/directives/class-map.js';
import { PlatformElement } from '../platform-element/index.js';
import { CoreEvents } from '../events/contract.js';
import { accountCompanyId, accountProfile } from '../utils/account-profile.js';
import type { AuthState } from '../events/reducers/auth.js';
import { COMPANIES_EVENTS } from '../events/reducers/companies.js';
import type { CompanyRecord } from '../events/reducers/companies.js';
import { buildCompanySubdomainUrl } from '../utils/company-url.js';
import { COMPANY_SWITCH_STORAGE_KEY } from '../events/effects/auth-company-navigation.effect.js';
import { buildServiceEntryUrl } from '../utils/build-service-entry-url.js';
import { accountAvatarStyles, UserAvatar } from './user-avatar.js';
import { surfaceActionStyles } from '../styles/shared/button.styles.js';
import './platform-popover.js';
import type { SelectController } from '../events/select-controller.js';
import { renderSupportLink } from './support-link.js';
import { AccountMenu, accountMenuStyles } from './account-menu.js';
import { renderMenuIcon } from './platform-icon.js';

export class PlatformUser extends PlatformElement {
    static i18nNamespace = 'platform';

    static override properties: PropertyDeclarations = {
        block: { type: Boolean, reflect: true },
        documentationTag: { type: String, attribute: 'documentation-tag' },
        _menuOpen: { state: true },
        _companySelectorOpen: { state: true },
    };

    constructor() {
        super();
        this.block = false;
        this.documentationTag = null;
        this._menuOpen = false;
        this._companySelectorOpen = false;

        this._authSelect = this.select(s => s.auth);
        this._companiesSelect = this.select((s) => s.companies.list);
        this._themeSelect = this.select((s) => s.theme.mode);
        this._localeSelect = this.select((s) => s.i18n.locale);

        this._companiesLoaded = false;
    }

    override connectedCallback(): void {
        super.connectedCallback();
        this.useDomEvent(window, 'storage', (e: StorageEvent) => this._onStorage(e));
    }

    override updated(changed: PropertyValues<this>): void {
        super.updated(changed);

        const auth = this._authSelect.value;
        if (auth.status === 'authenticated' && auth.user && !this._companiesLoaded) {
            this._companiesLoaded = true;
            this.dispatch(COMPANIES_EVENTS.LOAD_REQUESTED, null);
        }
    }

    _toggleMenu(e: Event): void {
        e.stopPropagation();
        const next = !this._menuOpen;
        this._menuOpen = next;
        if (!next) this._companySelectorOpen = false;
        if (next) void this._focusMenu();
    }

    private async _focusMenu(): Promise<void> {
        await this.updateComplete;
        if (this._menuOpen) this.renderRoot.querySelector<HTMLButtonElement>('.menu-item')?.focus({ preventScroll: true });
    }

    private _dismissMenu(event: CustomEvent<{reason: string}>): void {
        this._closeMenu();
        if (event.detail.reason === 'escape') {
            this.renderRoot.querySelector<HTMLButtonElement>('.user-button')?.focus({ preventScroll: true });
        }
    }

    _closeMenu(): void {
        this._menuOpen = false;
        this._companySelectorOpen = false;
    }

    _toggleCompanySelector(e: Event): void {
        e.stopPropagation();
        this._companySelectorOpen = !this._companySelectorOpen;
    }

    _switchCompany(companyId: string | undefined, e: Event): void {
        e.stopPropagation();
        const auth = this._authSelect.value;
        const currentCompanyId = accountCompanyId(auth);
        if (!companyId || companyId === currentCompanyId) {
            this._companySelectorOpen = false;
            return;
        }
        this.switchCompany(companyId);
    }

    _onStorage(event: StorageEvent): void {
        if (event.key !== COMPANY_SWITCH_STORAGE_KEY || !event.newValue) return;
        const parts = event.newValue.split('|');
        if (parts.length !== 3) return;
        const targetSubdomain = parts[2];
        if (!targetSubdomain) return;
        this._redirectToSubdomain(targetSubdomain);
    }

    _redirectToSubdomain(subdomain: string): void {
        const targetPath = `${window.location.pathname}${window.location.search}${window.location.hash}`;
        const targetUrl = buildCompanySubdomainUrl(subdomain, targetPath);
        if (targetUrl === window.location.href) return;
        window.location.href = targetUrl;
    }

    _openAgentDownload(): void {
        this._closeMenu();
        window.location.href = buildServiceEntryUrl('linnex-agent');
    }

    _openServicesHub(e: Event): void {
        e.stopPropagation();
        this._menuOpen = false;
        this.openModal('platform.services', {});
    }

    _openCreateCompany(e: Event): void {
        e.stopPropagation();
        this._menuOpen = false;
        this._companySelectorOpen = false;
        this.openModal('platform.company_create', null);
    }

    _logout(): void {
        this._menuOpen = false;
        this.dispatch(CoreEvents.AUTH_LOGOUT_REQUESTED, null);
    }

    override render(): TemplateResult {
        const auth = this._authSelect.value;
        const user = auth.user;
        if (!user) return html``;

        const companies = this._companiesSelect.value;
        const { currentCompanyId, companyName: currentCompanyName, canCreateCompany, email, avatar, name: displayName } =
            accountProfile(auth, companies);
        const hasCompaniesMenu = companies.length > 0;
        const themeMode = this._themeSelect.value;
        const actions = this.menu.render(auth, this._localeSelect.value, 'surface-action menu-item', this.documentationTag);
        if (!avatar.user_id) throw new Error('platform-user: missing user id');
        const name = displayName || this.t('menu.user_fallback');
        return html`
            ${this.block ? renderSupportLink(this.t('menu.support'), {className: 'support-entry', icon: 'help'}) : null}
            <div class="user-actions">
            <button
                type="button" class="user-button" aria-haspopup="dialog" aria-expanded=${this._menuOpen}
                @click=${this._toggleMenu}
                title=${[this.t('menu.user_button_title'), name, email].filter(Boolean).join(' · ')}
                aria-label=${name}
            >
                ${this.avatar.renderAccount(avatar)}
                <span class="user-info">
                    <span class="user-heading">
                        <span class="user-name">${name}</span>
                        <platform-icon class=${classMap({ chevron: true, open: this._menuOpen })}
                            name="chevron-down" size="13" aria-hidden="true"></platform-icon>
                    </span>
                    ${email ? html`<span class="user-email">${email}</span>` : ''}
                </span>
            </button>
            <slot class="toolbar-slot" name="user-toolbar"></slot>
            </div>

            <platform-popover
                trigger="manual"
                role="dialog"
                aria-label=${this.t('menu.user_button_title')}
                placement="top-start"
                offset="16"
                .anchor=${this._menuOpen ? this.renderRoot.querySelector<HTMLElement>('.user-button') : null}
                ?open=${this._menuOpen}
                @popover-dismiss=${this._dismissMenu}
            >
            ${this._menuOpen ? html`
                <div
                    class="user-menu"
                    @click=${(e: Event) => e.stopPropagation()}
                >
                    <button class="surface-action menu-item" type="button" data-menu-action="apps" @click=${this._openServicesHub}>
                        ${renderMenuIcon('apps')}
                        <span class="menu-item-label">${this.t('menu.apps')}</span>
                    </button>

                    <button class="surface-action menu-item menu-item-agent" type="button" data-menu-action="agent-download" @click=${this._openAgentDownload}>
                        ${renderMenuIcon('download')}
                        <span class="menu-item-label">${this.t('menu.agent_download')}</span>
                    </button>

                    <div class="menu-divider"></div>

                    ${actions.profile}

                    ${hasCompaniesMenu ? html`
                        <button class="surface-action menu-item company-selector" data-menu-action="company-selector" @click=${this._toggleCompanySelector}>
                            ${renderMenuIcon('building-one')}
                            <span class="menu-item-label">${currentCompanyName}</span>
                            <platform-icon
                                class=${classMap({ 'expand-icon': true, open: this._companySelectorOpen })}
                                name="chevron-right"
                                size="12"
                            ></platform-icon>
                        </button>
                        ${this._companySelectorOpen ? html`
                            <div class="company-list">
                                ${companies.map((company) => html`
                                    <button
                                        class=${classMap({ 'surface-action': true, 'company-item': true, active: company.company_id === currentCompanyId })}
                                        type="button"
                                        @click=${(e: Event) => this._switchCompany(company.company_id, e)}
                                    >
                                        <span class="company-item-name">
                                            <platform-icon name="building-one" size="14"></platform-icon>
                                            <span>${company.name}</span>
                                        </span>
                                        ${company.company_id === currentCompanyId ? html`
                                            <platform-icon class="check-icon" name="check" size="14"></platform-icon>
                                        ` : ''}
                                    </button>
                                `)}
                                ${canCreateCompany ? html`
                                    <button
                                        type="button"
                                        class="surface-action company-create-item"
                                        data-menu-action="create-company"
                                        @click=${this._openCreateCompany}
                                    >
                                        <span class="company-item-name">
                                            <platform-icon name="plus" size="14"></platform-icon>
                                            <span>${this.t('menu.create_company')}</span>
                                        </span>
                                    </button>
                                ` : ''}
                            </div>
                        ` : ''}
                    ` : ''}

                    <div class="menu-divider"></div>

                    ${actions.calendar}
                    ${actions.mail}
                    ${this.block ? null : actions.support}
                    ${actions.documentation}
                    ${actions.language}

                    <button class="surface-action menu-item" data-menu-action="theme" @click=${this.toggleTheme}>
                        ${renderMenuIcon(themeMode === 'dark' ? 'sun' : 'moon')}
                        <span class="menu-item-label">
                            ${themeMode === 'dark' ? this.t('menu.theme_light') : this.t('menu.theme_dark')}
                        </span>
                    </button>

                    <div class="menu-divider"></div>

                    <button class="surface-action menu-item danger" data-menu-action="logout" @click=${this._logout}>
                        ${renderMenuIcon('logout')}
                        <span class="menu-item-label">${this.t('menu.logout')}</span>
                    </button>
                </div>
            ` : ''}
            </platform-popover>
        `;
    }
    declare block: boolean;
    declare documentationTag: string | null;
    declare _menuOpen: boolean;
    declare _companySelectorOpen: boolean;
    private readonly menu = new AccountMenu(this, () => this._closeMenu());
    private readonly avatar = new UserAvatar(this);
    private _authSelect: SelectController<AuthState>;
    private _companiesSelect: SelectController<CompanyRecord[]>;
    private _themeSelect: SelectController<'dark' | 'light'>;
    private _localeSelect: SelectController<string>;
    private _companiesLoaded: boolean;

    static override styles: CSSResultGroup = [
        PlatformElement.styles,
        surfaceActionStyles,
        accountAvatarStyles,
        accountMenuStyles,
        css`
            :host { display: inline-block; position: relative; }
            :host([block]) { display: block; width: 100%; container: profile / inline-size; }

            .support-entry {
                display: flex;
                box-sizing: border-box;
                text-decoration: none;
                align-items: center;
                gap: var(--space-3);
                width: 100%;
                min-height: 44px;
                border-radius: var(--radius-lg);
                border: 0;
                padding: var(--space-2) var(--space-3);
                margin-block-end: var(--space-1);
                color: var(--text-primary);
                background: transparent;
                font-size: var(--text-sm);
                font-weight: var(--font-semibold);
                cursor: pointer;
            }
            .support-entry platform-icon { color: var(--accent); }
            .support-entry:hover { background: var(--accent-subtle); }
            .support-entry:focus-visible { outline: var(--focus-outline); }
            .user-actions {
                display: flex;
                align-items: center;
                box-sizing: border-box;
                min-width: 0;
                padding: var(--space-1);
                border-radius: var(--radius-lg);
                background: var(--glass-solid-subtle);
                transition: var(--motion-transition-colors);
            }
            .user-actions:focus-within { background: var(--bg-elevated); }
            @media (hover: hover) and (pointer: fine) {
                .user-actions:hover { background: var(--bg-elevated); }
                .user-button:hover .chevron { color: var(--accent); }
            }
            .user-button {
                display: flex;
                align-items: center;
                flex: 1;
                min-width: 0;
                gap: var(--space-3);
                padding: var(--space-2);
                background: transparent;
                border: 0;
                border-radius: var(--radius-lg);
                cursor: pointer;
                color: var(--text-primary);
                transition: var(--motion-transition-colors);
                text-align: start;
            }
            .user-button[aria-expanded="true"] .chevron { color: var(--accent); }
            .user-button:focus-visible { outline: none; }
            .user-button:focus-visible .user-avatar {
                outline: var(--focus-outline);
                outline-offset: 2px;
            }
            .toolbar-slot { display: flex; flex: none; align-items: center; }
            .user-heading { display: flex; align-items: center; gap: var(--space-1); }
            .chevron { flex: none; }
            @container profile (max-width: 10rem) {
                .support-entry { padding: var(--space-1); justify-content: center; }
                .support-entry span { display: none; }
                .user-actions {
                    flex-direction: column;
                    width: fit-content;
                    margin-inline: auto;
                    border-radius: var(--radius-full);
                }
                .user-button .user-info { display: none; }
                .user-button {
                    padding: 6px;
                    flex: none;
                    border-radius: var(--radius-full);
                }
            }
            .user-info {
                flex: 1;
                min-width: 0;
                display: flex;
                flex-direction: column;
            }
            .user-name {
                font-size: var(--text-ui);
                font-weight: var(--font-semibold);
                color: var(--text-primary);
                white-space: nowrap;
                overflow: hidden;
                text-overflow: ellipsis;
            }
            .user-email {
                font-size: var(--text-xs);
                color: var(--text-tertiary);
                white-space: nowrap;
                overflow: hidden;
                text-overflow: ellipsis;
                margin-top: 2px;
            }

            .chevron {
                color: var(--text-tertiary);
                transition: transform var(--motion-duration-micro);
            }
            .chevron.open { transform: rotate(180deg); }

            .user-menu {
                padding: var(--space-1) 0;
                width: min(280px, calc(100vw - var(--space-4)));
                box-sizing: border-box;
                max-height: calc(100dvh - var(--space-4));
                overflow: auto;
                overscroll-behavior: contain;
            }

            .menu-item {
                display: flex;
                align-items: center;
                gap: var(--space-3);
                width: 100%;
                padding: var(--space-2) var(--space-3);
                background: transparent;
                border: none;
                cursor: pointer;
                font-size: var(--text-base);
                color: var(--text-primary);
                text-align: start;
            }
            .menu-item.danger { color: var(--error); --_surface-hover: var(--error-bg); }
            .menu-item.company-selector { justify-content: space-between; }

            .expand-icon {
                color: var(--text-tertiary);
                transition: transform var(--motion-duration-micro);
            }
            .expand-icon.open { transform: rotate(90deg); }

            .menu-divider {
                height: 1px;
                background: var(--glass-border-subtle);
                margin: var(--space-1) 0;
            }

            .company-list {
                background: var(--glass-solid-subtle);
                margin: 0 var(--space-2) var(--space-2);
                padding: var(--space-1) var(--space-2) var(--space-1) var(--space-3);
                border-left: 2px solid var(--glass-border-medium);
                border-radius: 0 var(--radius-md) var(--radius-md) 0;
                display: flex;
                flex-direction: column;
                gap: var(--space-1);
            }
            .company-item {
                display: flex;
                justify-content: space-between;
                align-items: center;
                padding: var(--space-2) var(--space-3);
                background: transparent;
                border: 1px solid transparent;
                border-radius: var(--radius-md);
                cursor: pointer;
                font-size: var(--text-base);
                color: var(--text-primary);
            }
            .company-item.active {
                --_surface-hover: var(--accent-subtle);
                --_surface-hover-border: var(--accent);
                background: var(--accent-subtle);
                border-color: var(--accent);
                color: var(--accent);
                font-weight: var(--font-semibold);
            }
            .company-item-name {
                display: inline-flex;
                align-items: center;
                gap: var(--space-2);
                min-width: 0;
            }
            .check-icon { color: var(--accent); }

            .company-create-item {
                display: flex;
                align-items: center;
                width: 100%;
                padding: var(--space-2) var(--space-3);
                margin-top: var(--space-1);
                background: transparent;
                border: 1px dashed var(--glass-border-medium);
                border-radius: var(--radius-md);
                cursor: pointer;
                font-size: var(--text-sm);
                color: var(--accent);
                font-weight: var(--font-medium);
                text-align: left;
            }
            .company-create-item { --_surface-hover-border: var(--accent); }
        `,
    ];
}

customElements.define('platform-user', PlatformUser);
