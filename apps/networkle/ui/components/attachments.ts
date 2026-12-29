import type { OpController } from '@platform/lib/base/use-resource.js';
import { css, html, nothing } from 'lit';
import { createRef } from 'lit/directives/ref.js';
import type { PlatformElement } from '@platform/lib/platform-element/index.js';
import { renderAttachmentRows } from '@platform/lib/components/fields/attachment-field.js';
import { renderFileInput } from '@platform/lib/components/file-input.js';
import { isPlainRecord } from '@platform/lib/events/payload.js';

export const attachmentStyles = css`
    .networkle-files {
        display: grid;
        flex: none;
        max-block-size: 11rem;
        overflow: auto;
        min-width: 0;
        border-block: 1px solid var(--border-default);
        padding-block: var(--space-1);
    }
    .networkle-files .field-pill-file-ref-open {
        min-height: 48px;
        gap: var(--space-2);
        padding-inline: var(--space-2);
    }
    .networkle-files .field-pill-file-ref-open:hover { background: var(--glass-tint-medium); }
    .networkle-files .field-pill-file-ref-meta {
        max-width: 40%;
        overflow: hidden;
        text-overflow: ellipsis;
    }
    .networkle-files .field-pill-file-ref-row { justify-content: space-between; }
    .networkle-files .field-pill-file-ref-row > platform-button { flex: none; }
`;

export interface NetworkleFile {
    id: string;
    name: string;
    size?: number;
    contentType: string;
    url: string;
    status?: string;
}

export function networkleFiles(items: unknown): NetworkleFile[] {
    if (!Array.isArray(items)) return [];
    return items.map((item: unknown) => {
        if (!isPlainRecord(item)) throw new TypeError('Expected a Networkle attachment');
        const meta = isPlainRecord(item.metadata) ? item.metadata : {};
        const id = typeof item.document_id === 'string' ? item.document_id : '';
        const url = typeof item.download_url === 'string' && item.download_url
            ? item.download_url : typeof item.url === 'string' ? item.url : '';
        const size = [item.size_bytes, meta.size_bytes, meta.file_size].find(v => typeof v === 'number');
        return {
            id, url,
            name: typeof item.filename === 'string' && item.filename ? item.filename : id,
            ...(typeof size === 'number' ? { size } : {}),
            contentType: typeof item.content_type === 'string' ? item.content_type
                : typeof meta.content_type === 'string' ? meta.content_type : '',
            status: typeof item.status === 'string' && item.status !== 'ready' ? item.status : '',
        };
    });
}

export function isMissingFile(file: NetworkleFile): boolean {
    return file.status === 'missing' || file.status === 'deleted';
}

/** The successful DELETE has no response body. Its operation error distinguishes a rejection. */
export async function detachFile(op: OpController, entityId: string, attachmentId: string): Promise<boolean> {
    const pending = op.run({ entity_id: entityId, attachment_id: attachmentId });
    const requestId = op.lastRequestId;
    await pending;
    return op.lastRequestId === requestId && op.error === null;
}

export function renderFiles(host: PlatformElement, files: readonly NetworkleFile[], source: string,
    busy: boolean, remove: (id: string) => void) {
    if (!files.length) return nothing;
    const rows = files.map(file => {
        const missing = isMissingFile(file);
        const failed = file.status === 'failed';
        const name = missing ? host.t('entity_modal.file_unavailable') : file.name;
        const status = failed ? host.t('toast.attachment.upload_failed')
            : file.status === 'uploading' ? host.t('entity_modal.attachment_uploading') : '';
        return {
            name, status, contentType: file.contentType,
            ...(!missing && file.size !== undefined ? { size: file.size } : {}),
            unavailable: missing || failed || (!file.id && !file.url),
            open: () => {
                if (file.id) {
                    host.openFile({
                        file_id: file.id, original_name: file.name, file_size: file.size,
                        content_type: file.contentType, url: file.url,
                    }, { source });
                } else if (file.url) {
                    window.open(file.url, '_blank', 'noopener');
                }
            },
            ...(missing ? { removeText: host.t('note_view.unlink_missing') } : {}),
            ...(file.id ? { remove: () => remove(file.id) } : {}),
        };
    });
    return html`<section class="networkle-files" aria-label=${host.t('entity_modal.section_attachments')}>
        ${renderAttachmentRows(rows, host.t('note_view.attachment_remove'), busy)}
    </section>`;
}

export function renderAttachButton(host: PlatformElement, uploading: boolean, onFiles: (files: File[]) => void, disabled = false) {
    const inputRef = createRef<HTMLInputElement>();
    const busy = uploading || disabled;
    const label = host.t(uploading ? 'entity_modal.attachment_uploading' : 'note_edit.attachment_add');
    return html`
        <platform-button variant="ghost" icon-only density="touch" class="attach-files"
            aria-label=${label} title=${label} ?loading=${uploading} ?disabled=${busy}
            @click=${() => inputRef.value?.click()}>
            <platform-icon name="paperclip" size="20"></platform-icon>
        </platform-button>
        ${renderFileInput({ inputRef, multiple: true, disabled: busy, onChange: event => {
            const input = event.currentTarget;
            if (!(input instanceof HTMLInputElement) || !input.files?.length) return;
            const files = Array.from(input.files);
            input.value = '';
            onFiles(files);
        } })}
    `;
}

export async function uploadEntityFiles(op: OpController, id: string, type: string, title: unknown, files: File[]) {
    let changed = false;
    let queued = false;
    for (const file of files) {
        const result = await op.run({
            entity_id: id, entity_type: type,
            entity_title: typeof title === 'string' && title ? title : id, file,
        });
        if (result === null) continue;
        changed = true;
        if (isPlainRecord(result) && result.markdown_format_queued === true) queued = true;
    }
    return { changed, queued };
}
