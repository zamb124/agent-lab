import { css, type LitElement } from 'lit';

const fieldSelector = 'textarea[data-canon="composer"]';

export const composerFieldStyles = css`
    textarea[data-canon="composer"] {
        box-sizing: border-box;
        field-sizing: content;
        overflow-y: auto;
        resize: none;
    }
`;

/** Let CSS handle wrapping and min/max heights. Older engines measure only changed drafts. */
export function installComposerSizing(host: LitElement): void {
    if (CSS.supports('field-sizing', 'content')) return;
    let previous: HTMLTextAreaElement | null = null;
    let value = '';
    host.addController({
        hostUpdated() {
            const field = host.renderRoot.querySelector<HTMLTextAreaElement>(fieldSelector);
            if (!field || (field === previous && field.value === value)) return;
            previous = field;
            value = field.value;
            field.style.removeProperty('height');
            if (value) field.style.height = `${field.scrollHeight}px`;
        },
        hostDisconnected() {
            previous = null;
            value = '';
        },
    });
}
