/// <reference types="node" />
import { readFileSync } from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { describe, expect, it } from 'vitest';

import { flowTheme } from '../../../../scripts/build/flow-theme.js';
import { resolveFlowUITheme } from '../../../../core/frontend/static/lib/flow-ui/shell/resolve-theme.js';

const REPO_ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '../../../..');
const HOST_SOURCE = readFileSync(
    path.join(REPO_ROOT, 'core/frontend/static/lib/flow-ui/components/platform-flow-ui.ts'),
    'utf8',
);
const HOST_STYLES = flowTheme(REPO_ROOT).css;

describe('embed theme isolation', () => {
    it('resolves auto to dark when the host page has no data-theme', () => {
        const doc = {
            documentElement: {
                getAttribute() {
                    return null;
                },
            },
        };
        expect(Reflect.apply(resolveFlowUITheme, null, ['auto', doc])).toBe('dark');
    });

    it('paints dark and light palettes on the widget, not host --text-primary', () => {
        expect(HOST_SOURCE).toContain("this.setAttribute('data-resolved-theme', resolveFlowUITheme(this.theme, globalThis.document))");
        const [darkBlock, lightBlock] = HOST_STYLES.split(':host([data-resolved-theme="light"])');
        expect(darkBlock).toContain('--flow-ui-text:#F5F6FC;');
        expect(lightBlock).toContain('--flow-ui-text:#191B21;');
        expect(HOST_STYLES).not.toMatch(/var\(--(?!flow-ui-)/);
        expect(HOST_STYLES).not.toContain('--text-primary:');
    });
});
