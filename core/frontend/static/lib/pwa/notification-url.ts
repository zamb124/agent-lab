/** Системный баннер может открыть только страницу текущего приложения. */
export function notificationPath(raw: unknown, origin: string): string | null {
    const home = new URL('/', origin);
    if (typeof raw !== 'string' || !raw.trim()) return null;
    try {
        const target = new URL(raw, home);
        if (target.origin === home.origin && target.protocol === home.protocol
            && !target.username && !target.password && !target.pathname.startsWith('//')) {
            return target.pathname + target.search + target.hash;
        }
    } catch {
        return null;
    }
    return null;
}

export function notificationUrl(raw: unknown, origin: string): string {
    return new URL(notificationPath(raw, origin) ?? '/', origin).href;
}
