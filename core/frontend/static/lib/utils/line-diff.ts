export interface LineDiffRow {
    kind: 'same' | 'added' | 'removed';
    text: string;
    line: number;
}

/** Preserve order and repetitions, including a final empty line. Bound the alignment table on large pastes. */
export function buildLineDiff(before: string, after: string): LineDiffRow[] {
    const a = before === '' ? [] : before.split('\n');
    const b = after === '' ? [] : after.split('\n');
    const rows: LineDiffRow[] = [];
    let left = 0, right = 0;
    const same = () => { rows.push({ kind: 'same', text: a[left++]!, line: ++right }); };
    const remove = () => { rows.push({ kind: 'removed', text: a[left++]!, line: left }); };
    const add = () => { rows.push({ kind: 'added', text: b[right++]!, line: right }); };
    while (left < a.length && a[left] === b[right]) same();
    let endA = a.length, endB = b.length;
    while (endA > left && endB > right && a[endA - 1] === b[endB - 1]) { endA--; endB--; }
    const start = left;
    const width = endB - start + 1;
    const cells = (endA - start + 1) * width;
    if (endA > left && endB > right && cells <= 1_000_000) {
        const lengths = new Uint32Array(cells);
        const index = (i: number, j: number) => (i - start) * width + (j - start);
        for (let i = endA - 1; i >= start; i--) {
            for (let j = endB - 1; j >= start; j--) {
                const k = index(i, j);
                lengths[k] = a[i] === b[j] ? 1 + lengths[k + width + 1]! : Math.max(lengths[k + width]!, lengths[k + 1]!);
            }
        }
        while (left < endA && right < endB) {
            if (a[left] === b[right]) same();
            else if (lengths[index(left + 1, right)]! >= lengths[index(left, right + 1)]!) remove();
            else add();
        }
    } else if (cells > 1_000_000) {
        // For widely separated edits align on unique common lines without allocating a quadratic table.
        const anchors = new Map<string, number>();
        for (let j = right; j < endB; j++) {
            const text = b[j]!;
            anchors.set(text, anchors.has(text) ? -1 : j);
        }
        let candidate = left;
        while (left < endA && right < endB) {
            if (a[left] === b[right]) { same(); continue; }
            candidate = Math.max(left, candidate);
            while (candidate < endA && (anchors.get(a[candidate]!) ?? -1) < right) candidate++;
            if (candidate === endA) break;
            const next = anchors.get(a[candidate]!)!;
            while (left < candidate) remove();
            while (right < next) add();
            same();
        }
    }
    while (left < endA) remove();
    while (right < endB) add();
    while (left < a.length) same();
    return rows;
}
