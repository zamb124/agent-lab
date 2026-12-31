import { html } from 'lit';
import '@platform/lib/components/fields/platform-field.js';
import '@platform/lib/components/platform-icon.js';
import type { OpControllerOf } from '@platform/lib/base/use-resource.js';
import type { PlatformElement } from '@platform/lib/platform-element/index.js';
import type { codeAnalyzeOp } from '../../events/resources/code.resource.js';

/** One snapshot per picker. Search is local, even when the editor has many functions. */
export class CodeEntrypoint {
    private readonly host: PlatformElement;
    private op?: OpControllerOf<typeof codeAnalyzeOp>;
    private snapshot: { language: string; code: string; names?: string[] | null } | undefined;
    private query = '';

    constructor(host: PlatformElement) {
        this.host = host;
        host.addController(this);
    }

    hostDisconnected() {
        this.reset();
    }

    private reset() {
        this.snapshot = undefined;
        this.query = '';
    }

    private async search(language: string, code: string, query: string) {
        this.query = query.trim();
        this.host.requestUpdate();
        if (this.snapshot && (this.snapshot.names !== null || query)) return;
        const current = { language, code };
        this.snapshot = current;
        this.op ??= this.host.useOp('flows/code_analyze');
        const result = await this.op.run({ language, code });
        if (this.snapshot !== current) return;
        this.snapshot.names = result?.entrypoints ?? null;
        this.host.requestUpdate();
    }

    render(language: string, code: string, value: string, update: (name: string) => void, inline = false) {
        if (this.snapshot && (this.snapshot.language !== language || this.snapshot.code !== code)) {
            this.reset();
        }
        const label = this.host.t('code_workbench.entrypoint');
        const names = this.snapshot?.names;
        const values = (names ?? []).map(name => ({ value: name, label: name }));
        const auto = this.host.t('code_workbench.entrypoint_auto');
        if (values.length < 2) values.unshift({ value: '', label: auto });
        // Unfinished syntax or a temporarily unavailable sandbox must not lock a draft.
        const manual = !names?.length && /^[\p{ID_Start}_$][\p{ID_Continue}$]*$/u.test(this.query);
        const options = manual ? [...values, {
            value: this.query, label: this.query,
            badge: { label: this.host.t('code_workbench.entrypoint_manual'), tone: 'neutral', hint: label },
        }] : values;
        return html`
            <platform-field
                class="entrypoint"
                mode="edit"
                type="enum"
                pill-density="compact"
                aria-label=${label}
                .label=${inline ? '' : label}
                .placeholder=${this.host.t('code_workbench.entrypoint_search')}
                ?toolbar=${inline}
                .config=${{ remote: true, loading: !!this.snapshot && names === undefined, values: options, allowBlank: false }}
                .value=${value}
                @enum-search=${(event: CustomEvent<{ query: string }>) => {
                    event.stopPropagation();
                    void this.search(language, code, event.detail.query);
                }}
                @change=${(event: CustomEvent<{ value: string | null }>) => {
                    event.stopPropagation();
                    update(event.detail.value?.trim() || '');
                }}
            >
                <platform-icon slot="prefix" name="function" size="18" aria-hidden="true"
                    title=${this.host.t('code_workbench.entrypoint_hint')}></platform-icon>
            </platform-field>
        `;
    }
}
