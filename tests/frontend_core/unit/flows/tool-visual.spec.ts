import { describe, expect, it } from 'vitest';
import { toolRefLanguage } from '../../../../apps/flows/ui/_helpers/flows-tool-visual.js';

describe('flows tool visual helpers', () => {
    it('does not guess the language from a name, tags or inline source', () => {
        expect(toolRefLanguage({
            tool_id: 'search_python', tags: ['js'],
            node_type: 'code',
            code: 'async def run(args, state):\n    return {}',
        })).toBe('');
    });

    it('uses the declared language', () => {
        expect(toolRefLanguage({
            tool_id: 'ts_tool',
            language: 'typescript',
            code: 'async function run(args, state) { return {}; }',
        })).toBe('typescript');
    });
});
