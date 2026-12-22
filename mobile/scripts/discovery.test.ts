import assert from 'node:assert/strict';
import test from 'node:test';
import { mobileBrowser, mobilePage, ownsMobileLink, storeLink } from '../../core/frontend/static/lib/utils/mobile-product.ts';

const site = (path: string) => new URL(path, 'https://linnex.io');
test('product discovery is independent of app link ownership', () => {
    for (const path of ['/', '/en', '/en/products/networkle/', '/networkle', '/sync/chat']) {
        assert.equal(mobilePage(site(path))?.android, 'io.linnex.app');
    }
    for (const path of ['/products/agents', '/en/products/agents', '/flows/chat', 'https://org.linnex.io/flows/']) {
        assert.equal(mobilePage(site(path))?.android, 'io.linnex.agents.app');
    }
    for (const path of ['/products/linnex-agent', '/flows-alt', '/flows/api/data', '/flows/embed/token',
        '/join/code', '/login', '/auth', '/api', '/shop', '/networkle/checkout', 'https://linnex.io.example.com/']) {
        assert.equal(mobilePage(site(path)), undefined);
    }
    assert.equal(ownsMobileLink('agents', site('/flows')), true);
    assert.equal(ownsMobileLink('agents', site('/flows-other')), false);
    assert.equal(ownsMobileLink('agents', site('/networkle')), false);
    assert.equal(ownsMobileLink('linnex', site('/flows')), false);
    assert.equal(ownsMobileLink('agents', site('https://agents-lab.ru/flows')), false);
    assert.equal(ownsMobileLink('agents', site('https://test@linnex.io/flows')), false);
});

test('one installation action, no private path or query in the store URL', () => {
    const profile = mobilePage(site('/flows/private?token=secret'));
    assert.ok(profile);
    const all = ['apple', 'play', 'rustore'];
    for (const browser of ['desktop', 'shell', 'safari'] as const) assert.equal(storeLink(profile, browser, all, false), '');
    assert.equal(storeLink(profile, 'android', [], true), '');
    assert.equal(storeLink(profile, 'android', ['apple'], false), '');
    assert.equal(storeLink(profile, 'ios', all, false), 'https://apps.apple.com/app/id6849604780');
    assert.equal(storeLink(profile, 'android', all, false), 'https://play.google.com/store/apps/details?id=io.linnex.agents.app');
    assert.equal(storeLink(profile, 'android', ['rustore'], false), 'https://www.rustore.ru/catalog/app/io.linnex.agents.app');
    const intent = storeLink(profile, 'android', all, true);
    assert.match(intent, /^intent:\/\/linnex.io\/flows\/#Intent;scheme=https;package=io.linnex.agents.app;S.browser_fallback_url=/);
    assert.doesNotMatch(intent, /private|secret/);
});

test('iPad desktop mode, iOS browsers, native shells, laptop and Android', () => {
    assert.equal(mobileBrowser('Macintosh Version/18.0 Mobile Safari/604.1', 5), 'safari');
    assert.equal(mobileBrowser('Macintosh Version/18.0 Safari/604.1', 0), 'desktop');
    assert.equal(mobileBrowser('iPhone CriOS/120 Safari/604.1', 5), 'ios');
    assert.equal(mobileBrowser('Android Chrome/145 Mobile Safari/537', 5), 'android');
    assert.equal(mobileBrowser('Android Chrome/145 Linnex/1', 5), 'shell');
    assert.equal(mobileBrowser('iPhone AppleWebKit/605.1.15 Mobile/15', 5), 'shell');
});

test('native entry points keep billing history but exclude checkout and top-ups', () => {
    assert.equal(ownsMobileLink('linnex', site('/dashboard/billing')), true);
    for (const [product, root] of [['agents', '/flows'], ['linnex', '/dashboard']]) {
        for (const tail of ['/checkout', '/billing/topup', '/payments/create', '/%70ayment', '/Checkout/1']) {
            const target = site(root + tail);
            assert.equal(ownsMobileLink(product, target), false);
            assert.equal(mobilePage(target), undefined);
        }
    }
});
