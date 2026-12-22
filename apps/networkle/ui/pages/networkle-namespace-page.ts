/**
 * Страница NETWORKLE с реактивным срезом пространства для API (`null` = все пространства).
 */

import { PlatformPage } from '@platform/lib/base/PlatformPage.js';
import { selectNetworkleApiNamespace } from '../_helpers/networkle-namespace-select.js';
import type {
} from '@platform/lib/base/use-resource.js';
import type { SelectController } from '@platform/lib/events/select-controller.js';

export class NetworkleNamespacePage extends PlatformPage {
    protected _networkleNamespaceSel: SelectController<string | null>;

    constructor() {
        super();
        this._networkleNamespaceSel = this.select(selectNetworkleApiNamespace);
    }
}
