import { PlatformElement } from '../platform-element/index.js';
import { OverlayStack } from '../base/overlay-stack.js';
import { CoreEvents } from '../events/contract.js';
import { getBottomSheetTag } from '../utils/bottom-sheet-registry.js';

export class PlatformBottomSheetStack extends PlatformElement {
    constructor() {
        super();
        new OverlayStack(
            this,
            this.select(state => state.bottomSheets.stack),
            item => Object.assign(this.ownerDocument.createElement(getBottomSheetTag(item.kind)), {
                _sheetId: item.id,
                _sheetKind: item.kind,
            }),
            id => this.dispatch(CoreEvents.UI_BOTTOM_SHEET_CLOSED, { id }),
        );
    }

    override createRenderRoot(): this {
        return this;
    }
}

customElements.define('platform-bottom-sheet-stack', PlatformBottomSheetStack);
