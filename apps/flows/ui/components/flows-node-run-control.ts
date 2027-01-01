/**
 * Кнопка «Запустить ноду» (play) и портальный пузырь со сводкой execute.
 */

import { html, css, nothing } from 'lit';
import { PlatformElement } from '@platform/lib/platform-element/index.js';
import '@platform/lib/components/platform-button.js';
import '@platform/lib/components/platform-icon.js';
import '@platform/lib/components/platform-spinner.js';
import '@platform/lib/components/platform-popover.js';
import { getTestRunRequestClientId } from '../_helpers/flows-test-run-gate.js';
import type {CSSResultGroup, PropertyDeclarations, PropertyValues, TemplateResult} from 'lit';

export class FlowsNodeRunControl extends PlatformElement {
    static i18nNamespace = 'flows';

    static override properties: PropertyDeclarations = {
        viewModel: { type: Object },
        busy: { type: Boolean },
        toolbar: { type: Boolean },
        /** Совпадает с flows-base-node-editor._testRunClientId — чей запрос, тот пузырь. */
        requestClientId: { type: String },
        _bubbleOpen: { state: true },
    }
    declare viewModel: Record<string, unknown> | null;
    declare busy: boolean;
    declare toolbar: boolean;
    declare requestClientId: string;
    declare _bubbleOpen: boolean;

    static override styles: CSSResultGroup = [
        PlatformElement.styles,
        css`
            :host { display: inline-flex; align-items: center; vertical-align: middle; }
            .root { display: inline-flex; align-items: center; }
            .flows-node-run-bubble {
                display: grid;
                grid-template-columns: auto minmax(0, 1fr);
                align-items: start;
                gap: var(--space-2);
                width: max-content;
                max-width: min(36rem, 100vw - var(--space-8));
                padding: var(--space-3);
                box-sizing: border-box;
                font-size: var(--text-sm);
                line-height: 1.45;
            }
            .summary { display: grid; min-width: 0; gap: var(--space-1); justify-items: start; }
            .summary ul { margin: 0; padding: 0; list-style: none; }
            .summary li { overflow-wrap: anywhere; white-space: pre-wrap; }
            .duration { font-size: var(--text-xs); color: var(--text-secondary); }
            .ok { color: var(--success); }
            .partial { color: var(--warning); }
            .error { color: var(--error); }
        `,
    ];

    constructor() {
        super();
        this.viewModel = null;
        this.busy = false;
        this.toolbar = false;
        this.requestClientId = '';
        this._bubbleOpen = false;
    }

    override willUpdate(changed: PropertyValues<this>): void {
        super.willUpdate(changed);
        if (!this.viewModel || this.busy) {
            this._bubbleOpen = false;
        } else if (changed.get('busy') === true) {
            this._bubbleOpen = !this.requestClientId || getTestRunRequestClientId() === this.requestClientId;
        }
    }

    private _renderResult(vm: Record<string, unknown>) {
        const success = vm.kind === 'ok';
        const icon = success ? 'check-circle' : vm.kind === 'partial' ? 'alert-triangle' : 'alert-circle';
        const lines = Array.isArray(vm.lines) ? vm.lines : [];
        const payload = vm.fullPayload;
        return html`
            <platform-popover trigger="manual" placement="bottom" role="status" open
                .anchor=${this.renderRoot.querySelector('platform-button')}
                @popover-dismiss=${() => { this._bubbleOpen = false; }}>
                <div class="flows-node-run-bubble">
                    <platform-icon class=${vm.kind} name=${icon}
                        size="18" aria-hidden="true"></platform-icon>
                    <div class="summary">
                        ${typeof vm.durationMs === 'number' ? html`
                            <span class="duration">${this.t('node_run.duration_ms', { ms: vm.durationMs })}</span>
                        ` : nothing}
                        <ul>${lines.length === 0 && success
                            ? html`<li>${this.t('node_run.empty_diff')}</li>`
                            : lines.map(line => html`<li>${line}</li>`)}</ul>
                        ${vm.canOpenFull && payload && typeof payload === 'object' ? html`
                            <platform-button variant="secondary" density="compact"
                                @click=${() => {
                                    this._bubbleOpen = false;
                                    this.emit('open-full', { value: payload });
                                }}>${this.t('node_run.open_full')}</platform-button>
                        ` : nothing}
                    </div>
                </div>
            </platform-popover>
        `;
    }

    _onPlay() {
        this.emit('run', {});
    }

    override render(): TemplateResult {
        const title = this.t('test_panel.action_run');
        return html`
            <div class="root" part="root">
                <platform-button
                    variant="primary"
                    icon-only
                    ?toolbar=${this.toolbar}
                    density=${this.toolbar ? 'compact' : 'dense'}
                    title=${title}
                    aria-label=${title}
                    ?disabled=${this.busy}
                    @click=${this._onPlay}
                >
                    ${this.busy
                        ? html`<platform-spinner size="sm" aria-hidden="true"></platform-spinner>`
                        : html`<platform-icon name="play" size="18"></platform-icon>`}
                </platform-button>
                ${this._bubbleOpen && this.viewModel ? this._renderResult(this.viewModel) : nothing}
            </div>
        `;
    }
}

customElements.define('flows-node-run-control', FlowsNodeRunControl);
