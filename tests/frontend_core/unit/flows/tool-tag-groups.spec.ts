/**
 * @vitest-environment node
 */
import { describe, expect, it } from 'vitest';
import { buildToolTagGroups, tagsFromRegistryItem } from '../../../../apps/flows/ui/_helpers/flows-tool-tag-groups.js';

describe('flows-tool-tag-groups', () => {
    it('tagsFromRegistryItem filters non-strings', () => {
        expect(tagsFromRegistryItem({ tags: ['networkle', '', 1, 'worktracker'] })).toEqual(['networkle', 'worktracker']);
        expect(tagsFromRegistryItem({})).toEqual([]);
    });

    it('buildToolTagGroups puts dual-tagged tool into both groups', () => {
        const groups = buildToolTagGroups([
            { tool_id: 'a', title: 'A', tags: ['networkle', 'worktracker'], description: 'one' },
            { tool_id: 'b', title: 'B', tags: ['networkle'], description: 'two' },
        ], {
            descriptionsByTag: {
                networkle: { description_ru: 'NETWORKLE группа', description_en: 'NETWORKLE group' },
            },
            locale: 'ru',
        });
        expect(groups.map((g) => g.tag)).toEqual(['networkle', 'worktracker']);
        const networkle = groups.find((g) => g.tag === 'networkle');
        expect(networkle?.description).toBe('NETWORKLE группа');
        expect(networkle?.tools.map((t: { tool_id: string }) => t.tool_id)).toEqual(['a', 'b']);
        const worktracker = groups.find((g) => g.tag === 'worktracker');
        expect(worktracker?.tools.map((t: { tool_id: string }) => t.tool_id)).toEqual(['a']);
    });

    it('buildToolTagGroups filters by search', () => {
        const groups = buildToolTagGroups([
            { tool_id: 'calculator', title: 'Calc', tags: ['misc'], description: 'expr' },
            { tool_id: 'networkle_get', title: 'Get entity', tags: ['networkle'], description: 'entity' },
        ], { search: 'calc' });
        expect(groups).toHaveLength(1);
        expect(groups[0]?.tag).toBe('misc');
    });
});
