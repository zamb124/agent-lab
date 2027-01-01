/**
 * Secret policy selector — plain / secret_private / secret_shared cards.
 * Триумвират скоупов (scopes.mdc): shared = scope agent, private = scope user.
 */

import { responsiveColumns } from '../../styles/shared/grid.styles.js';
import { surfaceActionStyles } from '../../styles/shared/button.styles.js';
import { html, css } from 'lit';
import type { CSSResultGroup, PropertyDeclarations, TemplateResult } from 'lit';
import { PlatformElement } from '../../platform-element/index.js';

const POLICY_PLAIN = 'plain';
const POLICY_PRIVATE = 'secret_private';
const POLICY_SHARED = 'secret_shared';

function _policyFromFlags(secret: boolean, scope: string): string {
    if (!secret) {
        return POLICY_PLAIN;
    }
    if (scope === 'agent') {
        return POLICY_SHARED;
    }
    return POLICY_PRIVATE;
}

export class PlatformVariableSecretPolicy extends PlatformElement {
    static i18nNamespace = 'company_variables';

    static override properties: PropertyDeclarations = {
        secret: { type: Boolean },
        scope: { type: String },
        readonly: { type: Boolean, reflect: true },
        disabled: { type: Boolean, reflect: true },
    };

    declare secret: boolean;
    declare scope: string;
    declare readonly: boolean;
    declare disabled: boolean;

    static override styles: CSSResultGroup = [PlatformElement.styles, surfaceActionStyles, css`
        :host { display: block; }
        .cards {
            display: grid;
            ${responsiveColumns('auto-fit', 180)}
            gap: var(--space-3);
        }
        .card {
            display: flex;
            flex-direction: column;
            gap: var(--space-1);
            padding: var(--space-3);
            border: 1px solid var(--glass-border-subtle);
            border-radius: var(--radius-md);
            background: var(--glass-solid-medium);
            cursor: pointer;
            text-align: left;
            color: var(--text-secondary);
            --_surface-hover-border: var(--accent);
            --_surface-hover: var(--glass-tint-medium);
            transition: var(--motion-transition-colors);
        }
        .card[aria-pressed="true"] {
            --_surface-hover: var(--accent-subtle);
            border-color: var(--accent);
            background: var(--accent-subtle);
            color: var(--text-primary);
        }
        .card:disabled {
            opacity: 0.6;
            cursor: not-allowed;
        }
        .card-title {
            font-size: var(--text-sm);
            font-weight: var(--font-semibold);
        }
        .card-hint {
            font-size: var(--text-xs);
            line-height: 1.4;
        }
    `];

    constructor() {
        super();
        this.secret = false;
        this.scope = 'user';
        this.readonly = false;
        this.disabled = false;
    }

    _currentPolicy(): string {
        return _policyFromFlags(this.secret, this.scope);
    }

    _select(policy: string): void {
        if (this.readonly || this.disabled || policy === this._currentPolicy()) {
            return;
        }
        let secret = false;
        let scope = 'user';
        if (policy === POLICY_PRIVATE) {
            secret = true;
        } else if (policy === POLICY_SHARED) {
            secret = true;
            scope = 'agent';
        } else {
            // plain: company-visible конфигурация — единственный честный скоуп несекретной в этом UI
            scope = 'agent';
        }
        this.dispatchEvent(new CustomEvent('change', {
            bubbles: true,
            composed: true,
            detail: { secret, scope },
        }));
    }

    _renderCard(policy: string, titleKey: string, hintKey: string): TemplateResult {
        const active = this._currentPolicy() === policy;
        return html`
            <button
                type="button"
                class="card surface-action"
                aria-pressed=${String(active)}
                ?disabled=${this.readonly || this.disabled}
                @click=${() => this._select(policy)}
            >
                <span class="card-title">${this.t(`editor.${titleKey}`)}</span>
                <span class="card-hint">${this.t(`editor.${hintKey}`)}</span>
            </button>
        `;
    }

    override render(): TemplateResult {
        return html`
            <div class="cards">
                ${this._renderCard(POLICY_PLAIN, 'secret_policy_plain', 'secret_policy_plain_hint')}
                ${this._renderCard(POLICY_PRIVATE, 'secret_policy_private', 'secret_policy_private_hint')}
                ${this._renderCard(POLICY_SHARED, 'secret_policy_shared', 'secret_policy_shared_hint')}
            </div>
        `;
    }
}

customElements.define('platform-variable-secret-policy', PlatformVariableSecretPolicy);
