import type { LinkedObject } from '../platform-element/index.js';
import { isPlainRecord } from '../events/payload.js';
import { buildServiceEntryUrl } from './build-service-entry-url.js';

export type ServiceObject =
    | { kind: 'networkle_entity' | 'stock_transfer' | 'stock_location' | 'sync_channel'; id: string }
    | { kind: 'flow_session'; id: string; flowId: string; branchId?: string | undefined };

export type ObjectDestination = LinkedObject | ServiceObject;
export type ServiceNavigator = (destination: ServiceObject) => boolean;

function validId(value: unknown): value is string {
    return typeof value === 'string' && value.trim().length > 0 && value === value.trim()
        && value !== '.' && value !== '..' && !/[\u0000-\u001f\u007f\ud800-\udfff]/u.test(value);
}

/** Only owner routes live here. Never navigate to a URL from a record. */
export function serviceObjectUrl(target: ServiceObject): string {
    if (!validId(target.id)) throw new TypeError('Invalid object id');
    const id = encodeURIComponent(target.id);
    switch (target.kind) {
        case 'networkle_entity': return `${buildServiceEntryUrl('networkle')}/entities/${id}`;
        case 'stock_transfer': return `${buildServiceEntryUrl('stock')}/transfers/${id}`;
        case 'stock_location': return `${buildServiceEntryUrl('stock')}/locations/${id}`;
        case 'sync_channel': return `${buildServiceEntryUrl('sync')}/c/${id}`;
        case 'flow_session': {
            if (!validId(target.flowId) || (target.branchId !== undefined && !validId(target.branchId))) {
                throw new TypeError('Invalid flow or branch id');
            }
            const branch = target.branchId ? `/branch/${encodeURIComponent(target.branchId)}` : '';
            return `${buildServiceEntryUrl('flows')}/${encodeURIComponent(target.flowId)}${branch}/session/${id}`;
        }
    }
}

/** Adapt the wire link at the boundary. Channels have a route, individual messages do not. */
function workItemDestination(link: unknown): ObjectDestination | null {
    if (!isPlainRecord(link)) return null;
    switch (link.link_kind) {
        case 'networkle_entity':
            return validId(link.entity_id) ? { kind: link.link_kind, id: link.entity_id } : null;
        case 'stock_transfer':
            return validId(link.transfer_id) ? { kind: link.link_kind, id: link.transfer_id } : null;
        case 'stock_location':
            return validId(link.location_id) ? { kind: link.link_kind, id: link.location_id } : null;
        case 'sync_message':
            return validId(link.channel_id) ? { kind: 'sync_channel', id: link.channel_id } : null;
        case 'flow_session':
            if (!validId(link.flow_id) || !validId(link.session_id)) return null;
            if (link.branch_id != null && !validId(link.branch_id)) return null;
            return { kind: link.link_kind, id: link.session_id, flowId: link.flow_id, branchId: link.branch_id ?? undefined };
        case 'file':
            return validId(link.file_id) ? { kind: link.link_kind, id: link.file_id } : null;
        case 'work_item':
            return validId(link.work_item_id) ? { kind: link.link_kind, id: link.work_item_id } : null;
        default: return null;
    }
}

export function workItemDestinations(id: string, links: unknown, attachments: unknown[]): ObjectDestination[] {
    if (!Array.isArray(links)) return [];
    const seen = new Set([`work_item:${id}`]);
    for (const file of attachments) {
        if (isPlainRecord(file) && validId(file.file_id)) seen.add(`file:${file.file_id}`);
    }
    const result: ObjectDestination[] = [];
    for (const link of links) {
        const ref = workItemDestination(link);
        if (!ref) continue;
        const key = ref.kind === 'flow_session' ? JSON.stringify([ref.flowId, ref.branchId, ref.id]) : `${ref.kind}:${ref.id}`;
        if (seen.has(key)) continue;
        seen.add(key);
        result.push(ref);
    }
    return result;
}
