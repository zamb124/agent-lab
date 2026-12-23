/// <reference types="node" />
import { existsSync, readdirSync, statSync } from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

export const ROOT = fileURLToPath(new URL('../../../../', import.meta.url));
export const LIB = path.join(ROOT, 'core/frontend/static/lib');

export function sourceFiles(root: string, suffix: RegExp, skip: ReadonlySet<string>): string[] {
    const files: string[] = [];
    function visit(dir: string): void {
        for (const entry of readdirSync(dir, { withFileTypes: true })) {
            if (skip.has(entry.name)) continue;
            // Cargo writes tens of thousands of temporary files during the same run.
            if (entry.name === 'target' && existsSync(path.join(dir, 'Cargo.toml'))) continue;
            const full = path.join(dir, entry.name);
            const info = entry.isSymbolicLink() ? statSync(full) : entry;
            if (info.isDirectory()) visit(full);
            else if (suffix.test(entry.name)) files.push(full);
        }
    }
    visit(root);
    return files;
}
