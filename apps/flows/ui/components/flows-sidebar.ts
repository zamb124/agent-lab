/**
 * FlowsSidebar — оболочка `platform-service-sidebar`; каталог flow’ов —
 * единый компонент `<flows-catalog-list>` (тот же, что на мобильной главной /flows).
 */

import type { SelectController } from '@platform/lib/events/select-controller.js';
import { html, css, nothing } from 'lit';
import { PlatformServiceNavigation } from '@platform/lib/components/layout/platform-service-navigation.js';
import '@platform/lib/components/platform-button.js';
import '@platform/lib/components/platform-icon.js';
import './flows-catalog-list.js';
import { isPlainObject } from '../_helpers/flows-resolvers.js';
import { AGENT_SKILL_ICON } from '../_helpers/agent-skill-map.js';
import type {CSSResultGroup, TemplateResult} from 'lit';

export class FlowsSidebar extends PlatformServiceNavigation {
    static override styles: CSSResultGroup = [
        PlatformServiceNavigation.styles,
        css`
            :host { flex-shrink: 0; }
            flows-catalog-list {
                flex: 1;
                min-height: 0;
            }
            .home-nav-row {
                display: flex;
                flex-direction: row;
                align-items: stretch;
                gap: var(--space-1);
                width: calc(100% - var(--space-4));
                margin: var(--space-2) var(--space-2) var(--space-3);
                box-sizing: border-box;
            }
            .home-nav {
                flex: 1;
                min-width: 0;
                margin: 0;
            }
            .home-nav-skills platform-icon {
                color: var(--accent);
            }
            platform-service-sidebar[collapsed] .home-nav-row {
                flex-direction: column;
                align-items: center;
                width: auto;
                margin-inline: auto;
            }
            platform-service-sidebar[collapsed] .home-nav {
                flex: 0 0 auto;
                width: auto;
            }
        `,
    ];
    private _routeKeySel: SelectController<string>;

    constructor() {
        super();
        this._routeKeySel = this.select((s) => {
            const r = isPlainObject(s.router) && typeof s.router.routeKey === 'string' ? s.router.routeKey : '';
            return r;
        });
    }

    _openHome() {
        this.navigate('list', {});
    }

    override render(): TemplateResult {
        const routeKey = this._routeKeySel.value;

        return this.renderServiceSidebar(
            '/static/core/assets/service_logos/agents_logo.svg',
            'Flows',
            html`
                <div class="home-nav-row">
                    <platform-button
                        class="home-nav"
                        variant=${routeKey === 'list' ? 'secondary' : 'ghost'}
                        density="compact"
                        ?icon-only=${this.collapsed}
                        aria-label=${this.t('flows_sidebar.home_title')}
                        @click=${this._openHome}
                    >
                        <platform-icon name="apps" size="18"></platform-icon>
                        ${this.collapsed ? nothing : html`<span class="home-nav-label">${this.t('flows_sidebar.home')}</span>`}
                    </platform-button>
                    <platform-button
                        class="home-nav home-nav-skills"
                        variant=${routeKey === 'agent_skills' ? 'secondary' : 'ghost'}
                        density="compact"
                        ?icon-only=${this.collapsed}
                        aria-label=${this.t('flows_sidebar.skills_title')}
                        @click=${() => this.navigate('agent_skills')}
                    >
                        <platform-icon name=${AGENT_SKILL_ICON} size="18"></platform-icon>
                        ${this.collapsed ? nothing : html`<span class="home-nav-label">${this.t('flows_sidebar.skills')}</span>`}
                    </platform-button>
                </div>
                <flows-catalog-list
                    mode="sidebar"
                    .collapsedSidebar=${this.collapsed}
                ></flows-catalog-list>
            `,
        );
    }
}

customElements.define('flows-sidebar', FlowsSidebar);
