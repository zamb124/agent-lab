import { afterEach, expect, it, vi } from 'vitest';
import { clearMobileDrafts, MobileDrafts } from '@platform/lib/utils/mobile-drafts.js';

afterEach(() => vi.unstubAllGlobals());

it('stores only draft text per owner and removes it on send or logout', () => {
    const store = new Map<string, string>();
    vi.stubGlobal('localStorage', {
        getItem: (k: string) => store.get(k) ?? null,
        setItem: (k: string, v: string) => store.set(k, v),
        removeItem: (k: string) => store.delete(k),
    });
    const drafts = new MobileDrafts('company/user/flow');
    drafts.set('one', { text: 'message', files: [new File(['data'], 'file.txt')] });
    expect(new MobileDrafts('company/other/flow').get('one')).toBeUndefined();
    expect(new MobileDrafts('company/user/flow').get('one')).toEqual({ text: 'message', files: [] });
    drafts.delete('one');
    expect(new MobileDrafts('company/user/flow').get('one')).toBeUndefined();
    drafts.set('two', { text: 'new', files: [] });
    clearMobileDrafts();
    expect(store.size).toBe(0);
});
