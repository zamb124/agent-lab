// One clean native project per invocation. Never copy local signing files or generated builds.
import { execFileSync } from 'node:child_process';
import { copyFileSync, existsSync, mkdirSync, mkdtempSync, readFileSync, writeFileSync } from 'node:fs';
import { homedir, tmpdir } from 'node:os';
import { dirname, join, resolve } from 'node:path';

import { prepareAurora } from './aurora.ts';
import { isMobilePaymentPath } from '../../core/frontend/static/lib/utils/mobile-product.ts';
import { linkPatterns, mobileProducts } from '../../scripts/build/mobile-links.ts';

const root = resolve(import.meta.dirname, '..');
const [product, platform, version, build] = process.argv.slice(2);
const products = mobileProducts();
for (const [key, profile] of Object.entries(products)) {
    const push = profile.push;
    if (!push || !/^[a-z][a-z0-9_-]*$/.test(push.provider) || !Array.isArray(push.routes)
        || !push.routes.every(route => /^(?:\*|[a-z][a-z0-9_]*\/(?:\*|[a-z][a-z0-9_]*))$/.test(route))) {
        throw new Error('Invalid push profile for ' + key);
    }
}
const spec = product && Object.hasOwn(products, product) ? products[product] : undefined;
if (!spec || (platform !== 'ios' && platform !== 'android' && platform !== 'aurora')) {
    throw new Error('Usage: node mobile/scripts/prepare.ts <product> <ios|android|aurora> [version build]');
}
const versioned = version !== undefined || build !== undefined;
if (versioned && (!version || !build || !/^\d+\.\d+\.\d+$/.test(version) || !/^[1-9]\d*$/.test(build) || Number(build) > 2100000000)) {
    throw new Error('Expected a numeric version and build, e.g. 1.0.0 42');
}
const id = spec.android; // validateLinks enforces a single package name across platforms.
if (!/^\/(?:[a-z0-9-]+\/)*$/.test(spec.entry) || !/^[a-zA-Z0-9 -]+$/.test(spec.name)) {
    throw new Error('Expected a local entry path and a product name');
}
const out = mkdtempSync(join(tmpdir(), 'linnex-' + product + '-' + platform + '-'));
function copy(source: string, dest: string) {
    mkdirSync(dirname(join(out, dest)), { recursive: true });
    copyFileSync(join(root, source), join(out, dest));
}
function projectFiles(path: string, includeNewSources = false) {
    const flags = includeNewSources ? ['--cached', '--others', '--exclude-standard'] : [];
    const files = execFileSync('git', ['ls-files', ...flags, '-z', '--', path], { cwd: root, encoding: 'utf8' });
    return files.split('\0').filter(file => file && (!includeNewSources || existsSync(join(root, file))));
}
const config = JSON.parse(readFileSync(join(root, 'capacitor.config.json'), 'utf8'));
config.appId = id;
config.appName = spec.name;

const verified = spec.domains.flatMap(host => [host, '*.' + host]);
if (verified.some(host => !config.server.allowNavigation.includes(host))) throw new Error('Domain outside shell');
const target = new URL(spec.entry, config.plugins.LinnexShell.origin);
// A cold request to a private page redirects to the public home and loses the path.
const start = new URL('/login', target);
if (spec.entry !== '/') start.searchParams.set('redirect_uri', target.href);
copy('www/index.html', 'www/index.html');
const bootstrap = join(out, 'www/index.html');
writeFileSync(bootstrap, readFileSync(bootstrap, 'utf8').replace('__START_URL__', start.href).replace('__PRODUCT__', spec.name)
    .replace('__ENTRY_ORIGIN__', start.origin)
    // The initial document runs offline before the platform bundle loads.
    .replace('__PAYMENT_PATH__', () => isMobilePaymentPath.toString())
    .replace('__LINK_ROOTS__', JSON.stringify(spec.links))
    .replace('__HOSTS__', JSON.stringify(spec.domains)));
config.plugins.LinnexShell.entry = start.href;
if (platform === 'aurora') {
    if (!version || !build || !spec.auroraStoreId) throw new Error('Aurora requires a version, build and RuStore card');
    prepareAurora(out, product, spec, version, build, config, start);
    console.log(out);
    process.exit(0);
}
config[platform].appendUserAgent += ' LinnexProduct/' + product;
// Only source files may be added before staging. Never copy local credentials or generated builds.
const sourceRoot = platform === 'ios' ? 'ios/App/App/' : 'android/app/src/';
const suffix = platform === 'ios' ? '.swift' : '.java';
const nativeFiles = [
    ...projectFiles(platform).filter(file => !file.startsWith(sourceRoot) || !file.endsWith(suffix)),
    ...projectFiles(':(glob)' + sourceRoot + '**/*' + suffix, true),
];
for (const file of ['package.json', 'package-lock.json', ...nativeFiles]) {
    copy(file, file);
}
// A native shell without Firebase must never call FirebaseMessaging.getInstance().
const testFcm = platform === 'android' && process.env.LINNEX_SIM_PUSH === 'fcm' && !process.env.PUSH_TEST_FCM_FILE;
const firebaseRoot = testFcm ? process.env.LINNEX_TEST_FIREBASE_DIR : join(homedir(), '.android-keys');
if (!firebaseRoot || (testFcm && (versioned || process.env.ANDROID_GOOGLE_SERVICES_JSON_BASE64))) {
    throw new Error('Test FCM requires an unversioned build with dedicated clients');
}
const localFirebase = join(firebaseRoot, id, 'google-services.json');
const firebase = process.env.ANDROID_GOOGLE_SERVICES_JSON_BASE64
    || (platform === 'android' && process.env.LINNEX_LOCAL_FIREBASE === '1' && existsSync(localFirebase)
        ? readFileSync(localFirebase, 'base64') : undefined);
if (platform === 'android' && !firebase && process.env.REQUIRE_PUSH === '1') {
    throw new Error('Missing google-services.json for ' + id);
}
if (platform === 'android' && firebase) {
    const bytes = Buffer.from(firebase, 'base64');
    const services = JSON.parse(bytes.toString('utf8'));
    type Client = { client_info?: { android_client_info?: { package_name?: string } } };
    if (!services.project_info?.project_number || !Array.isArray(services.client)
        || !services.client.some((c: Client) => c.client_info?.android_client_info?.package_name === id)) {
        throw new Error('google-services.json has no Firebase client for ' + id);
    }
    writeFileSync(join(out, 'android/app/google-services.json'), bytes, { mode: 0o600 });
    config.android.appendUserAgent += ' LinnexFCM/1 LinnexRichPush/1';
}
writeFileSync(join(out, 'capacitor.config.json'), JSON.stringify(config, null, 2) + '\n');

function replace(file: string, pattern: RegExp, value: string, count = 1) {
    const path = join(out, file);
    const text = readFileSync(path, 'utf8');
    if (text.match(pattern)?.length !== count) throw new Error('Check native template: ' + file);
    writeFileSync(path, text.replace(pattern, value));
}
if (platform === 'ios') {
    const hosts = new Set<string>([config.server.hostname ?? 'localhost',
        ...config.server.allowNavigation.map((host: string) => host.replace(/^\*\./, ''))]);
    if (hosts.size > 10 || [...hosts].some(host => !/^[a-z0-9.-]+$/.test(host))) {
        throw new Error('Invalid WKAppBoundDomains');
    }
    replace('ios/App/App/Info.plist', /<!-- APP_BOUND_DOMAINS -->/g,
        [...hosts].map(host => '<string>' + host + '</string>').join('\n\t\t'));
    const domains = verified.map((host: string) => '<string>applinks:' + host + '</string>');
    replace('ios/App/App/App.entitlements', /<!-- PRODUCT_DOMAINS -->/g, domains.join('\n\t\t'));
    const project = 'ios/App/App.xcodeproj/project.pbxproj';
    replace(project, /DEVELOPMENT_TEAM = [^;]+;/g, 'DEVELOPMENT_TEAM = ' + spec.appleTeam + ';', 2);
    replace(project, /PRODUCT_BUNDLE_IDENTIFIER = io\.linnex\.app(\.(?:NotificationService|LiveTimer))?;/g,
        'PRODUCT_BUNDLE_IDENTIFIER = ' + id + '$1;', 6);
    if (versioned) {
        replace(project, /MARKETING_VERSION = [^;]+;/g, 'MARKETING_VERSION = ' + version + ';', 6);
        replace(project, /CURRENT_PROJECT_VERSION = [^;]+;/g, 'CURRENT_PROJECT_VERSION = ' + build + ';', 6);
    }
    replace('ios/App/App/Info.plist', /(<key>CFBundleDisplayName<\/key>\s*<string>)[^<]+/g, '$1' + spec.name);
} else {
    // Keep the Java namespace shared. Only the installed application ID varies.
    const gradle = 'android/app/build.gradle';
    replace(gradle, /applicationId "[^"]+"/g, 'applicationId "' + id + '"');
    if (versioned) {
        replace(gradle, /versionName "[^"]+"/g, 'versionName "' + version + '"');
        replace(gradle, /versionCode \d+/g, 'versionCode ' + build);
    }
    const strings = 'android/app/src/main/res/values/strings.xml';
    replace(strings, /(<string name="(?:app_name|title_activity_main)">)[^<]+/g, '$1' + spec.name, 2);
    replace(strings, /(<string name="(?:package_name|custom_url_scheme)">)[^<]+/g, '$1' + id, 2);
    const statements = spec.domains.map(host => ({
        relation: ['delegate_permission/common.handle_all_urls'],
        target: { namespace: 'web', site: 'https://' + host },
    }));
    replace(strings, /<\/resources>/g, '    <string name="asset_statements" translatable="false">'
        + JSON.stringify(statements).replaceAll('"', '\\"') + '</string>\n</resources>');
    const paths = linkPatterns(spec).map(path => path.endsWith('/*')
        ? '<data android:pathPrefix="' + path.slice(0, -1) + '" />'
        : '<data android:path="' + path + '" />');
    const hosts = verified.map((host: string) => '<data android:host="' + host + '" />');
    replace('android/app/src/main/AndroidManifest.xml', /<!-- PRODUCT_LINKS -->/g,
        [...hosts, ...paths].join('\n                '));
}
const overlay = 'config/' + product + '/' + platform + '/';
for (const file of existsSync(join(root, overlay)) ? projectFiles(overlay, true) : []) {
    const relative = file.slice(overlay.length);
    if (!relative.endsWith('.png')) throw new Error('Expected a PNG: ' + file);
    copy(file, platform + '/' + relative);
}
console.log(out);
