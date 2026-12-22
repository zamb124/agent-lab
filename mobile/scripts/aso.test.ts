import assert from 'node:assert/strict';
import { generateKeyPairSync, verify } from 'node:crypto';
import { mkdirSync, writeFileSync, mkdtempSync, readFileSync, readdirSync, rmSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import test from 'node:test';
import { mobileProducts } from '../../scripts/build/mobile-links.ts';
import catalog from '../config/aso.json' with { type: 'json' };
import { stageDrafts } from './aso-drafts.ts';
import { exportCatalog, listings } from './aso.ts';

test('ASO covers every configured channel and locale, preserving native names', () => {
    const products = mobileProducts();
    const rows = listings();
    assert.equal(rows.length, Object.values(products).reduce((n, p) => n + 2 * p.stores.length, 0));
    for (const row of rows) {
        assert.equal(row.name, products[row.key]!.name);
        assert.equal(row.appId, products[row.key]!.android);
        assert.equal('keywords' in row.fields, row.store === 'apple');
        assert.equal('short' in row.fields, row.store !== 'apple');
    }
    assert.notDeepEqual(catalog.agents.ru.queries, catalog.linnex.ru.queries);
});

test('ASO rejects gaps, orphan profiles, empty and duplicate examples', () => {
    const { agents, linnex } = catalog;
    assert.throws(() => listings({ agents }), /linnex/);
    assert.throws(() => listings({ ...catalog, typo: agents }), /typo/);
    const invalid = structuredClone(catalog);
    Reflect.deleteProperty(invalid.agents, 'en');
    assert.throws(() => listings(invalid), /agents/);
    for (const patch of [{ queries: [] }, { shots: agents.ru.shots.slice(0, 2) },
        { shots: Array(3).fill(agents.ru.shots[0]) }, { title: ' ' }, { keywords: 'chat,CHAT' },
        { rustore: { ...agents.ru.rustore, typo: 'test' } }]) {
        assert.throws(() => listings({ linnex, agents: { ...agents, ru: { ...agents.ru, ...patch } } }), /agents\/ru/);
    }
});

test('ASO counts Apple keywords in UTF-8 bytes and checks the final store override', () => {
    const data = structuredClone(catalog);
    const copy = data.agents.ru;
    Object.assign(copy, { title: 'а'.repeat(30), subtitle: 'a'.repeat(30), short: 's'.repeat(80),
        description: 'a'.repeat(4000), keywords: 'я'.repeat(50), rustore: { title: 'r'.repeat(50) } });
    listings(data);
    for (const field of ['title', 'subtitle', 'short', 'description', 'keywords'] as const) {
        const bad = structuredClone(data);
        bad.agents.ru[field] += 'x';
        assert.throws(() => listings(bad), new RegExp('/' + field + ' '));
    }
    copy.rustore.title += 'r';
    assert.throws(() => listings(data), /rustore\/title 51\/50/);
});

test('ASO exports only the selected product, keeping private queries out of store files', t => {
    const root = mkdtempSync(join(tmpdir(), 'aso-'));
    t.after(() => rmSync(root, { recursive: true, force: true }));
    assert.throws(() => exportCatalog(root, '../unknown'), /неизвестный продукт/);
    const { out } = exportCatalog(root, 'agents')!;
    const read = (path: string) => readFileSync(join(out, path), 'utf8');
    assert.deepEqual(readdirSync(out).sort(), ['agents', 'index.html']);
    assert.equal(read('agents/apple/ru/name.txt'), catalog.agents.ru.title);
    assert.equal(read('agents/play/en-US/full_description.txt'), catalog.agents.en.description);
    assert.equal(read('agents/rustore/ru-RU/title.txt'), catalog.agents.ru.rustore.title);
    assert.deepEqual(readdirSync(join(out, 'agents/apple/ru')).sort(), ['description.txt', 'keywords.txt', 'name.txt', 'subtitle.txt']);
    assert.ok(read('index.html').includes(catalog.agents.en.queries[0]!));
});

test('ASO accepts a new profile with only one store and no release credentials', () => {
    const profile = { ...mobileProducts().agents!, name: 'Linnex Example', stores: ['play'] };
    const { rustore, ...ru } = catalog.agents.ru;
    const rows = listings({ example: { ru, en: catalog.agents.en } }, { example: profile });
    assert.deepEqual(rows.map(r => [r.key, r.store, r.locale]), [['example', 'play', 'ru'], ['example', 'play', 'en']]);
    assert.notEqual(rows[0]!.fields.title, rustore.title);
    assert.deepEqual(listings({}, { example: { ...profile, stores: [] } }), []);
});

test('release includes only listings for the platform being built', t => {
    const root = mkdtempSync(join(tmpdir(), 'aso-release-'));
    t.after(() => rmSync(root, { recursive: true, force: true }));
    for (const platform of ['ios', 'android'] as const) {
        const { rows, out } = exportCatalog(root, 'agents', platform)!;
        const stores = platform === 'ios' ? ['apple'] : ['play', 'rustore'];
        assert.deepEqual(readdirSync(join(out, 'agents')).sort(), [...stores, 'icon.svg'].sort());
        assert.deepEqual(rows.map(r => r.store), [...stores, ...stores]);
        assert.ok(rows.every(r => r.key === 'agents'));
    }
});

test('draft mode rejects other stores and refuses to deliver binaries', async () => {
    await assert.rejects(stageDrafts('', listings(), 'production'), /недоступный/);
    const { spawnSync } = await import('node:child_process');
    const result = spawnSync('bash', ['mobile/scripts/internal.sh', 'agents', 'ios', '1.0', '1', 'internal'],
        { env: { ...process.env, ASO_DRAFT: 'apple' }, encoding: 'utf8' });
    assert.equal(result.status, 2);
    assert.match(result.stderr, /ASO_DRAFT/);
});

test('draft upload covers six listings without review, commit, deletion or binary upload', async t => {
    const root = mkdtempSync(join(tmpdir(), 'aso-sandbox-'));
    const previous = process.env;
    t.after(() => { process.env = previous; rmSync(root, { recursive: true, force: true }); });
    const apple = join(root, 'apple.p8');
    const play = join(root, 'play.json');
    writeFileSync(apple, generateKeyPairSync('ec', { namedCurve: 'P-256' }).privateKey.export({ type: 'pkcs8', format: 'pem' }));
    writeFileSync(play, JSON.stringify({ client_email: 'test@example.org', private_key:
        generateKeyPairSync('rsa', { modulusLength: 2048 }).privateKey.export({ type: 'pkcs8', format: 'pem' }) }));
    process.env = { ASC_P8: apple, ASC_ISSUER_ID: 'demo', ASC_KEY_ID: 'demo', PLAY_JSON: play,
        RUSTORE_TOKEN: 'dev', RUSTORE_DRAFT_LINNEX: '1', RUSTORE_DRAFT_AGENTS: '2' };
    const rows = listings();
    for (const r of rows) {
        if (r.store === 'play' && r.locale === 'ru') {
            const dir = join(root, r.key, 'play');
            mkdirSync(dir, { recursive: true });
            for (const file of ['icon.png', 'feature.png']) writeFileSync(join(dir, file), 'png');
        }
        for (const slot of ['iphone-medium', 'iphone', 'ipad', 'phone']) {
            const dir = join(root, r.key, 'screens', r.locale, slot);
            mkdirSync(dir, { recursive: true });
            r.shots.forEach((_, i) => writeFileSync(join(dir, '0' + (i + 1) + '.png'), 'png'));
        }
    }
    t.mock.method(console, 'log', () => undefined);
    const actions: string[] = [];
    let locked = false;
    const drafts = new Map<string, { content: object[]; fields: object }>();
    t.mock.method(globalThis, 'fetch', async (url: string, options: RequestInit) => {
        const { pathname: path, hostname } = new URL(url);
        const action = options.method + ' ' + path;
        actions.push(action);
        assert.doesNotMatch(action, /commit|submit|review|delete|bundles|apks/i);
        if (typeof options.body === 'string') assert.doesNotMatch(options.body, /"(queries|shots)":/);
        const reply = (body: object) => Response.json(body);
        if (hostname === 'oauth2.googleapis.com') return reply({ access_token: 'test' });
        if (hostname === 'androidpublisher.googleapis.com') {
            if (path.endsWith('/edits')) return reply({ id: 'demo', expiryTimeSeconds: '2000000000' });
            if (path.endsWith('/listings')) return reply({ listings: [{ language: 'ru-RU' }] });
            return reply({});
        }
        if (hostname === 'public-api-m.rustore.ru') {
            const versionId = Number(path.split('/version/')[1]!.split('/')[0]);
            const key = String(versionId);
            const row = rows.find(r => r.key === (key === '1' ? 'linnex' : 'agents'))!;
            assert.ok(path.includes('/application/' + row.appId + '/'));
            if (!drafts.has(key)) drafts.set(key, { content: [], fields: {} });
            const draft = drafts.get(key)!;
            if (options.method === 'POST') draft.content.push({ type: 'SCREENSHOT' });
            if (options.method === 'PATCH') draft.fields = JSON.parse(String(options.body));
            return reply({ code: 'OK', body: { versionStatus: locked ? 'PUBLISHED' : 'DRAFT', versionId,
                appId: Number(row.ruStoreId), testingType: 'PRODUCTION', content: draft.content, ...draft.fields } });
        }
        if (hostname === 'upload.example.org') {
            assert.equal(options.method, 'PUT');
            assert.deepEqual(options.headers, {});
            return new Response();
        }
        assert.equal(hostname, 'api.appstoreconnect.apple.com');
        const app = rows.find(r => path.endsWith('/apps/' + r.appStoreId));
        if (app) return reply({ data: { attributes: { bundleId: app.appId } } });
        if (/\/(appInfos|appStoreVersions)$/.test(path)) return reply({ data: [{ id: 'draft',
            attributes: { state: locked ? 'IN_REVIEW' : 'PREPARE_FOR_SUBMISSION' } }] });
        if (options.method === 'GET') return reply({ data: [] });
        return reply({ data: { id: 'demo', attributes: { uploadOperations: [
            { url: 'https://upload.example.org/asset', method: 'PUT', requestHeaders: [], offset: 0, length: 3 },
        ] } } });
    });
    await stageDrafts(root, rows, 'apple,play,rustore');
    const count = (pattern: RegExp) => actions.filter(a => pattern.test(a)).length;
    assert.equal(count(/^PUT \/asset$/), 36);
    assert.equal(count(/^POST .*phoneScreenshots$/), 12);
    assert.equal(count(/^POST .*ru-RU\/featureGraphic$/), 2);
    assert.equal(count(/^POST .*ru-RU\/icon$/), 2);
    assert.equal(count(/^POST .*PORTRAIT/), 6);
    assert.equal(count(/^PATCH .*listings\/ru-RU/), 2);
    assert.equal(count(/^PUT .*listings\/en-US/), 2);
    assert.equal(count(/:validate$/), 2);
    actions.length = 0;
    await stageDrafts(root, rows, 'rustore');
    assert.equal(count(/^(POST|PATCH|PUT)/), 0);
    drafts.get('1')!.fields = {};
    await stageDrafts(root, rows, 'rustore');
    assert.equal(count(/^PATCH .*io\.linnex\.app\/version\/1$/), 1);
    assert.equal(count(/^POST /), 0);
    actions.length = 0;
    locked = true;
    await assert.rejects(stageDrafts(root, rows, 'apple,rustore'), /черновик/);
    assert.equal(count(/^(POST|PATCH|PUT)/), 0);
});

test('RuStore authenticates and only writes to the configured production draft', async t => {
    const root = mkdtempSync(join(tmpdir(), 'rustore-'));
    const previous = process.env;
    t.after(() => { process.env = previous; rmSync(root, { recursive: true, force: true }); });
    const { privateKey, publicKey } = generateKeyPairSync('rsa', { modulusLength: 2048 });
    const file = join(root, 'key');
    writeFileSync(file, privateKey.export({ type: 'pkcs8', format: 'der' }).toString('base64'));
    const rows = listings().filter(r => r.key === 'agents');
    const appId = Number(rows[0]!.ruStoreId);
    process.env = { RUSTORE_KEY_ID: '123', RUSTORE_KEY_FILE: file, RUSTORE_DRAFT_AGENTS: String(appId) };
    const run = () => stageDrafts(root, rows, 'rustore');
    let current: object = {};
    let auth = 0;
    let writes = 0;
    t.mock.method(globalThis, 'fetch', async (url: string, options: RequestInit) => {
        if (url === 'https://public-api-m.rustore.ru/public/auth/') {
            const { keyId, timestamp, signature } = JSON.parse(String(options.body));
            assert.equal(keyId, '123');
            assert.ok(verify('RSA-SHA512', Buffer.from(keyId + timestamp), publicKey, Buffer.from(signature, 'base64')));
            auth++;
            return Response.json({ code: 'OK', body: { jwe: 'short-lived' } });
        }
        assert.equal(new Headers(options.headers).get('Public-Token'), 'short-lived');
        if (options.method !== 'GET') writes++;
        return Response.json({ code: 'OK', body: current });
    });
    await assert.rejects(run(), /ID черновика версии/);
    assert.equal(auth, 0);
    process.env.RUSTORE_DRAFT_AGENTS = '42';
    const draft = { versionId: 42, appId, versionStatus: 'DRAFT', testingType: 'PRODUCTION' };
    for (const change of [{ testingType: 'ALPHA' }, { testingType: 'BETA' }, { testingType: undefined },
        { appId: appId + 1 }, { versionId: 43 }, { versionStatus: 'PUBLISHED' }]) {
        current = { ...draft, ...change };
        await assert.rejects(run(), /релизный черновик/);
    }
    assert.equal(auth, 6);
    assert.equal(writes, 0);
});

test('Aurora reuses both RuStore locales and never exports the Android card ID', t => {
    const root = mkdtempSync(join(tmpdir(), 'aso-'));
    t.after(() => rmSync(root, { recursive: true, force: true }));
    for (const [key, product] of Object.entries(mobileProducts())) {
        if (!product.auroraStoreId) continue;
        const { out, rows } = exportCatalog(root, key, 'aurora')!;
        assert.deepEqual(rows.map(row => row.locale), ['ru', 'en']);
        for (const row of rows) {
            assert.equal(row.store, 'rustore');
            assert.equal(row.ruStoreId, product.auroraStoreId);
            assert.notEqual(row.ruStoreId, product.ruStoreId);
        }
        const png = readFileSync(join(out, key, 'icon.png'));
        assert.ok(png.length <= 1000000);
        assert.deepEqual([png.readUInt32BE(16), png.readUInt32BE(20)], [512, 512]);
        assert.deepEqual(readdirSync(join(out, key)).sort(), ['icon.png', 'icon.svg', 'rustore']);
    }
});
