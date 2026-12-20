import { resumeMobileSession } from '@platform/lib/events/effects/auth-session.js';

// Explicit links, sign-in and company changes use the normal app from this exact release.
if (!await resumeMobileSession('/frontend')) {
    const entry = new URL('index.js', import.meta.url);
    entry.search = new URL(import.meta.url).search;
    await import(entry.href);
}
