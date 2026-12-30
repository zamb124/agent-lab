import type { LinkedObject } from '../platform-element/index.js';
import { isPlainRecord } from '../events/payload.js';
import { buildServiceEntryUrl } from './build-service-entry-url.js';
import { PLATFORM_SERVICES } from './platform-services-catalog.js';

/** Из исходного окна разрешено передавать только идентификатор из общего каталога. */
export function supportSource(serviceId: string | null | undefined) {
    return PLATFORM_SERVICES.find(service => service.id === serviceId && service.id !== 'sync');
}

const topics = [
    {id: 'upload', service: 'documents', nameKey: 'menu.support_upload'},
    {id: 'topup', service: 'frontend', nameKey: 'menu.support_topup'},
] as const;
export type SupportTopic = typeof topics[number]['id'];

export function supportTopic(service: string | undefined, id: string | null | undefined) {
    return topics.find(topic => topic.service === service && topic.id === id);
}

export function supportSearch(serviceId: string | null | undefined, personal = false, topicId?: string | null): string {
    const source = supportSource(serviceId);
    const query = new URLSearchParams();
    if (source) query.set('from', source.id);
    const topic = supportTopic(source?.id, topicId);
    if (topic) query.set('topic', topic.id);
    if (personal) query.set('private', '1');
    return query.size ? '?' + query.toString() : '';
}

export type ServiceObject =
    | { kind: 'networkle_entity' | 'stock_transfer' | 'stock_location'; id: string }
    | { kind: 'sync_channel'; id: string; messageId?: string }
    | { kind: 'flow_session'; id: string; flowId: string; branchId?: string | undefined };

export type ObjectDestination = LinkedObject | ServiceObject;
export type ServiceNavigator = (destination: ServiceObject) => boolean;

function validId(value: unknown): value is string {
    return typeof value === 'string' && value.trim().length > 0 && value === value.trim()
        && value !== '.' && value !== '..' && !/[\u0000-\u001f\u007f\ud800-\udfff]/u.test(value);
}

/** Only owner routes live here. Never navigate to a URL from a record. */
export function serviceObjectUrl(target: ServiceObject | {kind: 'work_queue'; id: string}): string {
    if (!validId(target.id)) throw new TypeError('Invalid object id');
    const id = encodeURIComponent(target.id);
    switch (target.kind) {
        case 'networkle_entity': return `${buildServiceEntryUrl('networkle')}/entities/${id}`;
        case 'stock_transfer': return `${buildServiceEntryUrl('stock')}/transfers/${id}`;
        case 'work_queue': return `${buildServiceEntryUrl('worktracker')}/queues/${id}`;
        case 'stock_location': return `${buildServiceEntryUrl('stock')}/locations/${id}`;
        case 'sync_channel': {
            if (target.messageId !== undefined && !validId(target.messageId)) throw new TypeError('Invalid message id');
            const query = target.messageId ? `?message=${encodeURIComponent(target.messageId)}` : '';
            return `${buildServiceEntryUrl('sync')}/c/${id}${query}`;
        }
        case 'flow_session': {
            if (!validId(target.flowId) || (target.branchId !== undefined && !validId(target.branchId))) {
                throw new TypeError('Invalid flow or branch id');
            }
            const branch = target.branchId ? `/branch/${encodeURIComponent(target.branchId)}` : '';
            return `${buildServiceEntryUrl('flows')}/${encodeURIComponent(target.flowId)}${branch}/session/${id}`;
        }
    }
}

/** Preserve the exact source address when adapting a work item link. */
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
            if (!validId(link.channel_id)) return null;
            if (link.message_id == null) return {kind: 'sync_channel', id: link.channel_id};
            return validId(link.message_id) ? {kind: 'sync_channel', id: link.channel_id, messageId: link.message_id} : null;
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
        const key = ref.kind === 'sync_channel' ? JSON.stringify([ref.kind, ref.id, ref.messageId])
            : ref.kind === 'flow_session' ? JSON.stringify([ref.flowId, ref.branchId, ref.id]) : `${ref.kind}:${ref.id}`;
        if (seen.has(key)) continue;
        seen.add(key);
        result.push(ref);
    }
    return result;
}
