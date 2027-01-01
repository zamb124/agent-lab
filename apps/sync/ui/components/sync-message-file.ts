import { html, css, nothing } from 'lit';
import { syncFileScope } from '../_helpers/sync-file-access.js';
import { PlatformElement } from '@platform/lib/platform-element/index.js';
import { formatFileSize } from '@platform/lib/utils/format-file-size.js';
import { resolveFileIconKey } from '@platform/lib/utils/file-icons.js';
import { buildPlatformFileDownloadUrl } from '@platform/lib/utils/platform-files-url.js';
import '@platform/lib/components/platform-icon.js';

/** Shared file actions in the channel and the compact conversation inside a call. */
export class SyncMessageFile extends PlatformElement {
    static i18nNamespace = 'sync';
    static override properties = { file: {attribute: false}, channelId: {attribute: false} };
    declare channelId: string;
    declare file: Record<string, unknown> | null;

    static override styles = css`
        :host {
            display: flex;
            align-items: center;
            min-width: 0;
            max-width: 100%;
            border: 1px solid color-mix(in srgb, currentColor 20%, transparent);
            background: color-mix(in srgb, currentColor 5%, transparent);
            border-radius: var(--radius-lg);
            box-sizing: border-box;
        }
        button, a {
            display: flex;
            align-items: center;
            justify-content: center;
            gap: var(--space-2);
            border: 0;
            padding: var(--space-2);
            min-height: var(--control-height);
            box-sizing: border-box;
            background: transparent;
            cursor: pointer;
            font: inherit;
            color: inherit;
            text-decoration: none;
        }
        button { flex: 1; min-width: 0; border-radius: inherit; text-align: start; justify-content: flex-start; }
        a { flex: none; width: var(--control-height); border-radius: var(--radius-full); }
        button:hover, a:hover { background: color-mix(in srgb, currentColor 10%, transparent); }
        :focus-visible { outline: 2px solid currentColor; outline-offset: -2px; }
        platform-icon { flex-shrink: 0; }
        .meta { min-width: 0; }
        .name {
            display: block;
            overflow: hidden;
            white-space: nowrap;
            text-overflow: ellipsis;
            font-size: var(--text-sm);
            font-weight: var(--font-semibold);
        }
        small { font-size: var(--text-xs); }
    `;

    override render() {
        const file = this.file;
        if (!file || typeof file.file_id !== 'string' || !file.file_id) return nothing;
        const name = typeof file.original_name === 'string' && file.original_name
            ? file.original_name : this.t('bubble.file_fallback');
        const type = typeof file.content_type === 'string' ? file.content_type : '';
        const url = buildPlatformFileDownloadUrl(file.file_id);
        const download = this.t('bubble.download_title');
        return html`
            <button type="button" title=${name}
                @click=${() => this.openFile({...file, url}, {source: 'sync_message_file', accessScope: syncFileScope(this.channelId)})}>
                <platform-icon file-icon name=${resolveFileIconKey(name, type)} size="26"></platform-icon>
                <span class="meta">
                    <span class="name">${name}</span>
                    ${typeof file.file_size === 'number' ? html`<small>${formatFileSize(file.file_size)}</small>` : nothing}
                </span>
            </button>
            <a href=${url} download=${name} title=${download} aria-label=${download + ' ' + name}>
                <platform-icon name="download" size="18"></platform-icon>
            </a>
        `;
    }
}

customElements.define('sync-message-file', SyncMessageFile);
