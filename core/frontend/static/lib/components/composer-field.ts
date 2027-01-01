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

/** Mark the first visible, writable composer of a loaded conversation once per document. */
export function installComposerReadiness(host: LitElement, ready: () => boolean): void {
    const name = 'linnex.composer';
    let observed: HTMLTextAreaElement | null = null;
    let observer: IntersectionObserver | null = null;
    let measured = false;
    function disconnect() {
        observer?.disconnect();
        observer = null;
        observed = null;
    }
    host.addController({
        hostDisconnected: disconnect,
        hostUpdated() {
            if (measured || !host.isConnected) return;
            const field = ready() ? host.renderRoot.querySelector<HTMLTextAreaElement>(fieldSelector + ':read-write') : null;
            if (observed === field) return;
            disconnect();
            if (!field) return;
            if (performance.getEntriesByName(name, 'mark').length) {
                measured = true;
                return;
            }
            observed = field;
            observer = new IntersectionObserver(entries => {
                if (field !== observed || !entries.some(entry => entry.intersectionRatio > 0)) return;
                if (!field.isConnected || !field.matches(':read-write')
                    || !field.checkVisibility({ visibilityProperty: true, opacityProperty: true })) return;
                if (!performance.getEntriesByName(name, 'mark').length) performance.mark(name);
                measured = true;
                disconnect();
            });
            observer.observe(field);
        },
    });
}
