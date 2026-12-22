import type { OfficeDocumentItem } from '@platform/lib/events/wire/office.gen.js';
import type { WikiPageSummary } from '@platform/lib/events/wire/wiki.gen.js';

const timestamp = '2026-01-01T00:00:00Z';

export function wikiSummary(id: string, title: string, icon = ''): WikiPageSummary {
    return {
        wiki_page_id: id, root_page_id: id, title, icon, parent_page_id: null, namespace: 'docs',
        last_edited_by_user_id: 'usr_1', updated_at: timestamp,
    };
}

export function officeDocument(file: Pick<OfficeDocumentItem, 'file_id' | 'catalog_id' | 'title'>
    & Partial<OfficeDocumentItem>): OfficeDocumentItem {
    return {
        file_category: 'document', file_size: 2048, created_at: timestamp, updated_at: timestamp,
        created_by_user_id: 'u1', created_by_display_name: 'Tester', created_by_avatar_url: null,
        file_availability: 'available', ...file,
    };
}
