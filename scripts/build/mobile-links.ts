import { readFileSync } from 'node:fs';

export type Product = {
    name: string; entry: string; ios: string; android: string;
    icon: string; domains: string[]; appStoreId: string; ruStoreId?: string; landing: string[]; services: string[]; stores: string[];
    links: string[]; appleTeam: string; playSha256: string;
    push: { routes: string[]; provider: string };
};

export function validateLinks(products: Record<string, Product>): void {
    const pages = new Set<string>();
    const owners = new Set<string>();
    for (const [key, profile] of Object.entries(products)) {
        const appId = key === 'linnex' ? 'io.linnex.app' : `io.linnex.${key}.app`;
        if (key === 'web' || !/^[a-z][a-z0-9]*$/.test(key) || profile.ios !== appId || profile.android !== appId) {
            throw new Error('Expected the same iOS and Android ID: ' + appId);
        }
        if (!/^[A-Z0-9]{10}$/.test(profile.appleTeam) || !/^(?:[A-F0-9]{2}:){31}[A-F0-9]{2}$/.test(profile.playSha256)) {
            throw new Error('Invalid signing identity for ' + key);
        }
        if (!/^[1-9]\d{5,15}$/.test(profile.appStoreId)
            || (profile.ruStoreId !== undefined && !/^[1-9]\d*$/.test(profile.ruStoreId))
            || !/^[a-z0-9_]+$/.test(profile.icon)
            || !profile.domains.length || profile.domains.some(host => !/^(?:[a-z0-9-]+\.)+[a-z]{2,}$/.test(host))
            || profile.stores.some(store => !['apple', 'play', 'rustore'].includes(store))
            || new Set(profile.stores).size !== profile.stores.length) {
            throw new Error('Invalid store configuration for ' + key);
        }
        for (const page of profile.landing) {
            if (!/^\/(?:products\/[a-z0-9-]+)?$/.test(page) || pages.has(page)) throw new Error('Invalid landing: ' + page);
            pages.add(page);
        }
        for (const root of profile.services) {
            if (!profile.links.includes(root) || ['/', '/join', '/l', '/documentation'].includes(root)) {
                throw new Error('Invalid service: ' + root);
            }
        }
        for (const path of profile.links) {
            // Only top-level segments. A bare slash owns exactly the home page.
            if (!/^\/(?:[a-z][a-z0-9-]*)?$/.test(path) || ['/api', '/auth', '/login', '/frontend'].includes(path)) {
                throw new Error('Invalid public link root: ' + path);
            }
            if (owners.has(path)) throw new Error('Duplicate link owner: ' + path);
            owners.add(path);
        }
        if (!profile.links.includes('/' + profile.entry.split('/')[1])) throw new Error('Unowned entry: ' + key);
    }
    const ids = Object.values(products).map(profile => profile.appStoreId);
    if (new Set(ids).size !== ids.length) throw new Error('Duplicate app ID for appStoreId');
    const ruIds = Object.values(products).map(profile => profile.ruStoreId).filter(Boolean);
    if (new Set(ruIds).size !== ruIds.length) throw new Error('Duplicate app ID for ruStoreId');
}

export function mobileProducts(): Record<string, Product> {
    const products: Record<string, Product> = JSON.parse(readFileSync(
        new URL('../../mobile/config/products.json', import.meta.url), 'utf8',
    ));
    validateLinks(products);
    return products;
}

export function linkPatterns(product: Product): string[] {
    return product.links.flatMap(root => root === '/' ? [root] : [root, root + '/*']);
}

export function associations() {
    const profiles = Object.values(mobileProducts());
    return {
        'apple-app-site-association': { applinks: { details: profiles.map(profile => ({
            appIDs: [profile.appleTeam + '.' + profile.ios],
            components: linkPatterns(profile).map(path => ({ '/': path })),
        })) } },
        'assetlinks.json': profiles.map(profile => ({
            relation: ['delegate_permission/common.handle_all_urls'],
            target: { namespace: 'android_app', package_name: profile.android, sha256_cert_fingerprints: [profile.playSha256] },
        })),
    };
}
