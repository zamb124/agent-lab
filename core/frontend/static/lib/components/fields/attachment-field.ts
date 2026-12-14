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

/** Keep the picker in the owner's shadow root, next to the field that owns it. */
export function renderAttachmentField(options: AttachmentFieldOptions) {
    const inputRef = createRef<HTMLInputElement>();
    const empty = options.files.length === 0;
    return html`
        <platform-field-shell editable .label=${options.label} .hint=${options.hint}>
            ${empty ? nothing : html`<div class="field-pill-file-refs-body">
                ${options.files.map((file, index) => {
                    if (!isPlatformFileRef(file)) throw new Error('Attachment field requires a platform file reference');
                    const name = file.original_name;
                    const size = formatFileSize(file.file_size);
                    return html`<div class="field-pill-file-ref-row">
                        <button class="field-pill-file-ref-open" type="button"
                            title=${name} @click=${() => options.onOpen(file)}>
                            <platform-icon file-icon name=${resolveFileIconKey(name, file.content_type)}
                                size="18" aria-hidden="true"></platform-icon>
                            <span class="field-pill-file-ref-name">${name}</span>
                            ${size ? html`<span class="field-pill-file-ref-meta">${size}</span>` : nothing}
                        </button>
                        <platform-button variant="ghost" icon-only density="dense"
                            aria-label=${options.removeLabel + ' · ' + name}
                            ?disabled=${options.busy} @click=${() => options.onRemove(index)}>
                            <platform-icon name="x" size="16" aria-hidden="true"></platform-icon>
                        </platform-button>
                    </div>`;
                })}
            </div>`}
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
