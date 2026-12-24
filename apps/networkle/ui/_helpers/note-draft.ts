import { isPlainRecord } from '@platform/lib/events/payload.js';
import { readTabDocument, writeTabDocument } from '@platform/lib/utils/platform-storage.js';
import { platformStorageKey } from '@platform/lib/utils/storage-keys.js';

const key = platformStorageKey('networkle', 'new_note');
export type NoteDraft = {
    title: string;
    text: string;
    date: string;
    tags: string[];
    files: string[];
    fileNames?: string[];
    subtype: string;
    voice: string;
    context: string;
};

export function noteAuthor(state: unknown): string {
    if (!isPlainRecord(state) || !isPlainRecord(state.auth)) return '';
    const { user, activeCompanyId } = state.auth;
    if (!isPlainRecord(user) || typeof user.user_id !== 'string' || !user.user_id) return '';
    const company = typeof activeCompanyId === 'string' && activeCompanyId ? activeCompanyId : user.company_id;
    return typeof company === 'string' && company ? JSON.stringify([company, user.user_id]) : '';
}

export function draftId(author: string, namespace: string): string {
    return author && namespace ? JSON.stringify([author, namespace]) : '';
}

function strings(items: unknown): items is string[] {
    return Array.isArray(items) && items.every(item => typeof item === 'string');
}

/** A tab document contains only input fields. Never persist URLs from file uploads or graph results. */
export function readNoteDraft(id: string): NoteDraft | null | 'unavailable' {
    try {
        return readFields(id);
    } catch (error) {
        if (error instanceof DOMException || error instanceof SyntaxError) return 'unavailable';
        throw error;
    }
}

function readFields(id: string): NoteDraft | null {
    if (!id) return null;
    const value = readTabDocument(key, id);
    if (!isPlainRecord(value)) return null;
    const { title, text, date, tags, files, subtype, voice, context } = value;
    if (typeof title !== 'string' || typeof text !== 'string' || typeof date !== 'string'
        || typeof subtype !== 'string' || typeof voice !== 'string' || typeof context !== 'string'
        || !strings(tags) || !strings(files)) return null;
    const fileNames = strings(value.fileNames) ? value.fileNames : [];
    return { title, text, date, tags, files, fileNames, subtype, voice, context };
}

export function writeNoteDraft(id: string, data: NoteDraft | null): boolean {
    if (!id) return false;
    try {
        writeTabDocument(key, id, data);
        return true;
    } catch (error) {
        if (error instanceof DOMException) return false;
        throw error;
    }
}
