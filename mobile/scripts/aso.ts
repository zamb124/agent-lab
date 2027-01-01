import { execFileSync } from 'node:child_process';
import { appendFileSync, copyFileSync, existsSync, readFileSync, mkdirSync, mkdtempSync, writeFileSync } from 'node:fs';
import { join, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';
import { mobileProducts, productIcon } from '../../scripts/build/mobile-links.ts';
import catalog from '../config/aso.json' with { type: 'json' };

const limits = {
    apple: { title: 30, subtitle: 30, keywords: 100, description: 4000 },
    play: { title: 30, short: 80, description: 4000 },
    rustore: { title: 50, short: 80, description: 4000 },
};
type Store = keyof typeof limits;
type Fields = Record<'title' | 'subtitle' | 'keywords' | 'short' | 'description', string>;
type Copy = Fields & { queries: string[]; shots: string[][] } & Partial<Record<Store, Partial<Fields>>>;
type Catalog = Record<string, Record<'ru' | 'en', Copy>>;

function check(ok: unknown, path: string): asserts ok {
    if (!ok) throw new Error('ASO · ' + path);
}

function filled(value: unknown): value is string {
    return typeof value === 'string' && value.trim() !== '' && value === value.trim();
}

export function listings(data: Catalog = catalog, products = mobileProducts()) {
    const rows = [];
    for (const key of Object.keys(data)) check(Object.hasOwn(products, key), key + ' отсутствует в products.json');
    for (const [key, product] of Object.entries(products)) {
        if (!product.stores.length) continue;
        const entry = data[key];
        check(entry && Object.keys(entry).sort().join() === 'en,ru', key + ' нужны ru и en');
        for (const locale of ['ru', 'en'] as const) {
            const path = key + '/' + locale;
            const copy = entry[locale];
            check(copy && Object.keys(copy).every(k => ['queries', 'shots', 'short', ...Object.keys(limits.apple),
                ...product.stores].includes(k)), path + ' неизвестное поле');
            const { queries, shots } = copy;
            check(Array.isArray(queries) && queries.length && queries.every(filled)
                && new Set(queries.map(q => q.toLowerCase())).size === queries.length, path + '/queries');
            check(Array.isArray(shots) && shots.length >= 3 && shots.length <= 8 &&
                shots.every(s => Array.isArray(s) && s.length === 3 && s.every(filled))
                && new Set(shots.map(s => s[1])).size === shots.length, path + '/shots');
            for (const store of product.stores as Store[]) {
                const spec = limits[store];
                const custom = copy[store] === undefined ? {} : copy[store];
                const id = path + '/' + store;
                check(custom && typeof custom === 'object' && !Array.isArray(custom)
                    && Object.keys(custom).every(k => Object.hasOwn(spec, k)), id + ' неверное переопределение');
                const values = { ...copy, ...custom };
                const fields: Record<string, string> = {};
                for (const [field, max] of Object.entries(spec)) {
                    const value = values[field as keyof Fields];
                    const label = id + '/' + field;
                    check(filled(value) && (field === 'description' || !/[\r\n]/.test(value)), label);
                    const bytes = field === 'keywords';
                    const size = bytes ? Buffer.byteLength(value) : [...value].length;
                    check(size <= max, label + ' ' + size + '/' + max + (bytes ? ' байт' : ' символов'));
                    if (bytes) {
                        const tags = value.toLowerCase().split(',');
                        check(tags.every(t => filled(t) && [...t].length > 2) && new Set(tags).size === tags.length, label);
                    }
                    fields[field] = value;
                }
                rows.push({ key, name: product.name, icon: product.icon, locale, store, fields, queries, shots,
                    appId: product.ios, appStoreId: product.appStoreId, ruStoreId: product.ruStoreId });
            }
        }
    }
    return rows;
}

export function exportCatalog(root: string, product?: string, platform?: 'ios' | 'android' | 'aurora') {
    const products = mobileProducts();
    check(!product || Object.hasOwn(products, product), 'неизвестный продукт');
    const rows = listings(catalog, products).filter(row => (!product || row.key === product)
        && (!platform || (platform === 'aurora' ? row.store === 'rustore' : (platform === 'ios') === (row.store === 'apple'))));
    if (platform === 'aurora') {
        for (const row of rows) {
            row.ruStoreId = products[row.key]!.auroraStoreId;
            check(row.ruStoreId, 'Нет карточки Авроры для ' + row.key);
        }
    }
    if (!rows.length) return;
    mkdirSync(root, { recursive: true });
    const out = mkdtempSync(join(root, 'aso-'));
    for (const [key, icon] of new Map(rows.map(r => [r.key, r.icon]))) {
        mkdirSync(join(out, key));
        if (platform === 'aurora') copyFileSync(productIcon(key), join(out, key, 'icon.png'));
        copyFileSync('core/frontend/static/assets/service_logos/' + icon + '.svg', join(out, key, 'icon.svg'));
    }
    for (const { key, store, locale, fields } of rows) {
        const language = store === 'apple' && locale === 'ru' ? 'ru' : locale === 'ru' ? 'ru-RU' : 'en-US';
        const folder = join(key, store, language);
        mkdirSync(join(out, folder), { recursive: true });
        for (const [field, value] of Object.entries(fields)) {
            const file = field === 'title' && store === 'apple' ? 'name' :
                field === 'short' ? 'short_description' : field === 'description' && store === 'play' ? 'full_description' : field;
            writeFileSync(join(out, folder, file + '.txt'), value);
        }
    }
    const template = readFileSync(new URL('aso.html', import.meta.url), 'utf8');
    const controls = readFileSync(new URL('../../core/frontend/static/assets/css/standalone-controls.css', import.meta.url), 'utf8');
    const cards = rows.map(({ shots, ...row }) => ({ ...row, count: shots.length }));
    const json = JSON.stringify({ rows: cards, limits, platform }).replaceAll('<', '\\u003c');
    writeFileSync(join(out, 'index.html'), template.replace('__CONTROLS__', () => controls).replace('__CATALOG__', () => json));
    return { out, rows };
}

if (process.argv[1] === fileURLToPath(import.meta.url)) {
    const [product, platform, root] = process.argv.slice(2);
    check(platform === undefined || platform === 'ios' || platform === 'android' || platform === 'aurora', 'неизвестная ОС');
    check(process.argv.length === 2 || (product && platform && root && process.argv.length === 5),
        'ожидались продукт, ОС и каталог сборки');
    check(platform !== 'aurora' || !process.env.ASO_DRAFT, 'RPM загружаются через консоль Авроры');
    process.chdir(resolve(import.meta.dirname, '../..'));
    const result = exportCatalog(root ?? 'mobile/aso-out', product, platform);
    if (result) {
        const { out, rows } = result;
        if (!existsSync('node_modules')) execFileSync('npm', ['ci'], { stdio: 'inherit' });
        const { screenshots } = await import('./aso-shots.ts');
        await screenshots(out, rows);
        if (process.env.GITHUB_OUTPUT) appendFileSync(process.env.GITHUB_OUTPUT, `aso=${out}\n`);
        console.log(`ASO · RU/EN · ${out}/index.html`);
        if (process.env.ASO_DRAFT) {
            const { stageDrafts } = await import('./aso-drafts.ts');
            await stageDrafts(out, rows, process.env.ASO_DRAFT);
        }
    }
}
