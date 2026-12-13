/**
 * WorktrackerPageHeader — unified page title + toolbar actions.
 */

import '@platform/lib/components/layout/page-header.js';
import { html, css } from 'lit';
import { PlatformElement } from '@platform/lib/platform-element/index.js';

export class WorktrackerPageHeader extends PlatformElement {
    declare title: string;
    declare showBreadcrumbs: boolean;
    declare breadcrumbLabel: string;

    static override properties = {
        title: { type: String },
        showBreadcrumbs: { type: Boolean, attribute: 'show-breadcrumbs' },
        breadcrumbLabel: { type: String, attribute: 'breadcrumb-label' },
    };

    static override styles = [
        PlatformElement.styles,
        css`
            :host { display: block; flex-shrink: 0; }
        `,
    ];

    constructor() {
        super();
        this.title = '';
        this.showBreadcrumbs = false;
        this.breadcrumbLabel = '';
    }

    override render() {
        const breadcrumb = typeof this.breadcrumbLabel === 'string' && this.breadcrumbLabel.length > 0
            ? this.breadcrumbLabel
            : this.title;
        return html`
            <page-header .title=${this.title} .breadcrumbLabel=${this.showBreadcrumbs ? breadcrumb : ''}>
                <slot name="actions" slot="actions"></slot>
            </page-header>
        `;
    }
}

customElements.define('worktracker-page-header', WorktrackerPageHeader);
