import { html, nothing } from 'lit';
import { ref, type Ref } from 'lit/directives/ref.js';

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
