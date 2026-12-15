import { httpRequest } from '@platform/lib/events/http.js';

export function loadPublicSiteBundle(credentials: 'same-origin' | 'omit'): Promise<unknown> {
    return httpRequest({ method: 'GET', url: '/frontend/api/public/site-bundle', credentials });
}
