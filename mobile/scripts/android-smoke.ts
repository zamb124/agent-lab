/** Install the catalog together. Run only on a disposable Android emulator. */
import assert from 'node:assert/strict';
import { execFileSync } from 'node:child_process';
import { join } from 'node:path';
import { setTimeout as delay } from 'node:timers/promises';
import { mobileProducts } from '../../scripts/build/mobile-links.ts';

const [serial, apkDir] = process.argv.slice(2);
if (!serial || !/^emulator-\d+$/.test(serial) || !apkDir) {
    throw new Error('Usage: node mobile/scripts/android-smoke.ts emulator-5554 /path/to/apks');
}
function adb(...args: string[]): string {
    return execFileSync('adb', ['-s', serial, ...args], { encoding: 'utf8', timeout: 60_000 }).trim();
}
const profiles = Object.entries(mobileProducts());
assert.equal(adb('shell', 'getprop', 'ro.kernel.qemu'), '1', 'Expected an Android emulator');
assert.equal(adb('shell', 'getprop', 'sys.boot_completed'), '1', 'Emulator not ready');

for (const [key, product] of profiles) {
    assert.match(adb('install', join(apkDir, key + '.apk')), /Success/);
    assert.match(adb('shell', 'pm', 'path', product.android), /^package:/);
    console.log('Installed', product.android);
}

// Query each package explicitly. A debug key cannot prove Play's domain ownership.
const cases = new Map<string, string>();
for (const [, product] of profiles) {
    for (const host of product.domains) {
        for (const root of product.links) {
            cases.set('https://' + host + root, product.android);
            if (root === '/') continue;
            cases.set('https://demo.' + host + root + '/details', product.android);
            cases.set('https://' + host + root + '/', product.android);
        }
        for (const path of ['/login', '/api', '/auth/callback/apple', '/frontend/api/auth/login/mobile/complete', '/flows-other']) {
            cases.set('https://' + host + path, '');
        }
        cases.set('http://' + host + product.entry, '');
        cases.set('https://' + host + '.invalid' + product.entry, '');
    }
}
function view(url: string, pkg: string): string[] {
    assert.match(url, /^https?:\/\/[a-z0-9./-]+$/);
    assert.match(pkg, /^[a-zA-Z][a-zA-Z0-9_.]*$/);
    return ['-a', 'android.intent.action.VIEW', '-c', 'android.intent.category.BROWSABLE', '-d', url, '-p', pkg];
}
for (const [url, expected] of cases) {
    for (const [, product] of profiles) {
        const pkg = product.android;
        const result = adb('shell', 'cmd', 'package', 'query-activities', '--components', ...view(url, pkg));
        assert.doesNotMatch(result, /Error|Exception|Unknown command/i);
        const handlers = result.split(/\r?\n/).filter(line => line.trim().startsWith(pkg + '/'));
        assert.equal(handlers.length, expected === pkg ? 1 : 0, `${url} → ${pkg}: ${result}`);
    }
}
console.log('Verified', cases.size, 'URLs against', profiles.length, 'installed packages');

for (const [, product] of profiles) {
    const pkg = product.android;
    const url = 'https://' + product.domains[0] + product.entry;
    let pid = '';
    for (const phase of ['cold', 'warm']) {
        const result = adb('shell', 'am', 'start', '-W', ...view(url, pkg));
        assert.match(result, /Status: ok/, result);
        await delay(2000);
        const running = adb('shell', 'pidof', pkg);
        assert.match(running, /^\d+$/);
        if (pid) assert.equal(running, pid, 'Process restarted on warm launch');
        pid = running;
        const activity = adb('shell', 'dumpsys', 'activity', 'activities').split('\n')
            .find(line => /topResumedActivity|mResumedActivity/.test(line));
        assert.ok(activity?.includes(pkg + '/'), `${pkg} not in foreground: ${activity}`);
        console.log('Verified', phase, url, pkg);
    }
}
