import { associations, linkPatterns, mobileProducts, validateLinks } from '../../scripts/build/mobile-links.ts';
import assert from 'node:assert/strict';
import { execFileSync } from 'node:child_process';
import { existsSync, mkdtempSync, readFileSync, rmSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import test from 'node:test';
import { runInNewContext } from 'node:vm';

const prepare = join(import.meta.dirname, 'prepare.ts');
const products = mobileProducts();
for (const [product, { name, ios, android, entry, links }] of Object.entries(products)) {
    for (const platform of ['ios', 'android']) {
        test(product + ' ' + platform, async (t) => {
            const temp = mkdtempSync(join(tmpdir(), 'mobile-test-'));
            t.after(() => rmSync(temp, { recursive: true, force: true }));
            const work = execFileSync(process.execPath, [prepare, product, platform, '1.2.3', '42'], {
                env: { ...process.env, ANDROID_GOOGLE_SERVICES_JSON_BASE64: '', REQUIRE_PUSH: '0', TMPDIR: temp, TEMP: temp, TMP: temp },
                encoding: 'utf8',
            }).trim();
            const read = (file: string) => readFileSync(join(work, file), 'utf8');
            const config = JSON.parse(read('capacitor.config.json'));
            assert.ok(config[platform].appendUserAgent.includes('LinnexProduct/' + product));
            // A route can update before i18n renders the dialog. Both shells must keep
            // the recovery controls available if the brand request failed.
            const controller = read(platform === 'ios'
                ? 'ios/App/App/ShellController.swift'
                : 'android/app/src/main/java/io/linnex/app/MainActivity.java');
            const frame = controller.match(/evaluateJava[Ss]cript\("([^"]+)"/)?.[1];
            assert.ok(frame);
            for (const brand of [undefined, { platformName: name }]) {
                const result = runInNewContext(frame, {
                    window: { __PLATFORM_BRAND__: brand },
                    document: { documentElement: { dataset: { linnexFrame: 'current' } } },
                });
                assert.equal(result, brand ? 'current' : undefined);
            }
            assert.equal(config.appName, name);
            assert.equal(config.appId, platform === 'ios' ? ios : android);
            const shell = config.plugins.LinnexShell;
            const start = new URL(shell.entry);
            assert.equal(config.server.url, undefined);
            assert.equal(config.plugins.SplashScreen, undefined);
            assert.equal(config.plugins.SystemBars.style, 'DARK');
            assert.equal(config[platform].overrideUserAgent, undefined);
            assert.ok(shell.timeoutMs > shell.retryMs && shell.retryMs > shell.progressMs && shell.progressMs > 0);
            assert.ok(read('www/index.html').includes(JSON.stringify(start.href)));
            assert.doesNotMatch(read('www/index.html'), /__[A-Z_]+__/);
            assert.deepEqual(config.server.allowNavigation.filter((host: string) => host.includes('google')), []);
            assert.equal(start.pathname, '/login');
            const script = read('www/index.html').split('<script>')[1].split('</script>')[0];
            for (const url of [undefined, 'https://demo.linnex.io/flows/', 'https://demo.linnex.io/flows/chat?thread=1', 'https://demo.linnex.io/crm/', 'https://linnex.io/auth/callback/google', 'https://linnex.io/flows-alt', 'https://linnex.io.example.org/', 'http://linnex.io/']) {
                const navigations: string[] = [];
                const App = { getLaunchUrl: async () => url ? { url } : undefined };
                await runInNewContext(script, {
                    URL, window: { Capacitor: { Plugins: { App } } },
                    location: { replace: (value: string) => navigations.push(value) },
                });
                const owned = url?.startsWith('https://demo.linnex.io/') && links.includes('/' + new URL(url).pathname.split('/')[1]);
                if (owned && entry !== '/') {
                    const target = new URL(navigations[0]);
                    assert.equal(navigations.length, 1);
                    assert.equal(target.origin + target.pathname, 'https://demo.linnex.io/login');
                    assert.equal(target.searchParams.get('redirect_uri'), url);
                } else {
                    assert.deepEqual(navigations, [owned ? url : start.href]);
                }
            }
            assert.equal(start.searchParams.get('redirect_uri'), entry !== '/' ? start.origin + entry : null);
            assert.equal(existsSync(join(work, 'android/app/google-services.json')), false);
            const icon = platform === 'ios'
                ? 'ios/App/App/Assets.xcassets/AppIcon.appiconset/AppIcon-512@2x.png'
                : 'android/app/src/main/res/mipmap-xxxhdpi/ic_launcher_foreground.png';
            const mobile = join(import.meta.dirname, '..');
            const overlay = join(mobile, 'config', product);
            const assets = existsSync(join(overlay, icon)) ? overlay : mobile;
            assert.deepEqual(readFileSync(join(work, icon)), readFileSync(join(assets, icon)));
            if (platform === 'ios') {
                const entitlements = read('ios/App/App/App.entitlements');
                assert.doesNotMatch(entitlements, /humanetic|agents-lab/);
                for (const host of products[product].domains.flatMap(domain => [domain, '*.' + domain])) assert.ok(entitlements.includes('applinks:' + host + '<'));
                const project = read('ios/App/App.xcodeproj/project.pbxproj');
                assert.equal(project.split('PRODUCT_BUNDLE_IDENTIFIER = ' + ios + ';').length, 3);
                assert.ok(project.includes('MARKETING_VERSION = 1.2.3;'));
                assert.ok(project.includes('CURRENT_PROJECT_VERSION = 42;'));
                assert.ok(read('ios/App/App/Info.plist').includes('<string>' + name + '</string>'));
            } else {
                const gradle = read('android/app/build.gradle');
                assert.ok(gradle.includes('applicationId "' + android + '"'));
                assert.ok(gradle.includes('versionName "1.2.3"'));
                assert.ok(gradle.includes('versionCode 42'));
                assert.ok(read('android/app/src/main/res/values/strings.xml').includes('>' + name + '</string>'));
                const manifest = read('android/app/src/main/AndroidManifest.xml');
                assert.doesNotMatch(manifest, /pathPrefix="\/"|PRODUCT_LINKS/);
                assert.doesNotMatch(manifest, /humanetic|agents-lab/);
                assert.match(manifest, /@string\/asset_statements/);
                assert.ok(read('android/app/src/main/res/values/strings.xml').includes('https://linnex.io'));
                const paths = Array.from(manifest.matchAll(/android:path(Prefix)?="([^"]+)"/g),
                    ([, prefix, path]) => prefix ? path + '*' : path);
                const details = associations()['apple-app-site-association'].applinks.details;
                assert.deepEqual(paths, details.find(d => d.appIDs[0].endsWith('.' + ios)).components.map(c => c['/']));
            }
        });
    }
}

test('FCM enabled only for the package in google-services.json', (t) => {
    const temp = mkdtempSync(join(tmpdir(), 'mobile-fcm-'));
    t.after(() => rmSync(temp, { recursive: true, force: true }));
    const services = {
        project_info: { project_number: '123' },
        client: [{ client_info: { android_client_info: { package_name: 'io.linnex.agents.app' } } }],
    };
    const build = (product: string) => execFileSync(process.execPath, [prepare, product, 'android'], {
        env: { ...process.env, TMPDIR: temp, TEMP: temp, TMP: temp,
            ANDROID_GOOGLE_SERVICES_JSON_BASE64: Buffer.from(JSON.stringify(services)).toString('base64') },
        encoding: 'utf8', stdio: 'pipe',
    }).trim();
    const work = build('agents');
    assert.deepEqual(JSON.parse(readFileSync(join(work, 'android/app/google-services.json'), 'utf8')), services);
    assert.match(JSON.parse(readFileSync(join(work, 'capacitor.config.json'), 'utf8')).android.appendUserAgent, /LinnexFCM\/1/);
    assert.throws(() => build('linnex'), /no Firebase client for io.linnex.app/);
});

test('joint installation has exactly one owner per link and none for login or APIs', () => {
    const owners = (path: string) => Object.keys(products).filter(key => linkPatterns(products[key]).some(rule =>
        rule.endsWith('*') ? path.startsWith(rule.slice(0, -1)) : path === rule));
    for (const path of ['/flows', '/flows/', '/flows/chat/123']) assert.deepEqual(owners(path), ['agents']);
    for (const path of ['/', '/worktracker/task', '/crm', '/join/a']) assert.deepEqual(owners(path), ['linnex']);
    for (const path of ['/login', '/frontend/api/auth/login/mobile/complete', '/auth/callback/apple', '/flows-other']) {
        assert.deepEqual(owners(path), []);
    }
    const conflicting = structuredClone(products);
    conflicting.linnex.links.push('/flows');
    assert.throws(() => validateLinks(conflicting), /Duplicate link owner/);
});

test('catalog validates future products, landing routes, service roots and artwork', () => {
    const example = structuredClone(products);
    example.calendar = {
        ...products.agents, name: 'Calendar', entry: '/calendar/', links: ['/calendar'], services: ['/calendar'],
        landing: ['/products/calendar'], ios: 'io.example.calendar', android: 'io.example.calendar', appStoreId: '123456789',
    };
    validateLinks(example);
    example.calendar.landing = ['/products/agents'];
    assert.throws(() => validateLinks(example), /Invalid landing/);
    example.calendar.landing = [];
    example.calendar.services = ['/flows'];
    assert.throws(() => validateLinks(example), /Invalid service/);
    example.calendar.services = [];
    example.calendar.appStoreId = products.linnex.appStoreId;
    assert.throws(() => validateLinks(example), /Duplicate app ID/);
    const root = join(import.meta.dirname, '../..');
    const routes = readFileSync(join(root, 'apps/frontend/ui/app/frontend-routes.ts'), 'utf8');
    for (const profile of Object.values(products)) {
        for (const page of profile.landing) {
            assert.ok(routes.includes("path: '" + page.slice(1) + "'"), page);
        }
        assert.ok(existsSync(join(root, 'core/frontend/static/assets/service_logos', profile.icon + '.svg')));
    }
});
