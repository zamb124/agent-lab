import { requireCmModule, type CmModule } from './variable-extensions.js';

export type CodeMirrorModule = typeof import('./codemirror-lazy.js');

let chunk: Promise<CodeMirrorModule> | undefined;
export function loadCodeMirrorChunk(): Promise<CodeMirrorModule> {
    return chunk ??= import('./codemirror-lazy.js').catch((error: unknown) => {
        chunk = undefined;
        throw error;
    });
}

export async function loadCodeMirror(): Promise<CmModule> {
    return requireCmModule(await loadCodeMirrorChunk());
}
