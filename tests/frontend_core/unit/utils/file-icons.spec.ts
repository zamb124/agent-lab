import { describe, it, expect } from 'vitest';
import { normalizeSvg, resolveUiIconFile, resolveFileIconBasename, resolveFileIconKey } from '@platform/lib/utils/file-icons.js';

describe('resolveUiIconFile', () => {
    it('maps minus to minus.svg basename', () => {
        expect(resolveUiIconFile('minus')).toBe('minus');
    });

    it('maps chevron-down and chevron-up to their own SVG basenames', () => {
        expect(resolveUiIconFile('chevron-down')).toBe('chevron-down');
        expect(resolveUiIconFile('chevron-up')).toBe('chevron-up');
    });

    it('distinguishes directional actions from disclosures and task states', () => {
        for (const direction of ['up', 'down', 'left', 'right']) {
            expect(resolveUiIconFile('arrow-' + direction)).toBe('arrow-' + direction);
            expect(resolveUiIconFile('chevron-' + direction)).toBe('chevron-' + direction);
        }
        for (const name of ['alert-circle', 'check-circle', 'link', 'history', 'flag', 'bookmark']) {
            expect(resolveUiIconFile(name)).toBe(name);
        }
    });

    it('preserves explicit collapse, expand, and minimize names', () => {
        expect(resolveUiIconFile('collapse')).toBe('collapse');
        expect(resolveUiIconFile('expand')).toBe('expand');
        expect(resolveUiIconFile('minimize')).toBe('minimize');
    });
});

describe('resolveFileIconBasename', () => {
    it('maps folder and catalog aliases to the colored folder asset', () => {
        expect(resolveFileIconBasename('folder')).toBe('033-folder');
        expect(resolveFileIconBasename('catalog')).toBe('033-folder');
    });

    it('maps database and data table aliases to distinct file assets', () => {
        expect(resolveFileIconBasename('db')).toBe('034-database');
        expect(resolveFileIconBasename('data_table')).toBe('035-data-table');
        expect(resolveFileIconBasename('sqlite')).toBe('035-data-table');
    });
});

describe('resolveFileIconKey', () => {
    it('resolves sqlite MIME and .db extension to their own keys', () => {
        expect(resolveFileIconKey('sales.sqlite', 'application/vnd.sqlite3')).toBe('sqlite');
        expect(resolveFileIconKey('cache.db', '')).toBe('db');
        expect(resolveFileIconKey('grid.sqlite', '')).toBe('sqlite');
    });
});

it('scales the icon viewport without erasing the dimensions of nested shapes', () => {
    const shape = '<mask width="50%" height="50%"><rect width="12" height="6" /></mask>';
    expect(normalizeSvg(`<svg width='24' height="24" viewBox="0 0 24 24">${shape}</svg>`))
        .to.equal(`<svg viewBox="0 0 24 24">${shape}</svg>`);
});
