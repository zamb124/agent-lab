/**
 * platform-service-switcher-sheet — единый универсальный bottom-sheet (mobile shell 2026).
 *
 * Открывается с правой вкладки 'Профиль' любого сервисного <platform-bottom-nav>.
 * Содержит:
 *   - блок контекста: сверху текущая компания и раскрывающийся список смены (+ создание, если owner),
 *     ниже строка аккаунта (имя/email как в platform-user)
 *   - сетка переключения сервисов (platform-services-launcher)
 *   - быстрые ссылки на консольные страницы (Settings / Team / Billing / API keys)
 *   - профиль: `platform.user_info` с `userId` текущего пользователя (как `platform-user`)
 *   - тёмная/светлая тема (this.setTheme)
 *   - уведомления (platform-notification-manager)
 *   - logout (AUTH_LOGOUT_REQUESTED)
 *
 * kind: 'platform.service_switcher'
 */

import { html, css } from 'lit';
import { classMap } from 'lit/directives/class-map.js';
import { PlatformBottomSheet } from '../layout/platform-bottom-sheet.js';
import { registerBottomSheetKind } from '../../utils/bottom-sheet-registry.js';
import { CoreEvents } from '../../events/contract.js';
import { COMPANIES_EVENTS } from '../../events/reducers/companies.js';
import { buildFrontendPublicPath, currentServiceId } from '../../utils/build-service-entry-url.js';
import { I18nNs } from '../../utils/i18n-namespace.js';
import { UserAvatar, accountAvatarStyles } from '../user-avatar.js';
import { AccountMenu, accountMenuStyles } from '../account-menu.js';
import { renderMenuIcon } from '../platform-icon.js';
import { launchFromSwitcher } from '../platform-services-launcher.js';
import '../platform-notification-manager.js';
import type {CSSResultGroup, PropertyDeclarations, PropertyValues, TemplateResult} from 'lit';
import type { SelectController } from '../../events/select-controller.js';
import { accountCompanyId, accountProfile } from '../../utils/account-profile.js';
import type { AuthState } from '../../events/reducers/auth.js';
import type { CompanyRecord } from '../../events/reducers/companies.js';

export class PlatformServiceSwitcherSheet extends PlatformBottomSheet {
    static bottomSheetKind = 'platform.service_switcher';
    static i18nNamespace = 'platform';

    static override properties: PropertyDeclarations = {
        ...PlatformBottomSheet.properties,
        _companyPickerOpen: { state: true },
    };
    declare _companyPickerOpen: boolean;

    private readonly menu = new AccountMenu(this, () => this._requestClose());
    private readonly avatar = new UserAvatar(this);
    private _companiesBootstrapDispatched: boolean;
    private _authSelect: SelectController<AuthState>;
    private _companiesSelect: SelectController<CompanyRecord[]>;
    private _themeSelect: SelectController<'dark' | 'light'>;
    private _localeSelect: SelectController<string>;

    static override styles: CSSResultGroup = [
        PlatformBottomSheet.styles,
        accountAvatarStyles,
        accountMenuStyles,
        css`
            :host([open]) {
                --service-switcher-section-gap: var(--space-5);
            }

            .switcher-body {
                display: flex;
                flex-direction: column;
                gap: var(--service-switcher-section-gap);
            }

            .user-card {
                padding: var(--space-2) var(--space-3);
                border-radius: var(--radius-xl);
                background: var(--glass-tint-medium);
                border: 1px solid var(--glass-border-subtle);
            }
            .user-card-heading, .user-card-info, .user-card-company-row {
                display: flex;
                align-items: center;
                gap: var(--space-2);
                min-width: 0;
            }
            .user-card-info {
                flex: 1;
                min-height: var(--control-min-tap-target);
                padding: 0;
                text-align: start;
                background: transparent;
                border: none;
                font: inherit;
                color: var(--text-primary);
                border-radius: var(--radius-lg);
            }
            .company-picker-toggle { cursor: pointer; }
            .company-picker-toggle:focus-visible { outline: var(--focus-outline); }
            .company-picker-toggle:hover .picker-chevron { color: var(--accent); }
            .user-card-text { display: grid; min-width: 0; gap: var(--space-1); }
            .user-card-name, .user-card-meta {
                white-space: nowrap;
                overflow: hidden;
                text-overflow: ellipsis;
            }
            .user-card-name { font-size: var(--text-base); font-weight: var(--font-semibold); }
            .user-card-meta { font-size: var(--text-sm); color: var(--text-secondary); }

            .picker-chevron {
                flex: none;
                color: var(--text-secondary);
                transition: transform var(--motion-duration-micro) var(--motion-ease-standard);
            }

            .picker-chevron.open {
                transform: rotate(180deg);
            }

            .company-picker-list {
                margin-top: var(--space-3);
                padding-top: var(--space-3);
                border-top: 1px solid var(--glass-border-subtle);
                display: flex;
                flex-direction: column;
                gap: var(--space-1);
            }

            .company-picker-item {
                display: flex;
                align-items: center;
                justify-content: space-between;
                gap: var(--space-2);
                width: 100%;
                padding: var(--space-2) var(--space-3);
                border: 1px solid transparent;
                border-radius: var(--radius-lg);
                background: var(--glass-tint-subtle);
                color: var(--text-primary);
                font: inherit;
                font-size: var(--text-sm);
                text-align: left;
                cursor: pointer;
                transition: background var(--motion-duration-micro), border-color var(--motion-duration-micro);
                box-sizing: border-box;
            }

            .company-picker-item:hover {
                background: var(--glass-tint-medium);
            }

            .company-picker-item.active {
                border-color: var(--accent);
                background: var(--accent-subtle);
            }

            .company-picker-item-label {
                display: flex;
                align-items: center;
                gap: var(--space-2);
                min-width: 0;
            }

            .company-picker-item-label span {
                overflow: hidden;
                text-overflow: ellipsis;
                white-space: nowrap;
            }

            .company-picker-item--create {
                border-style: dashed;
                border-color: var(--glass-border-medium);
            }

            .section-title {
                font-size: var(--text-xs);
                font-weight: var(--font-semibold);
                color: var(--text-tertiary);
                text-transform: uppercase;
                letter-spacing: var(--tracking-wide);
                margin: 0 0 var(--space-2);
            }

            .links {
                display: grid;
                grid-template-columns: repeat(auto-fit, minmax(min(100%, 10rem), 1fr));
                gap: var(--space-2);
            }

            :host .link-btn {
                text-decoration: none;
                overflow-wrap: anywhere;
                display: flex;
                align-items: center;
                gap: var(--space-2);
                padding: var(--space-3);
                background: var(--glass-tint-subtle);
                border: 1px solid var(--glass-border-subtle);
                border-radius: var(--radius-md);
                color: var(--text-primary);
                font: inherit;
                font-size: var(--text-sm);
                text-align: left;
                cursor: pointer;
                transition: var(--motion-transition-interactive);
            }

            [data-menu-action="support"] { grid-column: 1 / -1; }
            .lang-row { margin-bottom: var(--space-2); }

            .link-btn:hover {
                background: var(--glass-tint-medium);
                border-color: var(--glass-border-medium);
            }

            .link-btn:active {
                transform: scale(0.98);
            }

            .theme-row {
                display: flex;
                gap: var(--space-2);
            }

            :host .theme-pill {
                min-width: 0;
                overflow-wrap: anywhere;
                flex: 1;
                display: flex;
                align-items: center;
                justify-content: center;
                gap: var(--space-2);
                padding: var(--space-3);
                background: var(--glass-tint-subtle);
                border: 1px solid var(--glass-border-subtle);
                border-radius: var(--radius-full);
                color: var(--text-primary);
                font: inherit;
                font-size: var(--text-sm);
                cursor: pointer;
                transition: var(--motion-transition-interactive);
            }

            .theme-pill.active {
                background: var(--accent-subtle);
                border-color: var(--accent);
                color: var(--accent);
                font-weight: var(--font-semibold);
            }

            .logout-row {
                margin-top: var(--space-2);
            }

            .logout-btn {
                width: 100%;
                display: flex;
                align-items: center;
                justify-content: center;
                gap: var(--space-2);
                padding: var(--space-3);
                background: var(--error-bg);
                border: 1px solid var(--error-border);
                border-radius: var(--control-radius);
                color: var(--error);
                font: inherit;
                font-size: var(--text-sm);
                font-weight: var(--font-semibold);
                cursor: pointer;
                transition: var(--motion-transition-interactive);
            }

            .logout-btn:hover {
                background: color-mix(in srgb, var(--error-bg) 80%, transparent);
            }

        `,
    ];

    constructor() {
        super();
        this.snap = 'full';
        this._companyPickerOpen = false;
        this._companiesBootstrapDispatched = false;
        this._authSelect = this.select(s => s.auth);
        this._companiesSelect = this.select((s) => s.companies.list);
        this._themeSelect = this.select((s) => s.theme.mode);
        this._localeSelect = this.select((s) => s.i18n.locale);
    }

    override willUpdate(changed: PropertyValues<this>): void {
        super.willUpdate(changed);
        this.heading = this.t('service_switcher.heading');
        if (!changed.has('open')) {
            return;
        }
        if (!this.open) {
            this._companyPickerOpen = false;
            return;
        }
        const auth = this._authSelect.value;
        if (auth.status === 'authenticated' && auth.user && !this._companiesBootstrapDispatched) {
            this._companiesBootstrapDispatched = true;
            queueMicrotask(() => {
                if (this.isConnected) {
                    this.dispatch(COMPANIES_EVENTS.LOAD_REQUESTED, null);
                }
            });
        }
    }

    private consoleLink(route: 'dashboard' | 'team' | 'billing' | 'api-keys', icon: string, label: string) {
        const local = currentServiceId() === I18nNs.FRONTEND;
        const path = '/' + route;
        return html`<a class="link-btn" href=${buildFrontendPublicPath(path)}
            @click=${(event: MouseEvent) => {
                if (event.metaKey || event.ctrlKey || event.shiftKey || event.altKey || event.defaultPrevented) return;
                this._requestClose();
                if (local) {
                    event.preventDefault();
                    this.navigate(route);
                }
            }}>
            ${renderMenuIcon(icon)}
            <span>${label}</span>
        </a>`;
    }

    _onThemeSelect(mode: string): void {
        this.setTheme(mode);
    }

    _onLogout() {
        this._requestClose();
        this.dispatch(CoreEvents.AUTH_LOGOUT_REQUESTED, null);
    }

    _toggleCompanyPicker(e: Event): void {
        e.stopPropagation();
        this._companyPickerOpen = !this._companyPickerOpen;
    }

    _switchCompanyFromPicker(companyId: string | undefined, e: Event): void {
        e.stopPropagation();
        const auth = this._authSelect.value;
        const currentId = accountCompanyId(auth);
        if (companyId === currentId || typeof companyId !== 'string') {
            this._companyPickerOpen = false;
            return;
        }
        this.switchCompany(companyId);
    }

    _openCreateCompany(e: Event): void {
        e.stopPropagation();
        this._companyPickerOpen = false;
        this._requestClose();
        this.openModal('platform.company_create', null);
    }

    override renderBody(): TemplateResult {
        const auth = this._authSelect.value;
        const themeMode = this._themeSelect.value;
        const companies = this._companiesSelect.value;
        const { currentCompanyId, companyName, canCreateCompany, name, email, avatar } = accountProfile(auth, companies);
        const cardTitle = auth.user ? name || email || this.t('menu.user_fallback') : '';
        const hasCompaniesMenu = companies.length > 0;
        const actions = this.menu.render(auth, this._localeSelect.value, 'link-btn');
        const identity = html`
            ${avatar.user_id ? this.avatar.renderAccount(avatar) : ''}
            <span class="user-card-text">
                <span class="user-card-company-row">
                    <span class="user-card-name">${companyName || this.t('service_switcher.no_company')}</span>
                    ${hasCompaniesMenu ? html`
                        <platform-icon class=${classMap({ 'picker-chevron': true, open: this._companyPickerOpen })}
                            name="chevron-down" size="14" aria-hidden="true"></platform-icon>` : ''}
                </span>
                ${cardTitle ? html`<span class="user-card-meta">${cardTitle}</span>` : ''}
            </span>
        `;
        return html`
            <div class="switcher-body">
                <div class="user-card" data-notification-frame>
                    <div class="user-card-heading">
                        ${hasCompaniesMenu ? html`
                            <button type="button" class="user-card-info company-picker-toggle"
                                aria-expanded=${this._companyPickerOpen ? 'true' : 'false'}
                                aria-description=${this.t('service_switcher.company_list_aria')}
                                title=${this.t('service_switcher.company_list_aria')}
                                @click=${this._toggleCompanyPicker}>${identity}</button>`
                            : html`<div class="user-card-info">${identity}</div>`}
                        <platform-notification-manager></platform-notification-manager>
                    </div>
                    ${hasCompaniesMenu && this._companyPickerOpen
                        ? html`
                            <div class="company-picker-list" role="list">
                                ${companies.map((company) => html`
                                    <button
                                        type="button"
                                        class=${classMap({
                                            'company-picker-item': true,
                                            active: company.company_id === currentCompanyId,
                                        })}
                                        role="listitem"
                                        @click=${(e: Event) => this._switchCompanyFromPicker(company.company_id, e)}
                                    >
                                        <span class="company-picker-item-label">
                                            <platform-icon name="building-one" size="14"></platform-icon>
                                            <span>${company.name}</span>
                                        </span>
                                        ${company.company_id === currentCompanyId
                                            ? html`<platform-icon class="check-icon" name="check" size="14"></platform-icon>`
                                            : ''}
                                    </button>
                                `)}
                                ${canCreateCompany
                                    ? html`
                                        <button
                                            type="button"
                                            class="company-picker-item company-picker-item--create"
                                            @click=${this._openCreateCompany}
                                        >
                                            <span class="company-picker-item-label">
                                                <platform-icon name="plus" size="14"></platform-icon>
                                                <span>${this.t('menu.create_company')}</span>
                                            </span>
                                        </button>
                                    `
                                    : ''}
                            </div>
                        `
                        : ''}
                </div>

                <div class="links">${actions.support}</div>
                <section>
                    <h3 class="section-title">${this.t('service_switcher.services_title')}</h3>
                    <platform-services-launcher
                        layout="menu"
                        navigate-mode="event-only"
                        @service-launch=${(event: CustomEvent<{ serviceId: string }>) => launchFromSwitcher(event, () => this._requestClose())}
                    ></platform-services-launcher>
                </section>

                <section>
                    <h3 class="section-title">${this.t('service_switcher.quick_title')}</h3>
                    <div class="links">
                        ${actions.profile}
                        ${actions.calendar}
                        ${actions.mail}
                        ${actions.documentation}
                    </div>
                </section>

                <section>
                    <h3 class="section-title">${this.t('service_switcher.settings_title')}</h3>
                    <div class="links">
                        ${this.consoleLink('dashboard', 'building-one', this.t('service_switcher.settings_console'))}
                        ${this.consoleLink('team', 'users', this.t('service_switcher.settings_team'))}
                        ${this.consoleLink('billing', 'chart', this.t('service_switcher.settings_billing'))}
                        ${this.consoleLink('api-keys', 'key', this.t('service_switcher.settings_api_keys'))}
                    </div>
                </section>

                <section>
                    <h3 class="section-title">${this.t('service_switcher.preferences_title')}</h3>
                    ${actions.language}
                    <div class="theme-row">
                        <button
                            type="button"
                            class="theme-pill ${themeMode === 'light' ? 'active' : ''}"
                            @click=${() => this._onThemeSelect('light')}
                        >
                            ${renderMenuIcon('sun')}
                            <span>${this.t('service_switcher.theme_light')}</span>
                        </button>
                        <button
                            type="button"
                            class="theme-pill ${themeMode === 'dark' ? 'active' : ''}"
                            @click=${() => this._onThemeSelect('dark')}
                        >
                            ${renderMenuIcon('moon')}
                            <span>${this.t('service_switcher.theme_dark')}</span>
                        </button>
                    </div>
                </section>

                <div class="logout-row">
                    <button type="button" class="logout-btn" @click=${() => this._onLogout()}>
                        ${renderMenuIcon('logout')}
                        <span>${this.t('service_switcher.logout')}</span>
                    </button>
                </div>
            </div>
        `;
    }
}

customElements.define('platform-service-switcher-sheet', PlatformServiceSwitcherSheet);
registerBottomSheetKind(
    PlatformServiceSwitcherSheet.bottomSheetKind,
    'platform-service-switcher-sheet',
);
