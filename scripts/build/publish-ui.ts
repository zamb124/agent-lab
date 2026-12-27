/// <reference types="node" />
import { chmodSync, existsSync, mkdirSync, mkdtempSync, readdirSync, readFileSync, renameSync, rmSync, statSync } from 'node:fs';
import path from 'node:path';

function files(root: string): string[] {
    return readdirSync(root, { recursive: true, withFileTypes: true })
        .filter(entry => entry.isFile())
        .map(entry => path.relative(root, path.join(entry.parentPath, entry.name)));
}

function priority(file: string): number {
    if (file.endsWith('.html')) return 2;
    if (file.endsWith('.js') && !/^_?chunks[/\\]/.test(file)) return 1;
    return 0;
}

/** Build and validate outside the served tree. Each rename replaces one complete file. */
export async function publishUi(root: string, destination: string, build: (stage: string) => Promise<void>): Promise<void> {
    // Match the final directory depth so esbuild's relative source map paths stay valid.
    const depth = path.relative(root, destination).split(path.sep).length;
    const cache = path.join(root, '.cache', ...Array<string>(depth - 2).fill('ui'));
    mkdirSync(cache, { recursive: true });
    const stage = mkdtempSync(path.join(cache, 'publish-'));
    try {
        await build(stage);
        const generated = files(stage);
        if (!generated.length) throw new Error(`[build-ui] empty output: ${destination}`);
        // A first build can install the entire tree in one operation.
        if (!existsSync(destination)) {
            mkdirSync(path.dirname(destination), { recursive: true });
            // mkdtemp creates a private directory. Match normal output permissions
            // for images built as root and served by an unprivileged process.
            chmodSync(stage, 0o777 & ~process.umask());
            renameSync(stage, destination);
            return;
        }
        const stale = new Set(files(destination));
        for (const file of generated.sort((a, b) => priority(a) - priority(b))) {
            const target = path.join(destination, file);
            const source = path.join(stage, file);
            // Do not invalidate readers and file watchers for identical output.
            if (stale.delete(file)) {
                const before = statSync(target, { throwIfNoEntry: false });
                const after = statSync(source);
                if (before?.size === after.size && before.mode === after.mode
                    && readFileSync(source).equals(readFileSync(target))) continue;
            }
            mkdirSync(path.dirname(target), { recursive: true });
            renameSync(source, target);
        }
        for (const file of stale) rmSync(path.join(destination, file), { force: true });
    } finally {
        rmSync(stage, { recursive: true, force: true });
    }
}

/** Run independent destinations concurrently. Drain active builds before returning an error. */
export async function publishBatch(jobs: Array<() => Promise<void>>, limit: number): Promise<void> {
    if (!Number.isSafeInteger(limit) || limit < 1) throw new RangeError('Invalid UI build concurrency');
    const queue = jobs.values();
    const failures: unknown[] = [];
    const worker = async () => {
        while (!failures.length) {
            const job = queue.next();
            if (job.done) return;
            try {
                await job.value();
            } catch (error) {
                failures.push(error);
            }
        }
    };
    await Promise.all(Array.from({ length: Math.min(limit, jobs.length) }, worker));
    if (failures.length) throw new AggregateError(failures, 'UI build failed');
}
