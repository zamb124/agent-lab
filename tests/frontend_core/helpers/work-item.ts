/** Minimal event record shared by the resource and its board projection. */
export function workItem(id: string, title: string) {
    return {
        work_item_id: id,
        company_id: 'c-1',
        title,
        created_by: { kind: 'user', user_id: 'u-1' },
        created_at: '2026-01-01T00:00:00Z',
        updated_at: '2026-01-01T00:00:00Z',
    };
}
