/// <reference types="node" />
import { describe, it, expect } from 'vitest';
import { readFileSync } from 'node:fs';

const NETWORKLE_CARDS = [
    'apps/networkle/ui/components/entity-card.ts',
    'apps/networkle/ui/components/note-card-view.ts',
];
const NETWORKLE_FILES = 'apps/networkle/ui/components/attachments.ts';
const ATTACHMENT_FIELD = 'core/frontend/static/lib/components/fields/attachment-field.ts';

const ENTRYPOINT_FILES = [
    'core/frontend/static/lib/platform-element/index.ts',
    'apps/sync/ui/components/sync-message-bubble.ts',
    'apps/sync/ui/components/sync-message-file.ts',
    NETWORKLE_FILES,
    'apps/flows/ui/components/nodes/flows-base-node-editor.ts',
    'core/frontend/static/lib/components/platform-calendar.ts',
];

const FILE_ICON_SURFACE_FILES = [
    'apps/sync/ui/components/sync-message-file.ts',
    ATTACHMENT_FIELD,
    'core/frontend/static/lib/components/platform-calendar.ts',
    'apps/networkle/ui/modals/knowledge-import-modal.ts',
    'core/frontend/static/lib/editor/wiki-editor-nodeviews.ts',
];

function readRepoFile(relPath: string) {
    return readFileSync(relPath, 'utf8');
}

function exportedFunction(source: string, name: string) {
    const body = source.split(`export function ${name}(`)[1];
    expect(body, `missing exported function ${name}`).toBeDefined();
    return body?.split(/^export /m)[0];
}

describe('global file viewer entrypoints', () => {
    it('all known UI file surfaces route through PlatformElement.openFile', () => {
        for (const relPath of ENTRYPOINT_FILES) {
            const src = readRepoFile(relPath);
            expect(src, `${relPath} must use the shared global file viewer entrypoint`).toContain('openFile(');
        }
    });

    it.each([
        'core/frontend/static/lib/components/platform-rich-editor.ts',
        'apps/flows/ui/components/resources/flows-data-table-resource-editor.ts',
    ])('%s opens file IDs with the shared object resolver', file => {
        expect(readRepoFile(file)).toContain("this.openLinkedObject({ kind: 'file', id: fileId");
    });

    it.each(NETWORKLE_CARDS)('%s delegates attachments to the Networkle renderer', relPath => {
        const card = readRepoFile(relPath);
        expect(card).toMatch(/import\s*\{[^}]*\brenderFiles\b[^}]*\}\s*from\s*['"]\.\/attachments\.js['"]/);
        expect(card).toContain('renderFiles(this,');
    });

    it('Networkle rows open platform files and resolve icons from filename and MIME', () => {
        const files = readRepoFile(NETWORKLE_FILES);
        expect(files).toContain("import { renderAttachmentRows } from '@platform/lib/components/fields/attachment-field.js'");
        const renderer = exportedFunction(files, 'renderFiles');
        expect(renderer).toMatch(/open:\s*\(\)\s*=>\s*\{[^}]*host\.openFile\(\{\s*file_id:\s*file\.id/);
        expect(renderer).toContain('renderAttachmentRows(rows,');
        const rows = exportedFunction(readRepoFile(ATTACHMENT_FIELD), 'renderAttachmentRows');
        expect(rows).toContain('@click=${file.open}');
        expect(rows).toContain('<platform-icon file-icon name=${resolveFileIconKey(file.name, file.contentType)}');
    });

    it('UI surfaces do not recreate documents from FileRecord before opening', () => {
        for (const relPath of [...ENTRYPOINT_FILES, ...NETWORKLE_CARDS, ATTACHMENT_FIELD]) {
            const src = readRepoFile(relPath);
            expect(src, `${relPath} must not call legacy documents/from-file API`).not.toContain('documents/from-file');
        }
    });

    it('uses the shared attachment field for flow node files', () => {
        const editor = readRepoFile('apps/flows/ui/components/nodes/flows-base-node-editor.ts');
        expect(editor).toContain('renderAttachmentField(');
        expect(editor).toContain('onOpen: file => this.openFile(');
    });

    it('known file surfaces use typed file icons instead of a generic UI file icon', () => {
        expect(readRepoFile('apps/sync/ui/components/sync-message-bubble.ts')).toContain('<sync-message-file');
        for (const relPath of FILE_ICON_SURFACE_FILES) {
            const src = readRepoFile(relPath);
            expect(src, `${relPath} must resolve file icons by filename/MIME`).toContain('resolveFileIconKey');
            expect(src, `${relPath} must render file SVG icons through platform-icon[file-icon]`).toContain('file-icon');
        }
        for (const relPath of [...FILE_ICON_SURFACE_FILES, ...NETWORKLE_CARDS, NETWORKLE_FILES, 'apps/sync/ui/components/sync-message-bubble.ts']) {
            expect(readRepoFile(relPath), `${relPath} must not render attachments with the generic UI file icon`).not.toMatch(/<platform-icon\s+name=["']file["']/);
        }
    });
});
