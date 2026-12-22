import { PlatformElement } from '../platform-element/index.js';
import { OverlayStack } from '../base/overlay-stack.js';
import { CoreEvents } from '../events/contract.js';
import { getModalTag } from '../utils/modal-registry.js';
import { mobileShell } from '../utils/mobile-shell.js';
import { observeModalLayers } from '../utils/modal-z-stack.js';

export class PlatformModalStack extends PlatformElement {
    constructor() {
        super();
        new OverlayStack(
            this,
            this.select(state => state.modals.stack),
            item => Object.assign(this.ownerDocument.createElement(getModalTag(item.kind)), {
                _modalId: item.id,
                _modalKind: item.kind,
            }),
            id => this.dispatch(CoreEvents.UI_MODAL_CLOSED, { id }),
        );
    }

    override createRenderRoot(): this {
        return this;
    }

    private stopObserving: (() => void) | undefined;

    override connectedCallback(): void {
        super.connectedCallback();
        const shell = mobileShell;
        if (shell?.modal) {
            this.stopObserving = observeModalLayers(this.ownerDocument, open => {
                void shell.modal?.({ open });
            });
        }
    }

    override disconnectedCallback(): void {
        super.disconnectedCallback();
        this.stopObserving?.();
        this.stopObserving = undefined;
    }
}

customElements.define('platform-modal-stack', PlatformModalStack);
