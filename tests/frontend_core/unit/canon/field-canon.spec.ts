/// <reference types="node" />
import { describe, it, expect } from 'vitest';
import { readFileSync } from 'node:fs';
import path from 'node:path';
import { LIB, ROOT, sourceFiles } from './sources.js';

const skip = new Set(['node_modules', '.git', 'vendor']);
const scripts = /\.[cm]?[jt]s$/;
const appFiles = sourceFiles(path.join(ROOT, 'apps'), scripts, skip);
const APPS_UI_FILES = appFiles.filter(file => file.includes('/ui/'));

const PILL_CSS_RE = new RegExp(
    String.raw`\.(form-(input|textarea|select|group|label)|field-pill(-(input|textarea|select|label|empty|readonly-text|readonly-muted|readonly-inline)|--(textarea|tags))?)\s*[\{,]`,
);

const GLASS_IMPORT_RE = new RegExp(
    String.raw`['"]@platform/lib/components/glass-(input|textarea)\.js['"]`,
);

describe('check_ui_canon p.17 — локальные .form-*/.field-pill* CSS в apps/**', () => {
    it('ноль нарушений в сервисах', () => {
        const offenders: string[] = [];
        for (const f of APPS_UI_FILES) {
            const src = readFileSync(f, 'utf8');
            if (PILL_CSS_RE.test(src)) {
                offenders.push(path.relative(ROOT, f));
            }
        }
        expect(offenders, `файлы с локальными .form-*/.field-pill* CSS правилами: ${offenders.join(', ')}`).toEqual([]);
    });

    it('regex ловит положительный кейс', () => {
        expect(PILL_CSS_RE.test('css`.form-input { padding: 12px }`')).toBe(true);
        expect(PILL_CSS_RE.test('.field-pill-label, .form-label { color: red }')).toBe(true);
    });

    it('regex не ловит другие имена классов', () => {
        expect(PILL_CSS_RE.test('.tag-input { padding: 0 }')).toBe(false);
        expect(PILL_CSS_RE.test('.field-pill-hint-color')).toBe(false);
    });
});

describe('check_ui_canon p.18 — импорт удалённых glass-input/glass-textarea', () => {
    const FILES = appFiles.concat(sourceFiles(LIB, scripts, skip));

    it('ноль импортов после удаления компонентов', () => {
        const offenders: string[] = [];
        for (const f of FILES) {
            // Most bundles have no candidate. Decode only files containing the literal prefix.
            const src = readFileSync(f);
            if (src.includes('@platform/lib/components/glass-') && GLASS_IMPORT_RE.test(src.toString('utf8'))) {
                offenders.push(path.relative(ROOT, f));
            }
        }
        expect(offenders, `файлы с импортом glass-input/glass-textarea: ${offenders.join(', ')}`).toEqual([]);
    });

    it('regex ловит обе формы', () => {
        expect(GLASS_IMPORT_RE.test("import '@platform/lib/components/glass-input.js';")).toBe(true);
        expect(GLASS_IMPORT_RE.test("import x from '@platform/lib/components/glass-textarea.js';")).toBe(true);
    });

    it('regex не ловит другие компоненты', () => {
        expect(GLASS_IMPORT_RE.test("import '@platform/lib/components/glass-button.js';")).toBe(false);
        expect(GLASS_IMPORT_RE.test("import '@platform/lib/components/glass-card.js';")).toBe(false);
    });
});

describe('UI Kit coverage', () => {
    it('includes service TypeScript and the application shell', () => {
        expect(APPS_UI_FILES.some((file) => file.endsWith('/ui/app/networkle-app.ts'))).toBe(true);
    });
});
