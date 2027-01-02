import type { PlatformEvent } from './contract.js';
import { isPlatformEventType } from './payload.js';
import { getActivePlatformNamespaceName } from '../utils/platform-namespace.js';

export function changedOfficeEntry(event: PlatformEvent, company: unknown) {
    if (!isPlatformEventType(event, 'office/entry/changed')) return null;
    const {company_id, namespace, kind, entry_id} = event.payload;
    if (!company_id || company_id !== company || namespace !== getActivePlatformNamespaceName(company_id)
        || typeof entry_id !== 'string' || !entry_id || (kind !== 'document' && kind !== 'catalog')) return null;
    return event.payload;
}
