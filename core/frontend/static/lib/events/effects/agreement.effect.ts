import { httpRequest } from '../http.js';
import { isPlainRecord } from '../payload.js';
import { FRONTEND_COMPANIES_API_PREFIX } from './companies.effect.js';

export interface AgreementCopy {
    id: string;
    time: string;
    kind: 'accepted' | 'joined' | 'order';
    text: string;
    action: string;
    name: string;
    sha256: string;
    download: string;
    pdf: string;
}

/** Never put personal documents or session fingerprints on the platform event bus. */
export async function loadAgreementPage(actor: string, offset: number, limit: number): Promise<AgreementCopy[]> {
    const data = await httpRequest({
        method: 'GET', url: `${FRONTEND_COMPANIES_API_PREFIX}/documents?offset=${offset}&limit=${limit}`,
    });
    if (!Array.isArray(data)) throw new Error('Invalid agreement page');
    return data.map((item: unknown) => {
        if (!isPlainRecord(item) || typeof item.record !== 'string' || typeof item.sha256 !== 'string') {
            throw new Error('Missing receipt');
        }
        const record: unknown = JSON.parse(item.record);
        if (!isPlainRecord(record) || !isPlainRecord(record.data) || record.actor !== actor
            || typeof record.id !== 'string' || typeof record.recorded_at !== 'string'
            || typeof record.subject !== 'string') {
            throw new Error('Mismatched receipt');
        }
        const original: unknown = typeof item.original === 'string' ? JSON.parse(item.original) : null;
        if (!isPlainRecord(original) || !isPlainRecord(original.data) || original.actor !== actor
            || original.subject !== record.subject || original.host !== record.host
            || typeof original.id !== 'string' || record.id !== (record.purpose === 'order' ? 'order:' : 'accepted:') + original.id) {
            throw new Error('Unrelated document');
        }
        const offer = original.data;
        const kind = record.purpose;
        if (kind !== 'order' && kind !== 'accepted' && kind !== 'joined') throw new Error('Invalid receipt type');
        const presentation = kind === 'order' ? record.data.terms : offer.presentation;
        const scope = isPlainRecord(offer.scope) ? offer.scope : null;
        const name = kind === 'order' ? record.data.transaction_id : kind === 'joined' ? scope?.name : scope?.workspace;
        const time = record.data.received_at;
        if (typeof time !== 'string' || !isPlainRecord(presentation) || typeof presentation.text !== 'string'
            || typeof presentation.action !== 'string' || typeof name !== 'string') {
            throw new Error('Incomplete agreement');
        }
        return {
            id: record.id, time, kind, name, sha256: item.sha256,
            pdf: `${FRONTEND_COMPANIES_API_PREFIX}/documents/pdf?receipt=${encodeURIComponent(record.id)}`,
            text: presentation.text, action: presentation.action, download: JSON.stringify(item, null, 2),
        };
    });
}
