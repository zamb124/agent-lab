/**
 * Хелперы core motion.
 *
 * Анимацией владеет CSS. JS только координирует границы жизненного цикла, чтобы stack
 * компоненты держали DOM смонтированным до завершения браузерной exit-анимации.
 */

export const PLATFORM_MOTION_REDUCED_QUERY = '(prefers-reduced-motion: reduce)';

export function prefersReducedMotion(): boolean {
    if (typeof window === 'undefined' || typeof window.matchMedia !== 'function') {
        return false;
    }
    return window.matchMedia(PLATFORM_MOTION_REDUCED_QUERY).matches;
}

/**
 * Wait only for the surfaces themselves. A cancelled entrance or a shorter
 * transition must not unmount a still-moving panel. Hidden panels need no timer.
 */
export async function waitForPlatformMotion(
    elements: Element | Array<Element | null | undefined> | null | undefined,
): Promise<void> {
    if (prefersReducedMotion()) return;
    const pending: Promise<Animation>[] = [];
    for (const element of Array.isArray(elements) ? elements : [elements]) {
        if (!element) continue;
        for (const animation of element.getAnimations()) {
            if (animation.playState !== 'running' || !animation.effect || animation.playbackRate === 0) continue;
            if (!Number.isFinite(animation.effect.getComputedTiming().endTime)) continue;
            pending.push(animation.finished);
        }
    }
    // Cancelling a CSS transition rejects its finished promise.
    await Promise.allSettled(pending);
}
