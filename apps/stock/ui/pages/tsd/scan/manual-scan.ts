import { html, nothing } from 'lit';
import { createRef, ref } from 'lit/directives/ref.js';
import '@platform/lib/components/platform-icon.js';

interface ManualScanOptions {
    label: string;
    onSubmit: (code: string) => void;
    submitLabel?: string;
    busy?: boolean;
    cameraLabel: string;
    onCamera: (() => void) | undefined;
}

export function renderManualScan(options: ManualScanOptions) {
    const field = createRef<HTMLInputElement>();
    function submit() {
        const input = field.value;
        if (!input || options.busy) return;
        const code = input.value.trim();
        input.value = '';
        options.onSubmit(code);
    }
    return html`
        <div class="manual" aria-busy=${Boolean(options.busy)}>
            <input ${ref(field)}
                class="manual-input" type="text" inputmode="text" data-canon="scanner"
                autocomplete="off" spellcheck="false" ?readonly=${options.busy}
                aria-label=${options.label} placeholder=${options.label}
                @keydown=${(event: KeyboardEvent) => {
                    if (event.key !== 'Enter' || event.isComposing || event.repeat) return;
                    event.preventDefault();
                    submit();
                }}
            >
            ${options.submitLabel ? html`
                <button class="manual-btn" type="button" aria-label=${options.submitLabel}
                    ?disabled=${options.busy} @click=${submit}>
                    <platform-icon name="qr-code" size="22"></platform-icon>
                </button>
            ` : nothing}
            ${options.onCamera ? html`
                <button class="manual-btn" type="button" aria-label=${options.cameraLabel}
                    ?disabled=${options.busy} @click=${options.onCamera}>
                    <platform-icon name="image" size="22"></platform-icon>
                </button>
            ` : nothing}
        </div>
    `;
}
