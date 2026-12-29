import { describe, expect, it } from 'vitest';
import { taskTrace } from '../../../../apps/flows/ui/_helpers/task-trace.js';

describe('traces for a single response', () => {
    const latest = { trace_id: 'new', task_id: 't2' };
    const earlier = { trace_id: 'old', children: [{ task_id: 't1', trace_id: 'old' }] };
    const session = { spans: [earlier, latest] };

    it('uses the requested task even if its spans omit the task attribute', () => {
        const spans = [{ trace_id: 'direct' }];
        expect(taskTrace('t1', { task_id: 't1', spans }, session)).to.deep.equal({ traceId: 'direct', roots: spans });
    });

    it('matches nested spans while the task index is empty, excluding unrelated roots', () => {
        expect(taskTrace('t1', { task_id: 't1', spans: [] }, session)).to.deep.equal({ traceId: 'old', roots: [earlier] });
    });

    it('ignores a previous task result and an unrelated session trace while waiting', () => {
        expect(taskTrace('t1', { task_id: 't2', spans: [latest] }, { spans: [latest] }))
            .to.deep.equal({ traceId: '', roots: [] });
    });
});
