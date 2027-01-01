/**
 * Контекстные инструменты Interface в единой chrome-bar: Undo/Redo, viewport,
 * предпросмотр холста и шаблоны.
 *
 * Publish, статус и Lara здесь не живут — они общие в ``flows-editor-header``.
 *
 * События: ``editor-undo``, ``editor-redo``, ``editor-viewport {viewport}``,
 * ``editor-preview {preview}``, ``editor-templates``.
 */

import { css, html } from 'lit';
import { PlatformElement } from '@platform/lib/platform-element/index.js';
import '@platform/lib/components/platform-button.js';
import '@platform/lib/components/platform-icon.js';
import '@platform/lib/components/platform-segmented-control.js';
import type {CSSResultGroup, PropertyDeclarations, TemplateResult} from 'lit';

export class FlowsInterfaceToolbar extends PlatformElement {
    static i18nNamespace = 'flows';

    static override properties: PropertyDeclarations = {
        canUndo: { type: Boolean },
        canRedo: { type: Boolean },
        viewport: { type: String },
        preview: { type: Boolean },
        saving: { type: Boolean },
        needsSave: { type: Boolean },
    }
    declare canUndo: boolean;
    declare canRedo: boolean;
    declare viewport: string;
    declare preview: boolean;
    declare saving: boolean;
    declare needsSave: boolean;

    static override styles: CSSResultGroup = [PlatformElement.styles, css`
        :host {
            display: inline-flex;
            align-items: center;
            gap: var(--space-2);
            min-width: 0;
            padding: 0;
            background: transparent;
            border: none;
        }
        .group { display: inline-flex; align-items: center; gap: var(--space-1); }
        @container workspace-tools (max-width: 767px) {
            :host { flex-wrap: wrap; gap: var(--space-1); }
            .preview-label { display: none; }
        }
    `];

    constructor() {
        super();
        this.canUndo = false;
        this.canRedo = false;
        this.viewport = 'desktop';
        this.preview = false;
        this.needsSave = false;
        this.saving = false;
    }

    _viewportItems() {
        return [
            { value: 'desktop', icon: 'monitor', title: this.t('interface_editor.viewport_desktop') },
            { value: 'tablet', icon: 'tablet', title: this.t('interface_editor.viewport_tablet') },
            { value: 'mobile', icon: 'smartphone', title: this.t('interface_editor.viewport_mobile') },
        ];
    }

    override render(): TemplateResult {
        const previewLabel = this.preview
            ? this.t('interface_editor.back_to_editing')
            : this.needsSave ? this.t('interface_editor.save_preview') : this.t('interface_editor.preview');
        return html`
            <div class="group">
                <platform-button variant="ghost" icon-only toolbar density="compact" aria-label=${this.t('interface_editor.undo')} title="⌘Z" ?disabled=${!this.canUndo} @click=${() => this.emit('editor-undo')}><platform-icon name="undo" size="18"></platform-icon></platform-button>
                <platform-button variant="ghost" icon-only toolbar density="compact" aria-label=${this.t('interface_editor.redo')} title="⇧⌘Z" ?disabled=${!this.canRedo} @click=${() => this.emit('editor-redo')}><platform-icon name="redo" size="18"></platform-icon></platform-button>
            </div>
            <platform-segmented-control toolbar density="compact" icon-only .value=${this.viewport} .items=${this._viewportItems()} aria-label=${this.t('interface_editor.viewport')}
                @change=${(event: CustomEvent) => this.emit('editor-viewport', { viewport: event.detail.value })}></platform-segmented-control>
            <platform-button variant="ghost" toolbar density="compact" ?disabled=${this.saving} ?accent=${this.preview} aria-label=${previewLabel} title=${previewLabel} @click=${() => this.emit('editor-preview', { preview: !this.preview })}>
                <platform-icon name=${this.preview ? 'edit' : 'play'} size="18"></platform-icon><span class="preview-label">${previewLabel}</span>
            </platform-button>
            <platform-button variant="ghost" icon-only toolbar density="compact" aria-label=${this.t('interface_editor.templates')} title=${this.t('interface_editor.templates')} @click=${() => this.emit('editor-templates')}>
                <platform-icon name="layers" size="18"></platform-icon>
            </platform-button>
        `;
    }
}

if (!customElements.get('flows-interface-toolbar')) customElements.define('flows-interface-toolbar', FlowsInterfaceToolbar);
