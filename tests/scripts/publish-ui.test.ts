import assert from 'node:assert/strict';
import { existsSync, mkdirSync, mkdtempSync, readFileSync, readdirSync, rmSync, statSync, writeFileSync } from 'node:fs';
import { open } from 'node:fs/promises';
import { tmpdir } from 'node:os';
import path from 'node:path';
import test from 'node:test';
import { build } from 'esbuild';
import { publishBatch, publishUi } from '../../scripts/build/publish-ui.ts';

test('a failed build leaves the complete served bundle and its imports intact', async t => {
    const root = mkdtempSync(path.join(tmpdir(), 'ui-publish-'));
    t.after(() => rmSync(root, { force: true, recursive: true }));
    const app = path.join(root, 'apps', 'example');
    const target = path.join(app, 'ui-dist');
    mkdirSync(app, { recursive: true });
    const entry = path.join(app, 'index.ts');
    const module = path.join(app, 'message.ts');
    const compile = async (outdir: string) => {
        await build({
            entryPoints: [entry], outdir, bundle: true, splitting: true, format: 'esm',
            chunkNames: 'chunks/[name]-[hash]', logLevel: 'silent',
        });
    };
    const read = (rel: string) => readFileSync(path.join(target, rel), 'utf8');
    const imported = () => {
        const chunk = read('index.js').match(/import\("(.+?)"\)/)?.[1];
        assert.ok(chunk);
        return read(chunk);
    };
    writeFileSync(entry, "export const load = () => import('./message');");
    writeFileSync(module, "export default 'original';");
    await publishUi(root, target, compile);
    const first = read('index.js');
    assert.match(imported(), /original/);
    writeFileSync(module, 'export default {');
    await assert.rejects(publishUi(root, target, compile), /Build failed/);
    await assert.rejects(publishUi(root, target, async () => {}), /empty output/);
    assert.equal(read('index.js'), first);
    assert.match(imported(), /original/);

    writeFileSync(module, "export default 'replacement';");
    await publishUi(root, target, async stage => {
        await compile(stage);
        assert.equal(read('index.js'), first);
        assert.match(imported(), /original/);
    });
    assert.notEqual(read('index.js'), first);
    assert.match(imported(), /replacement/);
    assert.equal(readdirSync(path.join(target, 'chunks')).length, 1);
    assert.deepEqual(readdirSync(path.join(root, '.cache', 'ui')), []);
});

test('republishing preserves identical files and replaces changes of equal size', async t => {
    const root = mkdtempSync(path.join(tmpdir(), 'ui-repeat-'));
    t.after(() => rmSync(root, { force: true, recursive: true }));
    const target = path.join(root, 'desktop', 'ui-dist');
    const publish = (text: string) => publishUi(root, target, async stage => {
        writeFileSync(path.join(stage, 'entry.js'), text);
        writeFileSync(path.join(stage, 'stable.css'), 'body {}');
    });
    await publish('first');
    const stable = path.join(target, 'stable.css');
    const before = statSync(stable);
    await publish('other');
    assert.equal(statSync(stable).ino, before.ino);
    assert.equal(statSync(stable).mtimeMs, before.mtimeMs);
    assert.equal(readFileSync(path.join(target, 'entry.js'), 'utf8'), 'other');
});

test('replacing the entry keeps existing readers valid and removes obsolete assets', async t => {
    const root = mkdtempSync(path.join(tmpdir(), 'ui-asset-'));
    t.after(() => rmSync(root, { force: true, recursive: true }));
    const target = path.join(root, 'desktop', 'ui-dist');
    const entry = path.join(target, 'companion.js');
    const asset = path.join(target, 'obsolete.css');
    await publishUi(root, target, async stage => {
        writeFileSync(path.join(stage, 'companion.js'), 'original');
        writeFileSync(path.join(stage, 'obsolete.css'), 'body {}');
    });
    assert.equal(statSync(target).mode & 0o777, 0o777 & ~process.umask());
    const reader = await open(entry);
    try {
        await publishUi(root, target, async stage => {
            writeFileSync(path.join(stage, 'companion.js'), 'replacement');
            assert.equal(readFileSync(entry, 'utf8'), 'original');
        });
        assert.equal(await reader.readFile('utf8'), 'original');
        assert.equal(readFileSync(entry, 'utf8'), 'replacement');
        assert.equal(existsSync(asset), false);
    } finally {
        await reader.close();
    }
});

test('publication overlaps destinations, bounds concurrency and drains active work on failure', async () => {
    let release!: () => void;
    const gate = new Promise<void>(resolve => { release = resolve; });
    const events: string[] = [];
    const batch = publishBatch([
        async () => { events.push('begin'); await gate; events.push('end'); },
        async () => { events.push('failed'); throw new Error('budget exceeded'); },
        async () => { events.push('unexpected'); },
    ], 2);
    assert.deepEqual(events, ['begin', 'failed']);
    release();
    await assert.rejects(batch, (error: AggregateError) => error.errors[0].message === 'budget exceeded');
    assert.deepEqual(events, ['begin', 'failed', 'end']);
});
