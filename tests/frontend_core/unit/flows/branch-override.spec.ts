import { describe, it, expect } from 'vitest';
import { buildBranchNodeOverride, executionBranchId } from '../../../../apps/flows/ui/_helpers/flows-resolvers.js';

describe('buildBranchNodeOverride', () => {
    it('возвращает только отличия от base (llm.model)', () => {
        const base = {
            node_type: 'llm_node',
            name: 'n1',
            config: { llm: { model: 'old', temperature: 0.2 } },
        };
        const eff = {
            node_type: 'llm_node',
            name: 'n1',
            config: { llm: { model: 'new', temperature: 0.2 } },
        };
        const o = buildBranchNodeOverride(base, eff);
        expect(o).toEqual({ config: { llm: { model: 'new' } } });
    });

    it('без base возвращает копию effective', () => {
        const eff = { type: 'x', config: { a: 1 } };
        expect(buildBranchNodeOverride(null, eff)).toEqual(eff);
    });
});

describe('executionBranchId', () => {
    it('запрашивает основную ветку по имени runtime и сохраняет имя выбранной ветки', () => {
        expect(executionBranchId('base')).toBe('default');
        expect(executionBranchId('')).toBe('default');
        expect(executionBranchId('default')).toBe('default');
        expect(executionBranchId('base_pricing')).toBe('base_pricing');
    });
});
