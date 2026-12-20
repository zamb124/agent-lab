import { html, nothing } from 'lit';
import { isPlainRecord } from '../events/payload.js';
import type { PlatformElement } from '../platform-element/index.js';
import './platform-segmented-control.js';

/** One choice per open file, shared by the full-page and floating viewer. */
export class DocumentViewMode {
    private fileId = '';
    private mode: '' | 'preview' | 'source' = '';

    constructor(private readonly host: PlatformElement) {}

    get value() { return this.mode; }

    sync(fileId: string, config: Record<string, unknown> | null): boolean {
        const changed = this.fileId !== fileId;
        this.fileId = fileId;
        const text = config?.handler === 'text' && isPlainRecord(config.text) ? config.text : null;
        if (!text || (text.presentation !== 'html' && text.presentation !== 'markdown')) {
            this.mode = '';
        } else if (changed || !this.mode) {
            this.mode = text.default_view_mode === 'preview' ? 'preview' : 'source';
        }
        return changed;
    }

    render({ disabled = false, fullWidth = false }: { disabled?: boolean; fullWidth?: boolean } = {}) {
        if (!this.mode) return nothing;
        return html`
            <platform-segmented-control density="dense" ?full-width=${fullWidth}
                aria-label=${this.host.t('file_viewer.view_mode_group', null, 'platform')}
                .value=${this.mode}
                .items=${[
                    { value: 'preview', label: this.host.t('file_viewer.view_preview', null, 'platform'), disabled },
                    { value: 'source', label: this.host.t('file_viewer.view_raw', null, 'platform'), disabled },
                ]}
                @change=${this.choose}
            ></platform-segmented-control>
        `;
    }

    private readonly choose = (event: CustomEvent<{ value: unknown }>) => {
        const mode = event.detail.value;
        if (mode !== 'preview' && mode !== 'source') throw new Error('Invalid document view mode');
        this.mode = mode;
        this.host.requestUpdate();
    };
}
