import { execFileSync } from 'node:child_process';
import { copyFileSync, mkdirSync, readFileSync, writeFileSync } from 'node:fs';
import { join } from 'node:path';
import { productIcon, type Product } from '../../scripts/build/mobile-links.ts';

type Settings = {
    plugins: { LinnexShell: Record<string, string | number> };
    server: { allowNavigation: string[] };
    backgroundColor: string;
};

export function prepareAurora(out: string, key: string, product: Product, version: string, build: string,
    config: Settings, start: URL) {
    const id = product.android;
    const sizes = [86, 108, 128, 172];
    const source = join(import.meta.dirname, '../aurora');
    const fields = new Map(Object.entries({ id, name: product.name, version, build,
        icons: sizes.map(size => size + 'x' + size).join(' '),
        org: id.slice(0, id.lastIndexOf('.')), app: id.slice(id.lastIndexOf('.') + 1), origin: start.origin }));
    const output = join(out, 'aurora');
    for (const folder of ['rpm', 'qml', 'icons']) mkdirSync(join(output, folder), { recursive: true });
    copyFileSync(join(source, 'qml/Shell.qml'), join(output, 'qml/Shell.qml'));
    for (const ext of ['pro', 'desktop', 'spec', 'cpp']) {
        const template = readFileSync(join(source, 'shell.' + ext), 'utf8');
        const result = template.replace(/@([a-z]+)@/g, (_, field) => {
            const value = fields.get(field);
            if (!value) throw new Error('Unknown Aurora field ' + field);
            return value;
        });
        writeFileSync(join(output, ext === 'spec' ? 'rpm' : '.', ext === 'cpp' ? 'main.cpp' : id + '.' + ext), result);
    }
    const shell = { ...config.plugins.LinnexShell, background: config.backgroundColor,
        bootstrap: readFileSync(join(out, 'www/index.html'), 'utf8'),
        hosts: config.server.allowNavigation, agent: ' Linnex/1 LinnexProduct/' + key + ' LinnexAurora/1' };
    writeFileSync(join(output, 'qml/Profile.js'), 'var shell = ' + JSON.stringify(shell) + ';\n');
    const icon = productIcon(key);
    for (const size of sizes) {
        const folder = join(output, 'icons', size + 'x' + size);
        mkdirSync(folder);
        const dest = join(folder, id + '.png');
        if (process.platform === 'darwin') execFileSync('sips', ['-Z', String(size), icon, '--out', dest]);
        else execFileSync('convert', [icon, '-resize', size + 'x' + size, dest]);
    }
}
