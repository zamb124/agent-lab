import { html, nothing } from 'lit';
import { createRef } from 'lit/directives/ref.js';
import { resolveFileIconKey } from '../../utils/file-icons.js';
import { formatFileSize } from '../../utils/format-file-size.js';
import { isPlatformFileRef } from '../../utils/platform-file-upload.js';
import { renderFileInput } from '../file-input.js';
import '../platform-button.js';
import '../platform-icon.js';
import './platform-field-shell.js';

interface AttachmentFieldOptions {
    label: string;
    hint: string;
    attachLabel: string;
    removeLabel: string;
    files: readonly unknown[];
    busy: boolean;
    onChange: (event: Event) => void;
    onOpen: (file: Record<string, unknown>) => void;
    onRemove: (index: number) => void;
}

export interface AttachmentRow {
    name: string;
    contentType: string;
    size?: number;
    status?: string;
    unavailable?: boolean;
    open(): void;
    remove?: () => void;
    removeText?: string;
}

export function renderAttachmentRows(files: readonly AttachmentRow[], removeLabel: string, busy: boolean) {
    if (!files.length) return nothing;
    return html`<div class="field-pill-file-refs-body">
        ${files.map(file => {
            const size = file.size === undefined ? '' : formatFileSize(file.size);
            const meta = [size, file.status].filter(Boolean).join(' · ');
            return html`<div class="field-pill-file-ref-row">
                <button class="field-pill-file-ref-open" type="button" title=${file.name}
                    ?disabled=${file.unavailable} @click=${file.open}>
                    <platform-icon file-icon name=${resolveFileIconKey(file.name, file.contentType)}
                        size="18" aria-hidden="true"></platform-icon>
                    <span class="field-pill-file-ref-name">${file.name}</span>
                    ${meta ? html`<span class="field-pill-file-ref-meta">${meta}</span>` : nothing}
                </button>
                ${file.remove ? html`<platform-button variant="ghost" ?icon-only=${!file.removeText} density="dense"
                    aria-label=${(file.removeText || removeLabel) + ' · ' + file.name}
                    ?disabled=${busy} @click=${file.remove}>
                    ${file.removeText || html`<platform-icon name="x" size="16" aria-hidden="true"></platform-icon>`}
                </platform-button>` : nothing}
            </div>`;
        })}
    </div>`;
}

/** Keep the picker in the owner's shadow root, next to the field that owns it. */
export function renderAttachmentField(options: AttachmentFieldOptions) {
    const inputRef = createRef<HTMLInputElement>();
    const empty = options.files.length === 0;
    const rows = options.files.map((file, index) => {
        if (!isPlatformFileRef(file)) throw new Error('Attachment field requires a platform file reference');
        return {
            name: file.original_name, size: file.file_size, contentType: file.content_type,
            open: () => options.onOpen(file), remove: () => options.onRemove(index),
        };
    });
    return html`
        <platform-field-shell editable .label=${options.label} .hint=${options.hint}>
            ${renderAttachmentRows(rows, options.removeLabel, options.busy)}
            <platform-button class="field-pill-file-picker" slot=${empty ? nothing : 'suffix'}
                variant="ghost" density="compact" icon-only
                aria-label=${options.attachLabel} ?loading=${options.busy}
                @click=${() => inputRef.value?.click()}>
                <platform-icon name="paperclip" size="20" aria-hidden="true"></platform-icon>
            </platform-button>
        </platform-field-shell>
        ${renderFileInput({ inputRef, disabled: options.busy, onChange: options.onChange })}
    `;
}
