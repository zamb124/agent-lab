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
            const sources = platform === 'ios'
                ? ['ios/App/App/TimerSignal.swift', 'ios/App/App/TimerLedger.swift']
                : ['android/app/src/main/java/io/linnex/app/TimerVersions.java'];
            for (const source of sources) {
                assert.equal(read(source), readFileSync(join(import.meta.dirname, '..', source), 'utf8'));
            }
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
            const nativeDependencies = platform === 'android'
                ? read('android/app/build.gradle') + read('android/app/src/main/AndroidManifest.xml')
                : read('ios/App/App.xcodeproj/project.pbxproj') + read('ios/App/App/App.entitlements');
            assert.doesNotMatch(nativeDependencies + read('package.json'),
                /com\.android\.(?:billingclient|vending\.BILLING)|StoreKit|com\.apple\.developer\.in-app-payments|RevenueCat|in-app-purchase/i);
            assert.equal(config.appName, name);
            assert.equal(config.appId, platform === 'ios' ? ios : android);
            const shell = config.plugins.LinnexShell;
            const start = new URL(shell.entry);
            assert.equal(config.server.url, undefined);
            assert.equal(config.plugins.SplashScreen, undefined);
            assert.equal(config.plugins.SystemBars.style, 'DARK');
            assert.equal(config[platform].overrideUserAgent, undefined);
            assert.ok(shell.timeoutMs > shell.retryMs && shell.retryMs > shell.progressMs && shell.progressMs > 0);
            assert.equal(shell.retryMs, 8000);
            assert.equal(shell.retryTitle, 'Повторить');
            assert.ok(shell.retryMinHeight >= 48);
            assert.equal(shell.retryIconGap, 8);
            for (const key of ['loadingTitle', 'slowTitle', 'slowHint', 'failedTitle', 'connectionHint']) {
                assert.equal(typeof shell[key], 'string', key);
                assert.ok(shell[key].trim(), key);
            }
            assert.notEqual(shell.failedTitle, shell.slowTitle);
            if (platform === 'android') assert.ok(read('android/app/src/main/res/drawable/ic_retry.xml').includes('<vector'));
            const bootstrap = read('www/index.html');
            assert.ok(bootstrap.includes(JSON.stringify(start.href)));
            assert.doesNotMatch(bootstrap, /__[A-Z_]+__|<progress\b/);
            assert.deepEqual([...bootstrap.matchAll(/<link rel="preconnect" href="([^"]+)">/g)].map(m => m[1]), [start.origin]);
            assert.deepEqual(config.server.allowNavigation.filter((host: string) => host.includes('google')), []);
            assert.equal(start.pathname, '/login');
            const script = bootstrap.split('<script>')[1].split('</script>')[0];
            for (const url of [undefined, 'https://demo.linnex.io/flows/', 'https://demo.linnex.io/flows/chat?thread=1', 'https://demo.linnex.io/networkle/', 'https://linnex.io/auth/callback/google', 'https://linnex.io/flows-alt', 'https://linnex.io.example.org/', 'http://linnex.io/']) {
                const destination = runInNewContext(script + '\nlaunchDestination(url)', { URL, url });
                if (!url) {
                    assert.equal(destination, start.href + '#linnex-resume');
                    continue;
                }
                const owned = url?.startsWith('https://demo.linnex.io/') && links.includes('/' + new URL(url).pathname.split('/')[1]);
                if (owned && entry !== '/') {
                    const target = new URL(destination);
                    assert.equal(target.origin + target.pathname, 'https://demo.linnex.io/login');
                    assert.equal(target.searchParams.get('redirect_uri'), url);
                } else {
                    assert.equal(destination, owned ? url : start.href);
                }
            }
            for (const path of ['/dashboard/billing/topup', '/flows/checkout', '/networkle/%70ayment']) {
                assert.equal(runInNewContext(script + '\nlaunchDestination(url)', {
                    URL, url: 'https://demo.linnex.io' + path,
                }), start.href);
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
            const hosts = products[product].domains.flatMap(domain => [domain, '*.' + domain]);
            if (platform === 'ios') {
                const entitlements = read('ios/App/App/App.entitlements');
                assert.deepEqual(Array.from(entitlements.matchAll(/<string>applinks:([^<]+)<\/string>/g), m => m[1]), hosts);
                const project = read('ios/App/App.xcodeproj/project.pbxproj');
                assert.equal(project.split('PRODUCT_BUNDLE_IDENTIFIER = ' + ios + ';').length, 3);
                assert.equal(project.split('PRODUCT_BUNDLE_IDENTIFIER = ' + ios + '.NotificationService;').length, 3);
                assert.equal(project.split('PRODUCT_BUNDLE_IDENTIFIER = ' + ios + '.LiveTimer;').length, 3);
                assert.equal(config.ios.limitsNavigationsToAppBoundDomains, true);
                const bound = read('ios/App/App/Info.plist').split('<key>WKAppBoundDomains</key>')[1].split('</array>')[0];
                assert.deepEqual([...bound.matchAll(/<string>([^<]+)<\/string>/g)].map(m => m[1]),
                    ['localhost', ...config.server.allowNavigation.filter((host: string) => !host.startsWith('*.'))]);
                assert.ok(read('ios/App/App/Info.plist').includes('<key>NSSupportsLiveActivities</key>'));
                assert.equal(project.split('MARKETING_VERSION = 1.2.3;').length, 7);
                assert.equal(project.split('CURRENT_PROJECT_VERSION = 42;').length, 7);
                assert.ok(read('ios/App/App/Info.plist').includes('<string>' + name + '</string>'));
            } else {
                const gradle = read('android/app/build.gradle');
                assert.ok(gradle.includes('applicationId "' + android + '"'));
                assert.ok(gradle.includes('versionName "1.2.3"'));
                assert.ok(gradle.includes('versionCode 42'));
                assert.ok(read('android/app/src/main/res/values/strings.xml').includes('>' + name + '</string>'));
                const manifest = read('android/app/src/main/AndroidManifest.xml');
                assert.doesNotMatch(manifest,
                    /android\.permission\.(?:READ_MEDIA_\w+|READ_EXTERNAL_STORAGE|WRITE_EXTERNAL_STORAGE|MANAGE_EXTERNAL_STORAGE)/);
                assert.doesNotMatch(manifest, /pathPrefix="\/"|PRODUCT_LINKS/);
                assert.deepEqual(Array.from(manifest.matchAll(/android:host="([^"]+)"/g), m => m[1]), hosts);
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
    for (const path of ['/', '/worktracker/task', '/networkle', '/join/a']) assert.deepEqual(owners(path), ['linnex']);
    for (const path of ['/login', '/frontend/api/auth/login/mobile/complete', '/auth/callback/apple', '/flows-other']) {
        assert.deepEqual(owners(path), []);
    }
    const conflicting = structuredClone(products);
    conflicting.linnex.links.push('/flows');
    assert.throws(() => validateLinks(conflicting), /Duplicate link owner/);
});

test('both platforms use the same dotted product identifier', () => {
    for (const platform of ['ios', 'android']) {
        const example = structuredClone(products);
        example.agents[platform] = 'io.linnex.other.app';
        assert.throws(() => validateLinks(example), /Expected the same iOS and Android ID/);
    }
    const wrong = structuredClone(products);
    wrong.agents.ios = wrong.agents.android = 'io.linnex.other.app';
    assert.throws(() => validateLinks(wrong), /Expected the same iOS and Android ID/);
});

test('catalog validates future products, landing routes, service roots and artwork', () => {
    const example = structuredClone(products);
    example.calendar = {
        ...products.agents, name: 'Calendar', entry: '/calendar/', links: ['/calendar'], services: ['/calendar'],
        landing: ['/products/calendar'], ios: 'io.linnex.calendar.app', android: 'io.linnex.calendar.app', appStoreId: '123456789',
    };
    assert.throws(() => validateLinks(example), /Duplicate app ID for ruStoreId/);
    delete example.calendar.ruStoreId;
    assert.throws(() => validateLinks(example), /Duplicate app ID for auroraStoreId/);
    example.calendar.auroraStoreId = products.agents.ruStoreId;
    assert.throws(() => validateLinks(example), /Invalid store configuration/);
    delete example.calendar.auroraStoreId;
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


test('FCM test clients cannot be used in a release or replaced by default credentials', (t) => {
    const temp = mkdtempSync(join(tmpdir(), 'linnex-fcm-'));
    t.after(() => rmSync(temp, { recursive: true, force: true }));
    for (const product of Object.keys(products)) {
        for (const version of [[], ['1.2.3', '42']]) {
            assert.throws(() => execFileSync(process.execPath, [prepare, product, 'android', ...version], {
                env: { ...process.env, TMPDIR: temp, TEMP: temp, TMP: temp, LINNEX_SIM_PUSH: 'fcm',
                    PUSH_TEST_FCM_FILE: '', LINNEX_TEST_FIREBASE_DIR: version.length ? temp : '' },
                stdio: 'pipe',
            }), /Test FCM requires an unversioned build with dedicated clients/);
        }
    }
});

for (const [key, product] of Object.entries(products)) {
    if (!product.auroraStoreId) continue;
    test('Aurora launches ' + key + ' from the common offline bootstrap', t => {
        const temp = mkdtempSync(join(tmpdir(), 'aurora-test-'));
        t.after(() => rmSync(temp, { recursive: true, force: true }));
        const project = execFileSync(process.execPath, [prepare, key, 'aurora', '1.1.2', '42'], {
            encoding: 'utf8', env: { ...process.env, TMPDIR: temp, ANDROID_GOOGLE_SERVICES_JSON_BASE64: 'invalid' },
        }).trim();
        const read = (file: string) => readFileSync(join(project, 'aurora', file), 'utf8');
        const id = product.android;
        const settings = runInNewContext(read('qml/Profile.js') + '\nshell');
        assert.ok(settings.agent.includes('LinnexProduct/' + key + ' LinnexAurora/1'));
        assert.equal(settings.bootstrap, readFileSync(join(project, 'www/index.html'), 'utf8'));
        assert.doesNotMatch(settings.bootstrap, /__[A-Z_]+__/);
        let opened = '';
        const script = [...settings.bootstrap.matchAll(/<script>([\s\S]*?)<\/script>/g)].map(m => m[1]).join('\n');
        runInNewContext(script, { URL, window: {}, location: { replace: (url: string) => { opened = url; } } });
        const start = new URL(opened);
        assert.equal(start.origin, settings.origin);
        assert.equal(start.pathname, '/login');
        assert.equal(start.hash, '#linnex-resume');
        assert.equal(start.searchParams.get('redirect_uri'), product.entry === '/' ? null : settings.origin + product.entry);
        const desktop = read(id + '.desktop');
        assert.ok(desktop.includes('Name=' + product.name + '\n'));
        assert.ok(desktop.includes('Exec=/usr/bin/' + id + ' %u'));
        assert.ok(desktop.includes('MimeType=x-scheme-handler/' + id + ';'));
        assert.ok(read('main.cpp').includes(id + '://login?ticket='));
        const spec = read('rpm/' + id + '.spec');
        assert.ok(spec.includes('Version: 1.1.2\nRelease: 42'));
        assert.ok(spec.includes('%defattr(644,root,root,755)\n%{_datadir}/%{name}'));
        const pro = read(id + '.pro');
        assert.equal(pro.split('\n')[0], 'TARGET = ' + id);
        const sizes = [86, 108, 128, 172];
        assert.equal(pro.match(/^AURORAAPP_ICONS = (.+)$/m)?.[1], sizes.map(n => n + 'x' + n).join(' '));
        for (const size of sizes) {
            const png = readFileSync(join(project, 'aurora/icons', size + 'x' + size, id + '.png'));
            assert.deepEqual([png.readUInt32BE(16), png.readUInt32BE(20)], [size, size]);
        }
        for (const file of ['ios', 'android', 'node_modules', 'capacitor.config.json']) {
            assert.ok(!existsSync(join(project, file)));
        }
        const runner = join(import.meta.dirname, 'aurora.sh');
        assert.throws(() => execFileSync('bash', [runner, '1.1.2', '42'], {
            cwd: project, env: { ...process.env, HOME: temp, AURORA_TEST: '0' }, stdio: 'pipe',
        }), /developer-cert.pem/);
    });
}

test('Aurora cannot enter another store upload path', () => {
    for (const [mode, draft] of [['internal', ''], ['build', 'rustore'], ['rustore', '']]) {
        assert.throws(() => execFileSync('bash', [join(import.meta.dirname, 'internal.sh'),
            'agents', 'aurora', '1.1.2', '1', mode], {
            env: { ...process.env, ASO_DRAFT: draft }, stdio: 'pipe',
        }), /Авроры/);
    }
});
