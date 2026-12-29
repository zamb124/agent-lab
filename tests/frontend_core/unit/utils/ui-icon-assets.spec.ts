/// <reference types="node" />
/**
 * Каждое literal-имя иконки в UI обязано резолвиться в существующий SVG.
 *
 * Имя без ассета даёт 404 и пустое место в интерфейсе — молча, без ошибки в
 * коде. Так уже пропадали кнопки меню блока и панели форматирования редактора.
 */

import { describe, it, expect } from 'vitest';
import fs from 'node:fs';
import path from 'node:path';
import { FRONTEND_ROUTES } from '../../../../apps/frontend/ui/app/frontend-routes.js';
import { PLATFORM_SERVICES, productLogoSrc, serviceLogoSrc } from '@platform/lib/utils/platform-services-catalog.js';
import { LIB, ROOT, sourceFiles } from '../canon/sources.js';
import { listAvailableUiIcons, resolveFileIconBasename, resolveUiIconFile } from '@platform/lib/utils/file-icons.js';

const iconsDir = path.join(ROOT, 'core/frontend/static/assets/icons');
const fileIconsDir = path.join(iconsDir, 'files_icons');
const scanRoots = [LIB, path.join(ROOT, 'apps')];
const skip = new Set(['node_modules', 'vendor', 'ui-dist']);

/** Целый тег: `file-icon` может стоять и до, и после `name`. */
const ICON_TAG_RE = /<platform-icon\b([^>]*)>/gs;
const ICON_NAME_ATTR_RE = /\bname="([a-z0-9_-]+)"/;
/** Литерал внутри выражения `name={...}` / `name=${...}`: name=${busy ? 'loader' : 'save'}. */
const ICON_NAME_EXPR_RE = /\bname=\$?\{([^}]*)\}/;
/** Литерал в позиции результата выражения: после ?, :, ||, &&, ?? — сравнения typeof x === '…' пропускаются. */
const ICON_NAME_EXPR_LITERAL_RE = /(?:[?:]|\|\||&&|\?\?)\s*'([a-z0-9_-]+)'/g;
/** `icon: 'foo'` в описаниях пунктов меню, вкладок и навигации — UI-иконки. */
const ICON_PROP_RE = /\bicon:\s*'([a-z0-9_-]+)'/g;

function collectIconUsages() {
    const usages = new Map<string, { kind: string; name: string; file: string }>();
    for (const root of scanRoots) {
        for (const file of sourceFiles(root, /\.[jt]s$/, skip)) {
            const bytes = fs.readFileSync(file);
            if (!bytes.includes('icon')) continue;
            const source = bytes.toString('utf8');
            const relative = path.relative(ROOT, file);

            ICON_TAG_RE.lastIndex = 0;
            let tagMatch = ICON_TAG_RE.exec(source);
            while (tagMatch !== null) {
                const attrs = tagMatch[1];
                if (attrs === undefined) {
                    break;
                }
                const nameMatch = ICON_NAME_ATTR_RE.exec(attrs);
                const name = nameMatch === null ? undefined : nameMatch[1];
                const exprMatch = name === undefined ? ICON_NAME_EXPR_RE.exec(attrs) : null;
                const names: string[] = [];
                if (name !== undefined) {
                    names.push(name);
                } else if (exprMatch !== null && exprMatch[1] !== undefined) {
                    ICON_NAME_EXPR_LITERAL_RE.lastIndex = 0;
                    let lit = ICON_NAME_EXPR_LITERAL_RE.exec(exprMatch[1]);
                    while (lit !== null) {
                        if (lit[1] !== undefined) names.push(lit[1]);
                        lit = ICON_NAME_EXPR_LITERAL_RE.exec(exprMatch[1]);
                    }
                }
                for (const iconName of names) {
                    const kind = /\bfile-icon\b/.test(attrs) ? 'file' : 'ui';
                    const key = `${kind}:${iconName}`;
                    if (!usages.has(key)) {
                        usages.set(key, { kind, name: iconName, file: relative });
                    }
                }
                tagMatch = ICON_TAG_RE.exec(source);
            }

            ICON_PROP_RE.lastIndex = 0;
            let propMatch = ICON_PROP_RE.exec(source);
            while (propMatch !== null) {
                const name = propMatch[1];
                if (name === undefined) {
                    break;
                }
                const key = `ui:${name}`;
                if (!usages.has(key)) {
                    usages.set(key, { kind: 'ui', name, file: relative });
                }
                propMatch = ICON_PROP_RE.exec(source);
            }
        }
    }
    return usages;
}

function resolveIconAssetPath(kind: string, name: string) {
    if (kind === 'file') {
        return path.join(fileIconsDir, `${resolveFileIconBasename(name)}.svg`);
    }
    return path.join(iconsDir, `${resolveUiIconFile(name)}.svg`);
}

describe('UI icons', () => {
    it('resolves every workspace and public product to a shipped service logo', () => {
        const products = FRONTEND_ROUTES.filter(route => route.path.startsWith('products/'))
            .map(route => route.path.slice('products/'.length));
        const sources = new Set([serviceLogoSrc('rag'), ...products.map(productLogoSrc)]);
        for (const service of PLATFORM_SERVICES) {
            const src = serviceLogoSrc(service.id);
            sources.add(src);
            if (service.productKey) {
                expect(products).toContain(service.productKey);
                expect(src).toBe(productLogoSrc(service.productKey));
            }
        }
        for (const src of sources) {
            expect(src).toMatch(/^\/static\/core\/assets\/service_logos\/[a-z_]+_logo\.svg$/);
            const svg = fs.readFileSync(path.join(iconsDir, '../service_logos', path.basename(src)), 'utf8');
            expect(svg, src).toContain('<svg');
            if (src !== serviceLogoSrc('frontend')) expect(svg, src).toContain('viewBox="0 0 64 64"');
        }
    });

    it('resolves every public name directly to a shipped icon', () => {
        for (const name of listAvailableUiIcons()) {
            const file = resolveUiIconFile(name);
            expect(resolveUiIconFile(file), name).toBe(file);
            expect(fs.existsSync(path.join(iconsDir, file + '.svg')), name).toBe(true);
        }
    });

    it('uses the same 24 px grid and a single path for monochrome UI icons', () => {
        const brands = new Set([
            'apple', 'clickhouse', 'csharp', 'github', 'go', 'google', 'javascript', 'mcp-browser', 'mcp-search',
            'mysql', 'postgres', 'python', 'typescript', 'vk', 'yandex',
        ]);
        for (const name of fs.readdirSync(iconsDir)) {
            if (!name.endsWith('.svg') || brands.has(path.basename(name, '.svg'))) continue;
            const source = fs.readFileSync(path.join(iconsDir, name), 'utf8');
            expect(source, name).toContain('viewBox="0 0 24 24"');
            expect(source.match(/<path\b/g), name).toHaveLength(1);
            expect(source, name).not.toMatch(/\sfill=/);
        }
    });

    it('у каждого имени иконки есть SVG в ассетах', () => {
        const usages = collectIconUsages();
        expect(usages.size).toBeGreaterThan(50);

        const missing = [];
        for (const { kind, name, file } of usages.values()) {
            const asset = resolveIconAssetPath(kind, name);
            if (!fs.existsSync(asset)) {
                missing.push(`${kind}:${name} (${file})`);
            }
        }

        expect(missing).toEqual([]);
    });

    it('у каждого icon в системных шаблонах и типах NETWORKLE есть SVG в ассетах', () => {
        const templatesPy = fs.readFileSync(path.join(ROOT, 'apps/networkle/system_templates.py'), 'utf8');
        const names = new Set([...templatesPy.matchAll(/"icon":\s*"([^"]+)"/g)].map((m) => m[1] ?? '').filter(Boolean));
        expect(names.size).toBeGreaterThan(20);

        const missing: string[] = [];
        for (const name of names) {
            const asset = resolveIconAssetPath('ui', name);
            if (!fs.existsSync(asset)) {
                missing.push(`ui:${name} (apps/networkle/system_templates.py)`);
            }
        }
        expect(missing).toEqual([]);
    });
});
