/** Системный баннер может открыть только страницу текущего приложения. */
export function notificationUrl(raw: unknown, origin: string): string {
    const home = new URL('/', origin);
    if (typeof raw !== 'string' || !raw.trim()) return home.href;
    try {
        const target = new URL(raw, home);
        if (target.origin === home.origin && target.protocol === home.protocol
            && !target.username && !target.password) return target.href;
    } catch {
        return home.href;
    }
    return home.href;
}
