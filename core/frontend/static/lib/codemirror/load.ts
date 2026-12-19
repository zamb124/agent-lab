import { requireCmModule, type CmModule } from './variable-extensions.js';

let _cmPromise: Promise<CmModule> | null = null;
export function loadCodeMirror(): Promise<CmModule> {
    if (!_cmPromise) {
        _cmPromise = import('./codemirror-lazy.js').then(requireCmModule);
    }
    return _cmPromise;
}
