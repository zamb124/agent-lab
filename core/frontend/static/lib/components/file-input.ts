import { html, nothing } from 'lit';
import { createRef, ref, type Ref } from 'lit/directives/ref.js';
import './platform-button.js';
import './platform-icon.js';

interface FileInputOptions {
    onChange: (event: Event) => void;
    id?: string;
    dataRole?: string;
    accept?: string;
    capture?: 'user' | 'environment';
    multiple?: boolean;
    directory?: boolean;
    disabled?: boolean;
    inputRef?: Ref<HTMLInputElement>;
}

function prepareSelection(event: Event) {
    // A click on the picker must not reactivate its surrounding drop target.
    event.stopPropagation();
    if (event.currentTarget instanceof HTMLInputElement) event.currentTarget.value = '';
}

/** Hidden companion to a labelled trigger. Keep the input in the caller's shadow root. */
export function renderFileInput(options: FileInputOptions) {
    return html`<input
        type="file"
        hidden
        ${options.inputRef ? ref(options.inputRef) : nothing}
        id=${options.id ?? nothing}
        data-role=${options.dataRole ?? nothing}
        accept=${options.accept ?? nothing}
        capture=${options.capture ?? nothing}
        ?multiple=${options.multiple || options.directory}
        ?webkitdirectory=${options.directory}
        ?directory=${options.directory}
        ?disabled=${options.disabled}
        @click=${prepareSelection}
        @change=${options.onChange}
    />`;
}

/** A named trigger owns exactly one picker, even when a form has several file fields. */
export function renderFileButton(label: string, options: FileInputOptions) {
    const inputRef = options.inputRef ?? createRef<HTMLInputElement>();
    return html`
        <platform-button variant="secondary" density="compact"
            ?disabled=${options.disabled} @click=${() => inputRef.value?.click()}>
            <platform-icon name="paperclip" size="18" aria-hidden="true"></platform-icon>${label}
        </platform-button>
        ${renderFileInput({ ...options, inputRef })}
    `;
}
