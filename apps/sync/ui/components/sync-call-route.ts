/** The same local media state is shown on stage and in the minimized conversation. */
import { css, html } from 'lit';
import type { CSSResultGroup, PropertyDeclarations, TemplateResult } from 'lit';
import { keyed } from 'lit/directives/keyed.js';
import { PlatformElement } from '@platform/lib/platform-element/index.js';
import '@platform/lib/components/platform-help-hint.js';
import '@platform/lib/components/platform-icon.js';
import type { MediaRoute } from '../events/sync.types.js';

export class SyncCallRoute extends PlatformElement {
    static i18nNamespace = 'sync';
    static override properties: PropertyDeclarations = {route: {type: String}};
    declare route: MediaRoute;

    static override styles: CSSResultGroup = [PlatformElement.styles, css`
        :host { display: inline-flex; flex: none; }
        button {
            --route-color: var(--sync-call-text-subtle);
            display: inline-flex;
            align-items: center;
            justify-content: center;
            min-width: 44px;
            height: 44px;
            padding: 0;
            border: 0;
            border-radius: var(--radius-full);
            background: transparent;
            color: var(--route-color);
            cursor: help;
            touch-action: manipulation;
        }
        button[data-route="direct"] { --route-color: var(--call-speaker, color-mix(in srgb, var(--success) 62%, var(--sync-call-text))); }
        button[data-route="sfu"] { --route-color: color-mix(in srgb, var(--info) 52%, var(--sync-call-text)); }
        button[data-route="switching"], button[data-route="reconnecting"] {
            --route-color: color-mix(in srgb, var(--warning) 60%, var(--sync-call-text));
        }
        button:focus-visible { outline: 2px solid currentColor; outline-offset: 1px; }
        .badge {
            display: inline-flex;
            align-items: center;
            justify-content: center;
            gap: var(--space-1);
            min-width: 34px;
            height: 32px;
            box-sizing: border-box;
            border-radius: var(--radius-full);
            padding-inline: var(--space-2);
            background: linear-gradient(140deg, color-mix(in srgb, currentColor 16%, transparent),
                color-mix(in srgb, currentColor 6%, transparent)), var(--sync-call-panel);
            box-shadow: inset 0 0 0 1px color-mix(in srgb, currentColor 26%, transparent);
            font: var(--font-semibold) var(--text-xs)/1 var(--font-sans);
            letter-spacing: 0.045em;
            white-space: nowrap;
        }
        button:is(:hover, :focus-visible) .badge {
            box-shadow: inset 0 0 0 1px currentColor, 0 0 12px color-mix(in srgb, currentColor 16%, transparent);
        }
        .route-label { position: absolute; clip-path: inset(50%); width: 1px; height: 1px; overflow: hidden; }
        :host([compact]) .code { display: none; }
        @media (max-width: 359px) { .code { display: none; } }
        @media (prefers-reduced-motion: no-preference) {
            .badge { animation: route-in var(--motion-duration-enter) var(--motion-ease-decelerate); }
            button[data-route="switching"] platform-icon,
            button[data-route="connecting"] platform-icon,
            button[data-route="reconnecting"] platform-icon { animation: route-turn 2s linear infinite; }
        }
        @keyframes route-in { from { opacity: 0.55; transform: scale(0.9); } }
        @keyframes route-turn { to { transform: rotate(1turn); } }
    `];

    private description() {
        switch (this.route) {
            case 'direct': return {
                icon: 'link', code: 'P2P', label: this.t('call_overlay.route_direct'),
                detail: this.t('call_overlay.route_direct_help'),
            };
            case 'sfu': return {
                icon: 'server', code: 'SFU', label: this.t('call_overlay.route_sfu'),
                detail: this.t('call_overlay.route_sfu_help'),
            };
            case 'switching': return {
                icon: 'circular-connection', code: '', label: this.t('call_overlay.route_switching'),
                detail: this.t('call_overlay.route_switching_help'),
            };
            case 'reconnecting': return {
                icon: 'circular-connection', code: '', label: this.t('call_overlay.reconnecting'),
                detail: this.t('call_overlay.route_reconnecting_help'),
            };
            case 'waiting':
            case 'connecting': return {
                icon: 'circular-connection', code: '',
                label: this.route === 'waiting' ? this.t('call_overlay.route_waiting') : this.t('call_overlay.route_connecting'),
                detail: this.t('call_overlay.route_pending_help'),
            };
        }
    }

    override render(): TemplateResult {
        const {icon, code, label, detail} = this.description();
        const title = code ? `${label} · ${code}` : label;
        return html`
            <platform-help-hint placement="bottom" .summary=${title} .details=${detail}>
                <button type="button" data-route=${this.route} aria-label=${title} aria-description=${detail}>
                    ${keyed(this.route, html`<span class="badge" aria-hidden="true">
                        <platform-icon name=${icon} size="20"></platform-icon>
                        ${code ? html`<span class="code">${code}</span>` : ''}
                    </span>`)}
                </button>
            </platform-help-hint>
            <span class="route-label" role="status" aria-atomic="true">${label}</span>
        `;
    }
}

customElements.define('sync-call-route', SyncCallRoute);
