import { describe, it, expect } from 'vitest';
import {
    buildNodeRunChangeRows,
    buildNodeRunDiffPreviewLines,
    buildNodeRunHeadline,
    buildNodeRunPrimaryLine,
    buildNodeRunViewModel,
    classifyNodeRunValue,
    countNodeRunDiffChanges,
    findDiffEntryByPath,
    findNodeRunResult,
    formatCanvasValue,
    formatDiffPathLabel,
    getNodeRunResultPillHeight,
    isLatestNodeRun,
    nodeRunDiffHasPath,
    nodeRunResultExpandKey,
    nodeRunValueKindLabel,
    pickLatestNodeRunResult,
    resolveInspectValue,
    serializeNodeRunValue,
    truncateForCanvas,
} from '../../../../apps/flows/ui/_helpers/flows-node-run-result.js';

const MCP_STATUS_DIFF = Object.freeze({
    kind: 'ok',
    node_type: 'mcp',
    result_preview: '{"index":{"ok":true,"latency_ms":14770}}',
    primary_field: 'mcp_result',
    diff: Object.freeze([
        {
            path: 'variables.search_providers_status',
            value_before: null,
            value_after: {
                index: { ok: true, latency_ms: 14770 },
            },
            change_type: 'added',
        },
        {
            path: 'variables.query',
            value_before: 'old',
            value_after: 'new',
            change_type: 'changed',
        },
        {
            path: 'mcp_result',
            value_before: null,
            value_after: { hits: 2, total: 2 },
            change_type: 'added',
        },
    ]),
});

describe('flows-node-run-result', () => {
    it('truncateForCanvas обрезает длинный текст', () => {
        expect(truncateForCanvas('hello world', 8)).toBe('hello w…');
    });

    it('formatDiffPathLabel убирает префикс variables.', () => {
        expect(formatDiffPathLabel('variables.search_providers_status')).toBe('search_providers_status');
        expect(formatDiffPathLabel('response')).toBe('response');
    });

    it('formatCanvasValue сжимает status-map без JSON', () => {
        const text = formatCanvasValue({
            index: { ok: true, latency_ms: 14770 },
        }, undefined);
        expect(text).toBe('index: ok · 14770 ms');
        expect(text).not.toContain('{');
    });

    it('buildNodeRunHeadline для MCP не показывает сырой JSON', () => {
        const headline = buildNodeRunHeadline(MCP_STATUS_DIFF, undefined);
        expect(headline).not.toContain('{');
        expect(headline).toContain('index: ok');
    });

    it('buildNodeRunPrimaryLine берёт result_preview для llm_node', () => {
        const line = buildNodeRunPrimaryLine({
            kind: 'ok',
            node_type: 'llm_node',
            result_preview: 'Mock LLM ответ',
            diff: [],
        }, undefined);
        expect(line).toBe('Mock LLM ответ');
    });

    it('buildNodeRunPrimaryLine для error берёт error', () => {
        const line = buildNodeRunPrimaryLine({
            kind: 'error',
            error: 'ValueError: boom',
            diff: [],
        }, undefined);
        expect(line).toBe('ValueError: boom');
    });

    it('countNodeRunDiffChanges считает diff', () => {
        expect(countNodeRunDiffChanges({
            kind: 'ok',
            diff: [
                { path: 'response', value_before: null, value_after: 'x', change_type: 'added' },
            ],
        })).toBe(1);
    });

    it('buildNodeRunChangeRows возвращает badge и detail', () => {
        const rows = buildNodeRunChangeRows(MCP_STATUS_DIFF, undefined);
        expect(rows.length).toBeGreaterThan(0);
        expect(rows[0]?.badge).toBe('+');
        expect(rows[0]?.label).toBe('mcp_result');
        expect(rows.some((row) => row.changeType === 'changed' && row.label === 'query')).toBe(true);
    });

    it('buildNodeRunDiffPreviewLines возвращает до 8 строк', () => {
        const lines = buildNodeRunDiffPreviewLines({
            kind: 'ok',
            diff: [
                { path: 'a', value_before: 1, value_after: 2, change_type: 'changed' },
                { path: 'b', value_before: 1, value_after: 2, change_type: 'changed' },
                { path: 'c', value_before: 1, value_after: 2, change_type: 'changed' },
                { path: 'd', value_before: 1, value_after: 2, change_type: 'changed' },
                { path: 'e', value_before: 1, value_after: 2, change_type: 'changed' },
                { path: 'f', value_before: 1, value_after: 2, change_type: 'changed' },
                { path: 'g', value_before: 1, value_after: 2, change_type: 'changed' },
                { path: 'h', value_before: 1, value_after: 2, change_type: 'changed' },
                { path: 'i', value_before: 1, value_after: 2, change_type: 'changed' },
            ],
        }, undefined);
        expect(lines).toHaveLength(8);
    });

    it('getNodeRunResultPillHeight растёт при expanded diff rows', () => {
        const collapsed = getNodeRunResultPillHeight(MCP_STATUS_DIFF, false, undefined);
        const expanded = getNodeRunResultPillHeight(MCP_STATUS_DIFF, true, undefined);
        expect(expanded).toBeGreaterThan(collapsed);
        expect(collapsed).toBeGreaterThanOrEqual(44);
    });

    it('getNodeRunResultPillHeight учитывает label+detail для каждой строки diff', () => {
        const diff = Object.freeze([
            { path: 'variables.a', value_before: null, value_after: 'x', change_type: 'added' },
            { path: 'variables.b', value_before: null, value_after: 'y', change_type: 'added' },
            { path: 'variables.c', value_before: null, value_after: 'z', change_type: 'added' },
            { path: 'variables.d', value_before: null, value_after: 'w', change_type: 'added' },
            { path: 'variables.e', value_before: null, value_after: 'v', change_type: 'added' },
        ]);
        const result = { kind: 'ok', node_type: 'mcp', result_preview: 'hello', diff };
        const expandedHeight = getNodeRunResultPillHeight(result, true, undefined);
        expect(expandedHeight).toBeGreaterThan(180);
    });

    it('pickLatestNodeRunResult возвращает последний элемент', () => {
        const first = { kind: 'ok', run_index: 0, diff: [] };
        const second = { kind: 'ok', run_index: 1, diff: [] };
        expect(pickLatestNodeRunResult([first, second])).toBe(second);
    });

    it('nodeRunResultExpandKey формирует ключ', () => {
        expect(nodeRunResultExpandKey('node_a', 2)).toBe('node_a:2');
    });

    it('classifyNodeRunValue отличает json, markdown, status_map и контейнеры', () => {
        expect(classifyNodeRunValue(null).kind).toBe('null');
        expect(classifyNodeRunValue('').kind).toBe('empty');
        expect(classifyNodeRunValue(true).kind).toBe('boolean');
        expect(classifyNodeRunValue(12).kind).toBe('number');
        expect(classifyNodeRunValue('plain text').kind).toBe('string');
        expect(classifyNodeRunValue('{"hits":[1,2]}').kind).toBe('json_string');
        expect(classifyNodeRunValue('# Title\n\nSee [docs](https://example.com)').kind).toBe('markdown');
        expect(classifyNodeRunValue({ index: { ok: true, latency_ms: 10 } }).kind).toBe('status_map');
        expect(classifyNodeRunValue([1, 2, 3]).kind).toBe('array');
        expect(classifyNodeRunValue({ title: 'x' }).kind).toBe('object');
        expect(classifyNodeRunValue('[{"title":"a"}]').kind).toBe('json_string');
    });

    it('nodeRunValueKindLabel для array и object включает count', () => {
        expect(nodeRunValueKindLabel(classifyNodeRunValue([1, 2]), undefined)).toContain('2');
        expect(nodeRunValueKindLabel(classifyNodeRunValue({ a: 1, b: 2, c: 3 }), undefined)).toContain('3');
    });

    it('canvas change rows не показывают сырой JSON', () => {
        const rows = buildNodeRunChangeRows({
            kind: 'ok',
            primary_field: 'result',
            diff: [
                {
                    path: 'result',
                    value_before: null,
                    value_after: [{ title: 'hit' }, { title: 'two' }],
                    change_type: 'added',
                },
            ],
        }, undefined);
        expect(rows).toHaveLength(1);
        expect(rows[0]?.typeLabel.toLowerCase()).toContain('array');
        expect(rows[0]?.detail).not.toContain('{');
        expect(rows[0]?.detail).not.toContain('[');
    });

    it('buildNodeRunChangeRows без limit возвращает все строки', () => {
        const diff = Array.from({ length: 12 }, (_, index) => ({
            path: `field_${index}`,
            value_before: 1,
            value_after: 2,
            change_type: 'changed',
        }));
        const rows = buildNodeRunChangeRows({ kind: 'ok', diff }, undefined);
        expect(rows).toHaveLength(12);
        const limited = buildNodeRunChangeRows({ kind: 'ok', diff }, undefined, { limit: 8 });
        expect(limited).toHaveLength(8);
        const viewModel = buildNodeRunViewModel({ kind: 'ok', diff }, undefined);
        expect(viewModel.changeRows).toHaveLength(8);
        expect(viewModel.omittedCount).toBe(4);
    });

    it('classifyNodeRunValue: JSON выигрывает у markdown, не-JSON остаётся string', () => {
        expect(classifyNodeRunValue('{"title":"# heading"}').kind).toBe('json_string');
        expect(classifyNodeRunValue('[{"title":"# heading"}]').kind).toBe('json_string');
        expect(classifyNodeRunValue('{not-json').kind).toBe('string');
        expect(classifyNodeRunValue('42').kind).toBe('string');
        expect(classifyNodeRunValue('see [docs](https://example.com/a)').kind).toBe('markdown');
        expect(classifyNodeRunValue('1. [docs](https://example.com/a)').kind).toBe('markdown');
        expect(classifyNodeRunValue(false).kind).toBe('boolean');
        expect(classifyNodeRunValue({})).toEqual({ kind: 'object', preview: '', parsed: {} });
        expect(classifyNodeRunValue([])).toEqual({ kind: 'array', preview: '', parsed: [] });
    });

    it('classifyNodeRunValue падает на undefined и неподдерживаемом типе', () => {
        expect(() => classifyNodeRunValue(undefined)).toThrow(/undefined/);
        expect(() => classifyNodeRunValue(() => 1)).toThrow(/unsupported type/);
    });

    it('getNodeRunResultPillHeight не растёт от длины JSON', () => {
        const short = {
            kind: 'ok',
            result_preview: 'ok',
            diff: [{ path: 'result', value_before: null, value_after: { a: 1 }, change_type: 'added' }],
        };
        const long = {
            kind: 'ok',
            result_preview: 'ok',
            diff: [{
                path: 'result',
                value_before: null,
                value_after: { hits: Array.from({ length: 80 }, (_, index) => ({ title: `hit-${index}-${'x'.repeat(200)}` })) },
                change_type: 'added',
            }],
        };
        expect(getNodeRunResultPillHeight(short, true, undefined)).toBe(getNodeRunResultPillHeight(long, true, undefined));
    });

    it('serializeNodeRunValue и resolveInspectValue отдают полное значение', () => {
        const payload = { title: 'hit', items: [1, 2, 3] };
        const serialized = serializeNodeRunValue(payload);
        expect(serialized).toContain('"title": "hit"');
        expect(serialized).toContain('"items"');
        expect(resolveInspectValue({ value_before: 'was', value_after: payload }, 'after')).toEqual(payload);
        expect(resolveInspectValue({ value_before: 'was', value_after: payload }, 'before')).toBe('was');
        expect(() => resolveInspectValue({ value_before: 1, value_after: 2 }, 'side')).toThrow(/side/);
    });

    it('findNodeRunResult и isLatestNodeRun работают по run_index', () => {
        const first = { kind: 'ok', run_index: 0, diff: [] };
        const second = { kind: 'ok', run_index: 2, diff: [] };
        const results = [first, second];
        expect(findNodeRunResult(results, 2)).toBe(second);
        expect(isLatestNodeRun(results, 2)).toBe(true);
        expect(isLatestNodeRun(results, 0)).toBe(false);
        expect(() => findNodeRunResult(results, 1)).toThrow(/run_index 1/);
        expect(() => findNodeRunResult([], 0)).toThrow(/non-empty/);
    });

    it('findDiffEntryByPath и nodeRunDiffHasPath fail-closed', () => {
        const result = {
            kind: 'ok',
            diff: [{ path: 'result', value_before: null, value_after: 'x', change_type: 'added' }],
        };
        expect(findDiffEntryByPath(result, 'result').value_after).toBe('x');
        expect(nodeRunDiffHasPath(result, 'result')).toBe(true);
        expect(nodeRunDiffHasPath(result, 'missing')).toBe(false);
        expect(() => findDiffEntryByPath(result, 'missing')).toThrow(/missing/);
        expect(() => nodeRunDiffHasPath(result, '')).toThrow(/non-empty/);
    });

});
