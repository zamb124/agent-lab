import { css, html, nothing, type TemplateResult } from 'lit';
import { createRef } from 'lit/directives/ref.js';
import { surfaceActionStyles } from '../styles/shared/button.styles.js';
import { renderFileInput } from './file-input.js';
import './platform-icon.js';

export const fileDropZoneStyles = [surfaceActionStyles, css`
    .file-drop-target {
        display: grid;
        border-radius: var(--radius-xl);
        grid-template-columns: minmax(0, 1fr);
        min-width: 0;
        gap: var(--space-4);
    }
    .drop-zone {
        box-sizing: border-box;
        min-width: 0;
        border-radius: inherit;
        display: flex;
        flex-direction: column;
        align-items: center;
        justify-content: center;
        gap: var(--space-2);
        padding: var(--space-5);
        border: 1px dashed var(--glass-border-strong);
        background: var(--glass-solid-subtle);
        box-shadow: var(--glass-inner-glow-subtle), var(--glass-shadow-subtle);
        font: inherit;
        font-weight: var(--font-semibold);
        color: var(--text-primary);
        overflow-wrap: anywhere;
        cursor: pointer;
        transition: var(--motion-transition-colors);
        --_surface-hover-border: var(--accent);
    }
    .drop-zone.with-actions {
        align-items: stretch;
        padding: var(--space-3);
        font-weight: inherit;
    }
    .drop-zone.compact {
        flex-direction: row;
        padding: var(--space-3);
        font-size: var(--text-sm);
    }
    .drop-zone:disabled { cursor: default; color: var(--text-secondary); }
    .drop-zone > platform-icon { flex: none; color: var(--accent); }
    .drop-hint { font-size: var(--text-sm); font-weight: var(--font-medium); color: var(--text-secondary); }
    .file-drop-target[data-drag] {
        outline: var(--focus-outline);
        outline-offset: -2px;
    }
    .file-drop-target[data-drag] > .drop-zone:is(:enabled, .with-actions) {
        background: var(--accent-subtle);
        border-color: var(--accent);
    }
`];

type Selection = { onFile: (file: File) => void; onMultiple: () => void } | { onFiles: (files: FileList) => void };

/** A single picker for toolbar, button, drop and optional paste. Transfers belong to the host. */
export class FileDropZone {
    private readonly input = createRef<HTMLInputElement>();
    private readonly folder = createRef<HTMLInputElement>();

    constructor(private readonly selection: Selection) {}

    readonly open = () => this.input.value?.click();
    readonly openFolder = () => this.folder.value?.click();

    private select(files: FileList) {
        const first = files.item(0);
        if (!first || this.input.value?.disabled !== false) return;
        if ('onFiles' in this.selection) this.selection.onFiles(files);
        else if (files.length > 1) this.selection.onMultiple();
        else this.selection.onFile(first);
    }

    readonly paste = (event: ClipboardEvent) => {
        const files = event.clipboardData?.files;
        if (!files?.length) return;
        event.preventDefault();
        event.stopPropagation();
        this.select(files);
    };

    renderInput(disabled: boolean, options: { accept?: string; directory?: boolean; dataRole?: string } = {}) {
        return renderFileInput({
            ...options,
            inputRef: options.directory ? this.folder : this.input,
            multiple: 'onFiles' in this.selection, disabled,
            onChange: event => {
                event.stopPropagation();
                if (event.currentTarget instanceof HTMLInputElement && event.currentTarget.files) {
                    this.select(event.currentTarget.files);
                }
            },
        });
    }

    renderTarget(content: TemplateResult) {
        return html`<div class="file-drop-target"
            @dragover=${(event: DragEvent) => {
                if (!event.dataTransfer?.types.includes('Files')) return;
                event.preventDefault();
                event.stopPropagation();
                const enabled = this.input.value?.disabled === false;
                event.dataTransfer.dropEffect = enabled ? 'copy' : 'none';
                if (event.currentTarget instanceof Element) event.currentTarget.toggleAttribute('data-drag', enabled);
            }}
            @dragleave=${(event: DragEvent) => {
                const target = event.currentTarget;
                if (!(target instanceof Element) || (event.relatedTarget instanceof Node && target.contains(event.relatedTarget))) return;
                target.removeAttribute('data-drag');
            }}
            @drop=${(event: DragEvent) => {
                if (event.currentTarget instanceof Element) event.currentTarget.removeAttribute('data-drag');
                const files = event.dataTransfer?.files;
                if (!files?.length) return;
                event.preventDefault();
                event.stopPropagation();
                this.select(files);
            }}
        >${content}</div>`;
    }

    renderButton(options: { label: string; hint?: string | undefined; disabled: boolean; compact?: boolean; queue?: TemplateResult }) {
        const { label, hint, disabled, compact, queue } = options;
        return this.renderTarget(html`
            <button type="button" class="drop-zone surface-action ${compact ? 'compact' : ''}"
                ?disabled=${disabled} @click=${this.open}>
                <platform-icon name="cloud" size=${compact ? 20 : 32}></platform-icon>
                ${label}
                ${hint ? html`<span class="drop-hint">${hint}</span>` : nothing}
            </button>
            ${queue ?? nothing}
        `);
    }
}
