/** Project the platform CSS variables used by Flow UI into an isolated shadow host.
 * The widget must work on a third-party page with no platform stylesheet.
 */
import { readFileSync } from 'node:fs';
import path from 'node:path';

function declarations(source: string, selector: string): Map<string, string> {
    const result = new Map<string, string>();
    const blocks = source.replace(/\/\*[\s\S]*?\*\//g, '').replace(/@import[^;]+;/g, '').split('}');
    for (const block of blocks) {
        const start = block.lastIndexOf('{');
        if (start < 0 || !block.slice(0, start).trim().split(/,\s*/).includes(selector)) continue;
        for (const match of block.slice(start + 1).matchAll(/(--[\w-]+)\s*:\s*([^;]+);/g)) {
            if (match[1] && match[2]) result.set(match[1], match[2].trim());
        }
    }
    if (!result.size) throw new Error(`Missing UI token declarations for ${selector}`);
    return result;
}

export function flowTheme(root: string): { css: string; watchFiles: string[] } {
    const platform = path.join(root, 'core/frontend/static/assets/css/tokens.css');
    const flow = path.join(root, 'core/frontend/static/lib/flow-ui/shell/tokens.css');
    const shared = readFileSync(platform, 'utf8');
    const shell = readFileSync(flow, 'utf8');
    const values = new Map([...declarations(shared, ':root'), ...declarations(shell, ':root')]);

    function project(): Map<string, string> {
        const output = new Map<string, string>();
        function resolve(name: string, trail: string[] = []): string {
            if (trail.includes(name)) throw new Error(`Cyclic Flow UI dependency ${[...trail, name].join(' → ')}`);
            const value = values.get(name);
            if (!value) throw new Error(`Unknown Flow UI dependency ${name}`);
            return value.replace(/var\(\s*(--[\w-]+)\s*\)/g, (match, key: string) => {
                const resolved = resolve(key, [...trail, name]);
                return key.startsWith('--flow-ui-') ? match : resolved;
            });
        }
        for (const name of values.keys()) {
            if (name === '--font-sans' || name === '--font-mono') {
                output.set(name, `var(--flow-ui-embed-${name.slice('--font-'.length)}, ${resolve(name)})`);
            } else if (name.startsWith('--flow-ui-') || name === '--font-feature-sans' || name === '--tracking-normal') {
                output.set(name, resolve(name));
            }
        }
        return output;
    }

    const dark = project();
    for (const [name, value] of declarations(shared, '[data-theme="light"]')) values.set(name, value);
    for (const [name, value] of declarations(shell, "html[data-theme='light']")) values.set(name, value);
    const light = project();
    const serialize = (entries: Map<string, string>) =>
        Array.from(entries, ([key, value]) => `${key}:${value};`).join('');
    for (const [key, value] of dark) {
        if (light.get(key) === value) light.delete(key);
    }
    return {
        css: `:host{${serialize(dark)}}:host([data-resolved-theme="light"]){${serialize(light)}}`,
        watchFiles: [platform, flow],
    };
}
