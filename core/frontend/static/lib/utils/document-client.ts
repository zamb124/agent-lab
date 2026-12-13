import { httpRequest, type HttpRequestSpec } from '../events/http.js';

/** Office requests belong to the same signed-in platform origin as the personal conversation. */
export class DocumentClient {
    constructor(
        private readonly baseUrl: string,
        private readonly credentials: RequestCredentials,
        private readonly headers: () => Promise<Record<string, string>>,
        private readonly closed: () => boolean,
    ) {}

    officeFrameUrl(): URL {
        return new URL('/static/core/assets/office-frame.html', new URL(this.baseUrl, window.location.href));
    }

    async request(path: string, options: Pick<HttpRequestSpec, 'method' | 'body' | 'signal'> = {}): Promise<unknown> {
        const origin = new URL(this.baseUrl, window.location.href);
        const url = new URL(path, origin);
        if (this.closed() || url.origin !== origin.origin || !url.pathname.startsWith('/documents/api/v1/')) {
            throw new Error('flow-ui: invalid document target');
        }
        const headers = await this.headers();
        if (this.closed()) throw new Error('flow-ui: document session closed');
        return httpRequest({ ...options, url: url.href, credentials: this.credentials, headers });
    }
}
