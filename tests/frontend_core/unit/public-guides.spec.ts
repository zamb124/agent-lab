import {afterEach, describe, expect, it, vi} from 'vitest';
import {listPublicGuides, publicGuideUrl, publishedGuides} from '@platform/lib/utils/public-guides.js';

describe('Published guides', () => {
    const row = {location:'scenarios/sync/chat/', level:1, title:' Чат '};
    const guide = {service:'sync', location:row.location, title:'Чат'};
    const signal = new AbortController().signal;
    afterEach(() => vi.unstubAllGlobals());

    it('never promotes arbitrary paths, fragments, external URLs or titles from unrelated documents', () => {
        for (const invalid of [null, {}, {items:{}}, {items:[]}]) expect(() => publishedGuides(invalid)).toThrow();
        expect(publishedGuides({items:[
            null, {...row, level:2}, {...row, location:null}, {...row, title:1}, {...row, title:' '},
            ...['scenarios/unknown/path/', 'scenarios/documents/a/', 'scenarios/sync/chat/#a',
                'https://other.invalid/', 'scenarios/sync/../', 'scenarios/sync/chat/?token=a'].map(location => ({...row,location})),
            row, row,
        ]})).toEqual([guide]);
    });

    it('checks the anonymous edition, ignoring the origin of the canonical link', async () => {
        vi.stubGlobal('window', {location:new URL('http://system.lvh.me:8002/frontend/sync/c/private')});
        const request = vi.fn()
            .mockResolvedValueOnce(Response.json({items:[row]}))
            .mockResolvedValueOnce(new Response('<link rel="canonical" href="https://docs.invalid/documentation/en/scenarios/sync/chat/">'));
        vi.stubGlobal('fetch',request);
        expect(await listPublicGuides('en', signal)).toEqual([guide]);
        const link = await publicGuideUrl(guide,'en',signal);
        expect(link).toBe('http://lvh.me:8002/documentation/en/scenarios/sync/chat/');
        for (const [url, options] of request.mock.calls) {
            expect(url).toMatch(/^\/frontend\/documentation\/en\//);
            expect(options).toMatchObject({credentials:'omit', referrerPolicy:'no-referrer', redirect:'error', signal});
        }
    });

    it('fails closed on a private page, a wrong destination, missing publication or denied access', async () => {
        vi.stubGlobal('window',{location:new URL('http://system.lvh.me:8002/sync/c/private')});
        const request = vi.fn().mockResolvedValueOnce(Response.json({}))
            .mockResolvedValueOnce(new Response('<link rel="canonical" href="https://example.test/login/">'))
            .mockResolvedValueOnce(new Response('<html></html>'))
            .mockResolvedValueOnce(new Response('',{status:403}));
        vi.stubGlobal('fetch',request);
        await expect(publicGuideUrl({...guide,location:'scenarios/wiki/chat/'},'ru',signal)).rejects.toThrow();
        expect(request).not.toHaveBeenCalled();
        for (let i=0; i<4; i++) await expect(publicGuideUrl(guide,'ru',signal)).rejects.toThrow();
    });
});
