import { createHash, createPrivateKey, sign } from 'node:crypto';
import { readFileSync } from 'node:fs';
import { join } from 'node:path';
import { unixSecondsToMilliseconds, utcFromMilliseconds, utcNow } from '../../core/frontend/static/lib/utils/utc-clock.ts';
import type { listings } from './aso.ts';

type Row = ReturnType<typeof listings>[number];
type Image = { name: string; bytes: Buffer };
type Resource = { id: string; attributes: Record<string, string> };
type Operation = { url: string; method: string; offset: number; length: number;
    requestHeaders: { name: string; value: string }[] };

function requireValue(value: string) {
    const result = process.env[value];
    if (!result) throw new Error('Не задан ' + value);
    return result;
}

function files(out: string, row: Row, device: string): Image[] {
    return row.shots.map((_, index) => {
        const name = '0' + (index + 1) + '.png';
        const bytes = readFileSync(join(out, row.key, 'screens', row.locale, device, name));
        return { name: device + '-' + name, bytes };
    });
}

function jwt(alg: 'ES256' | 'RS256', key: string, claims: Record<string, string>, kid?: string) {
    const iat = Math.floor(Date.now() / 1000);
    const encode = (value: object) => Buffer.from(JSON.stringify(value)).toString('base64url');
    const input = encode({ alg, typ: 'JWT', kid }) + '.' + encode({ ...claims, iat, exp: iat + 900 });
    const signature = sign('sha256', Buffer.from(input), { key, dsaEncoding: 'ieee-p1363' });
    return input + '.' + signature.toString('base64url');
}

async function request(url: string, method = 'GET', body?: BodyInit, headers: Record<string, string> = {}) {
    const response = await fetch(url, { method, headers, body: body ?? null, redirect: 'error', signal: AbortSignal.timeout(60000) });
    if (!response.ok) {
        const reason = url.startsWith('https://androidpublisher.googleapis.com/') ?
            ((await response.json().catch(() => null)) as { error?: { message?: string } } | null)?.error?.message : '';
        const stage = url.includes('/upload/') ? 'image' : url.endsWith(':validate') ? 'validate' : method;
        throw new Error([new URL(url).host, stage, 'HTTP', response.status, reason].filter(Boolean).join(' '));
    }
    return response;
}

function api(base: string, token: string) {
    return async <T>(path: string, method = 'GET', data?: object) => {
        const response = await request(base + path, method, data && JSON.stringify(data),
            { Authorization: 'Bearer ' + token, 'Content-Type': 'application/json' });
        return await response.json() as T;
    };
}

async function apple(out: string, rows: Row[]) {
    const { appStoreId, appId } = rows[0]!;
    const token = jwt('ES256', readFileSync(requireValue('ASC_P8'), 'utf8'),
        { iss: requireValue('ASC_ISSUER_ID'), aud: 'appstoreconnect-v1' }, requireValue('ASC_KEY_ID'));
    const call = api('https://api.appstoreconnect.apple.com/v1/', token);
    const list = async (path: string) => {
        const page = await call<{ data: Resource[]; links?: { next?: string } }>(path);
        if (page.links?.next) throw new Error('Неполный список Apple · ' + path);
        return page.data;
    };
    const app = 'apps/' + appStoreId;
    if ((await call<{ data: Resource }>(app)).data.attributes.bundleId !== appId) throw new Error('Apple bundle ID');
    async function draft(path: string) {
        const found = (await list(app + '/' + path)).filter(({ attributes: a }) =>
            (a.appVersionState ?? a.state ?? a.appStoreState) === 'PREPARE_FOR_SUBMISSION');
        if (found.length !== 1) throw new Error('Нужен один черновик Apple · ' + path);
        return found[0]!.id;
    }
    const info = await draft('appInfos');
    const version = await draft('appStoreVersions?filter[platform]=IOS&filter[appStoreState]=PREPARE_FOR_SUBMISSION');
    async function save(type: string, attrs: object, parent: string, parentId: string, id?: string) {
        const data = id ? { type, id, attributes: attrs } : { type, attributes: attrs, relationships: {
            [parent]: { data: { type: parent + 's', id: parentId } },
        } };
        return (await call<{ data: Resource }>(type + (id ? '/' + id : ''), id ? 'PATCH' : 'POST', { data })).data;
    }
    for (const row of rows) {
        const locale = row.locale === 'ru' ? 'ru' : 'en-US';
        const { title, subtitle, keywords, description } = row.fields;
        async function localize(parent: string, parentId: string, fields: object) {
            const type = parent + 'Localizations';
            const old = (await list(parent + 's/' + parentId + '/' + type)).find(r => r.attributes.locale === locale);
            return save(type, old ? fields : { locale, ...fields }, parent, parentId, old?.id);
        }
        await localize('appInfo', info, { name: title, subtitle });
        const loc = await localize('appStoreVersion', version, { keywords, description });
        const sets = await list('appStoreVersionLocalizations/' + loc.id + '/appScreenshotSets');
        for (const [device, screenshotDisplayType] of Object.entries({
            'iphone-medium': 'APP_IPHONE_61', iphone: 'APP_IPHONE_67', ipad: 'APP_IPAD_PRO_3GEN_129',
        })) {
            const set = sets.find(r => r.attributes.screenshotDisplayType === screenshotDisplayType) ??
                await save('appScreenshotSets', { screenshotDisplayType }, 'appStoreVersionLocalization', loc.id);
            const path = 'appScreenshotSets/' + set.id + '/appScreenshots';
            const images = files(out, row, device);
            const old = await list(path);
            // Apple specifies MD5 for the file transfer checksum.
            const checksum = (image: Image) => createHash('md5').update(image.bytes).digest('hex');
            if (!old.every((r, i) => images[i] && r.attributes.sourceFileChecksum === checksum(images[i]!))) {
                throw new Error('В Apple другие снимки · ' + locale + '/' + device);
            }
            for (const image of images.slice(old.length)) {
                const shot = await save('appScreenshots', { fileName: image.name, fileSize: image.bytes.length },
                    'appScreenshotSet', set.id);
                const operations = shot.attributes.uploadOperations as unknown as Operation[];
                for (const part of operations) {
                    if (part.method !== 'PUT' || !part.url.startsWith('https://')) throw new Error('Apple upload');
                    await request(part.url, 'PUT', new Uint8Array(image.bytes.subarray(part.offset, part.offset + part.length)),
                        Object.fromEntries(part.requestHeaders.map(h => [h.name, h.value])));
                }
                await save('appScreenshots', { uploaded: true, sourceFileChecksum: checksum(image) }, '', '', shot.id);
            }
        }
    }
    return 'черновик Apple · тексты и снимки отправлены';
}

// A Play edit is temporary. Committing it may initiate review even for a metadata-only change.
async function play(out: string, rows: Row[]) {
    const key = JSON.parse(readFileSync(requireValue('PLAY_JSON'), 'utf8'));
    const auth = 'https://oauth2.googleapis.com/token';
    const assertion = jwt('RS256', key.private_key, { iss: key.client_email, aud: auth,
        scope: 'https://www.googleapis.com/auth/androidpublisher' });
    const response = await request(auth, 'POST', new URLSearchParams({
        grant_type: 'urn:ietf:params:oauth:grant-type:jwt-bearer', assertion,
    }));
    const { access_token: token } = await response.json() as { access_token: string };
    const path = 'androidpublisher/v3/applications/' + rows[0]!.appId + '/edits';
    const host = 'https://androidpublisher.googleapis.com/';
    const call = api(host + path, token);
    const edit = await call<{ id: string; expiryTimeSeconds: string }>('', 'POST', {});
    const expiresAt = utcFromMilliseconds(unixSecondsToMilliseconds(edit.expiryTimeSeconds));
    const base = '/' + edit.id;
    const internal = await call<{ releases?: { versionCodes: string[] }[] }>(base + '/tracks/internal');
    console.log(rows[0]!.key, 'Play internal', internal.releases?.flatMap(r => r.versionCodes));
    const existing = await call<{ listings?: { language: string }[] }>(base + '/listings');
    for (const row of rows) {
        const language = row.locale === 'ru' ? 'ru-RU' : 'en-US';
        const { title, short, description } = row.fields;
        const listing = base + '/listings/' + language;
        const method = existing.listings?.some(item => item.language === language) ? 'PATCH' : 'PUT';
        await call(listing, method, { language, title, shortDescription: short, fullDescription: description });
        const assets = async (type: string, images: Image[]) => {
            const endpoint = listing + '/' + type;
            const current = await call<{ images?: { sha256: string }[] }>(endpoint);
            const old = current.images ?? [];
            if (!old.every((image, i) => images[i] &&
                createHash('sha256').update(images[i]!.bytes).digest('hex') === image.sha256)) {
                throw new Error('В Play другая графика · ' + language + '/' + type);
            }
            for (const image of images.slice(old.length)) {
                await request(host + 'upload/' + path + endpoint + '?uploadType=media', 'POST',
                    new Uint8Array(image.bytes), { Authorization: 'Bearer ' + token, 'Content-Type': 'image/png' });
            }
        };
        if (row.locale === 'ru') {
            for (const [type, name] of [['icon', 'icon.png'], ['featureGraphic', 'feature.png']] as const) {
                await assets(type, [{ name, bytes: readFileSync(join(out, row.key, 'play', name)) }]);
            }
        }
        await assets('phoneScreenshots', files(out, row, 'phone'));
    }
    console.log(rows[0]!.key, 'Play · RU/EN · тексты и снимки загружены во временную сессию');
    await call(base + ':validate', 'POST');
    return 'Play · временная проверка до ' + expiresAt +
        ' · без сохранения в консоли';
}

const ruApi = 'https://public-api-m.rustore.ru/public/';

async function ruStoreToken() {
    if (!process.env.RUSTORE_KEY_ID && !process.env.RUSTORE_KEY_FILE) return requireValue('RUSTORE_TOKEN');
    const keyId = requireValue('RUSTORE_KEY_ID');
    const key = createPrivateKey({ key: Buffer.from(readFileSync(requireValue('RUSTORE_KEY_FILE'), 'utf8'), 'base64'),
        type: 'pkcs8', format: 'der' });
    if (key.asymmetricKeyType !== 'rsa') throw new Error('RuStore · нужен ключ RSA');
    const timestamp = utcNow();
    const signature = sign('RSA-SHA512', Buffer.from(keyId + timestamp), key).toString('base64');
    const response = await request(ruApi + 'auth/', 'POST', JSON.stringify({ keyId, timestamp, signature }),
        { 'Content-Type': 'application/json' });
    const auth = await response.json() as { code: string; body?: { jwe?: string } };
    if (auth.code !== 'OK' || !auth.body?.jwe) throw new Error('RuStore · не удалось получить токен');
    return auth.body.jwe;
}

async function rustore(out: string, rows: Row[]) {
    const row = rows.find(r => r.locale === 'ru')!;
    if (!row.ruStoreId || !/^[1-9]\d*$/.test(row.ruStoreId)) throw new Error('RuStore · укажите ruStoreId в профиле приложения');
    const id = requireValue('RUSTORE_DRAFT_' + row.key.toUpperCase());
    if (!/^[1-9]\d*$/.test(id) || id === row.ruStoreId) throw new Error('RuStore · нужен ID черновика версии');
    const token = await ruStoreToken();
    const path = '/application/' + row.appId + '/version/' + id;
    async function call<T>(suffix = '', data?: object) {
        const file = data instanceof FormData;
        const headers: Record<string, string> = { 'Public-Token': token };
        if (!file) headers['Content-Type'] = 'application/json';
        const response = await request(ruApi + (file ? 'v1' : 'v2') + path + suffix,
            file ? 'POST' : data ? 'PATCH' : 'GET', file ? data : JSON.stringify(data), headers);
        const result = await response.json() as { code: string; body: T };
        if (result.code !== 'OK') throw new Error('RuStore · ' + result.code);
        return result.body;
    }
    const { title, short, description } = row.fields;
    const fields = { appName: title, shortDescription: short, fullDescription: description };
    async function readDraft() {
        const draft = await call<{ appId: number; versionStatus: string; versionId: number; testingType?: string }
            & Partial<typeof fields>>();
        if (String(draft.appId) !== row.ruStoreId || String(draft.versionId) !== id ||
            draft.versionStatus !== 'DRAFT' || draft.testingType !== 'PRODUCTION') {
            throw new Error('RuStore · нужен релизный черновик выбранного приложения (PRODUCTION, DRAFT)');
        }
        return draft;
    }
    const matches = (draft: Partial<typeof fields>) => draft.appName === title &&
        draft.shortDescription === short && draft.fullDescription === description;
    const draft = await readDraft();
    const list = async () => (await call<{ content: { type: string; ordinal: number }[] }>(
        '/image/screenshot?size=20&page=0')).content.filter(i => i.type === 'SCREENSHOT');
    const existing = await list();
    const images = existing.length ? [] : files(out, row, 'phone');
    if (!matches(draft)) {
        await call('', fields);
        if (!matches(await readDraft())) throw new Error('RuStore · проверьте сохранение текста');
    }
    if (existing.length) return 'черновик RuStore · RU · текст проверен, снимки оставлены без изменений: ' + existing.length;
    for (const [ordinal, image] of images.entries()) {
        const form = new FormData();
        form.append('file', new Blob([new Uint8Array(image.bytes)], { type: 'image/png' }), image.name);
        await call('/image/screenshot/PORTRAIT/' + ordinal, form);
    }
    if ((await list()).length !== images.length) throw new Error('RuStore · проверьте снимки');
    return 'черновик RuStore · RU · английский комплект сохранён локально';
}

export async function stageDrafts(out: string, rows: Row[], selection: string) {
    const stores = new Set(selection.split(','));
    for (const store of stores) {
        if (!rows.some(row => row.store === store)) throw new Error('ASO_DRAFT · недоступный магазин ' + store);
    }
    const errors = [];
    for (const product of new Set(rows.map(r => r.key))) {
        for (const [store, upload] of Object.entries({ apple, play, rustore })) {
            const selected = rows.filter(row => row.key === product && row.store === store);
            if (!stores.has(store) || !selected.length) continue;
            try {
                console.log(product, await upload(out, selected));
            } catch (error) {
                errors.push(product + '/' + store + ' · ' + (error instanceof Error ? error.message : 'ошибка'));
            }
        }
    }
    if (errors.length) throw new Error(errors.join('\n'));
}
