/**
 * Общий левый rail почты и календаря: аватары ящиков, switcher Mail/Calendar, settings.
 * В компактном меню календаря inline размещает переключатель и ящики в строку.
 */
import { html, css, nothing } from 'lit';
import type { CSSResultGroup, PropertyDeclarations, TemplateResult } from 'lit';
import { PlatformElement } from '../platform-element/index.js';
import './platform-icon.js';
import { surfaceActionStyles } from '../styles/shared/button.styles.js';
import { repeat } from 'lit/directives/repeat.js';
import { MAIL_EVENTS } from '../events/reducers/mail.js';
import type { MailBindingRecord, MailState } from '../events/reducers/mail.js';
import type { SelectController } from '../events/select-controller.js';
import { initialsFromName } from '../utils/hash-string.js';
import { resolvePaletteColor } from '../utils/color-palette.js';

export class PlatformMailCalendarRail extends PlatformElement {
    static i18nNamespace = 'mail';

    static override properties: PropertyDeclarations = {
        surface: { type: String, reflect: true },
        showSettings: { type: Boolean, attribute: 'show-settings' },
    };
    declare surface: string;
    declare showSettings: boolean;

    static override styles: CSSResultGroup = [
        PlatformElement.styles,
        surfaceActionStyles,
        css`
            :host {
                display: flex;
                flex-direction: column;
                align-items: center;
                width: var(--mail-rail-width);
                min-height: 0;
                padding: var(--space-4) var(--space-2);
                padding-top: max(var(--space-4), env(safe-area-inset-top, 0px));
                gap: var(--space-2);
                background: var(--bg-surface);
                border-right: 1px solid var(--border-subtle);
                box-sizing: border-box;
            }
            .rail-spacer {
                flex: 1;
                min-height: var(--space-2);
            }
            .rail-switch {
                display: flex;
                flex-direction: column;
                align-items: center;
                gap: var(--space-1);
                padding-top: var(--space-2);
                border-top: 1px solid var(--border-subtle);
                width: 100%;
            }
            :host([inline]) {
                flex-flow: row wrap;
                padding: var(--space-1);
                width: 100%;
                border: none;
                border-bottom: 1px solid var(--border-subtle);
            }
            :host([inline]) .rail-switch {
                flex-direction: row;
                width: auto;
                border: none;
                padding: 0;
            }
            :host([inline]) .rail-spacer { display: none; }
            .rail-btn {
                width: var(--control-height);
                height: var(--control-height);
                border-radius: var(--radius-full);
                border: 1px solid transparent;
                background: transparent;
                color: var(--text-primary);
                cursor: pointer;
                display: grid;
                place-items: center;
                position: relative;
                font-size: 0.75rem;
                font-weight: 600;
                flex-shrink: 0;
                transition: var(--motion-transition-colors);
                --_surface-hover: var(--glass-tint-medium);
            }
            .rail-btn[aria-current="page"] {
                --_surface-hover: var(--accent-subtle);
                --_surface-hover-border: var(--accent);
                background: var(--accent-subtle);
                color: var(--accent);
                border-color: var(--accent);
            }
            .rail-avatar {
                width: 36px;
                height: 36px;
                border-radius: 50%;
                display: grid;
                place-items: center;
                color: var(--text-primary);
                background: color-mix(in srgb, var(--mailbox-color) 24%, var(--bg-surface));
                font-size: 0.7rem;
                font-weight: 700;
                letter-spacing: 0.02em;
            }
            .rail-btn[aria-pressed="true"] .rail-avatar {
                box-shadow: var(--focus-ring);
            }
            .rail-role-mark {
                position: absolute;
                right: 4px;
                bottom: 4px;
                width: 10px;
                height: 10px;
                border-radius: 50%;
                background: var(--accent);
                border: 2px solid var(--bg-surface);
            }
        `,
    ];

    private _mailSelect: SelectController<MailState>;

    constructor() {
        super();
        this.surface = 'mail';
        this.showSettings = false;
        this._mailSelect = this.select((s) => s.mail);
    }

    _selectMailbox(mailboxBindingId: unknown): void {
        if (typeof mailboxBindingId !== 'string' || mailboxBindingId.length === 0) {
            throw new Error('platform-mail-calendar-rail: mailbox_binding_id required');
        }
        this.dispatch(MAIL_EVENTS.MAILBOX_SELECT, { mailbox_binding_id: mailboxBindingId });
    }

    _switchSurface(nextSurface: string): void {
        if (nextSurface !== 'mail' && nextSurface !== 'calendar') {
            throw new Error(`platform-mail-calendar-rail: unknown surface=${nextSurface}`);
        }
        if (nextSurface === this.surface) {
            return;
        }
        const nextKind = nextSurface === 'mail' ? 'platform.mail' : 'platform.calendar';
        // Мгновенная замена пары поверхностей — без close/open exit+enter (мерцание).
        this.openModal(nextKind, {}, {
            replaceKinds: ['platform.mail', 'platform.calendar'],
            skipEnterMotion: true,
        });
    }

    _onSettingsClick(): void {
        this.dispatchEvent(new CustomEvent('settings-click', { bubbles: true, composed: true }));
    }

    _avatarColor(binding: MailBindingRecord): string {
        const key = typeof binding.calendar_color === 'string' && binding.calendar_color.trim()
            ? binding.calendar_color.trim()
            : 'default';
        return resolvePaletteColor(key);
    }

    override connectedCallback(): void {
        super.connectedCallback();
        this.setAttribute('role', 'navigation');
        this.setAttribute('aria-label', this.t('title'));
    }

    override render(): TemplateResult {
        const mail: MailState | undefined = this._mailSelect.value;
        const bindings = Array.isArray(mail?.bindings) ? mail.bindings : [];
        return html`
            ${repeat(bindings, (binding) => binding.mailbox_binding_id, (binding: MailBindingRecord) => {
                const initials = initialsFromName(typeof binding.local_part === 'string' ? binding.local_part : '');
                const active = binding.mailbox_binding_id === mail?.activeMailboxBindingId;
                const bg = this._avatarColor(binding);
                const isRole = binding.kind === 'role';
                const title = isRole
                    ? `${binding.email_address} (${this.t('binding_kind_role')})`
                    : binding.email_address;
                return html`
                    <button
                        class="rail-btn surface-action"
                        aria-label=${title}
                        aria-pressed=${String(active)}
                        type="button"
                        title=${title}
                        @click=${() => this._selectMailbox(binding.mailbox_binding_id)}
                    >
                        <span class="rail-avatar" style="--mailbox-color: ${bg};">${initials}</span>
                        ${isRole ? html`<span class="rail-role-mark" aria-hidden="true"></span>` : nothing}
                    </button>
                `;
            })}
            <div class="rail-switch">
                <button
                    class="rail-btn surface-action"
                    aria-current=${this.surface === 'mail' ? 'page' : nothing}
                    type="button"
                    title=${this.t('rail_mail')}
                    aria-label=${this.t('rail_mail')}
                    @click=${() => this._switchSurface('mail')}
                >
                    <platform-icon name="mail" size="18"></platform-icon>
                </button>
                <button
                    class="rail-btn surface-action"
                    aria-current=${this.surface === 'calendar' ? 'page' : nothing}
                    type="button"
                    title=${this.t('rail_calendar')}
                    aria-label=${this.t('rail_calendar')}
                    @click=${() => this._switchSurface('calendar')}
                >
                    <platform-icon name="calendar" size="18"></platform-icon>
                </button>
            </div>
            ${this.showSettings
                ? html`
                    <button
                        class="rail-btn surface-action"
                        type="button"
                        title=${this.t('settings')}
                        @click=${() => this._onSettingsClick()}
                    >
                        <platform-icon name="settings" size="18"></platform-icon>
                    </button>
                `
                : nothing}
            <div class="rail-spacer"></div>
        `;
    }
}

customElements.define('platform-mail-calendar-rail', PlatformMailCalendarRail);
