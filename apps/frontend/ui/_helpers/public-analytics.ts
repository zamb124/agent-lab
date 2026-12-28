/** Яндекс.Метрика на публичных страницах. Загрузка только после согласия. */
declare global {
    interface Window {
        ym?: (counterId: number, command: string, ...args: unknown[]) => void;
    }
}

/**
 * Текст inline-сниппета Яндекс Метрики по официальному коду счётчика.
 *
 * @param {string} counterId числовой id счётчика строкой ("115021887")
 * @returns {string}
 */
export function buildYandexMetrikaScriptText(counterId: string): string {
    if (typeof counterId !== 'string' || !/^\d+$/.test(counterId)) {
        throw new Error('buildYandexMetrikaScriptText: numeric counterId required');
    }
    const numericId = Number(counterId);
    const tagUrl = `https://mc.yandex.ru/metrika/tag.js?id=${encodeURIComponent(counterId)}`;
    return [
        '(function(m,e,t,r,i,k,a){',
        'm[i]=m[i]||function(){(m[i].a=m[i].a||[]).push(arguments)};',
        'm[i].l=1*new Date();',
        'for (var j = 0; j < document.scripts.length; j++) { if (document.scripts[j].src === r) { return; } }',
        'k=e.createElement(t),a=e.getElementsByTagName(t)[0],k.async=1,k.src=r,a.parentNode.insertBefore(k,a)',
        `})(window, document, "script", ${JSON.stringify(tagUrl)}, "ym");`,
        `ym(${numericId}, "init", {`,
        'ssr:true, webvisor:true, clickmap:true,',
        'referrer:document.referrer, url:location.href, accurateTrackBounce:true, trackLinks:true',
        '});',
    ].join('');
}

interface PublicAnalyticsTrackerState {
    yandexMetrikaId: number;
    lastHitUrl: string;
}

let trackerState: PublicAnalyticsTrackerState | null = null;

/** Один скрипт на документ. Проверяем настройки до изменения DOM. */
export function injectPublicAnalytics(params: {
    yandexMetrikaId: unknown;
    initialUrl: string;
}): void {
    if (trackerState !== null) return;
    const ymId = params.yandexMetrikaId;
    if (typeof ymId !== 'string' || ymId === '') {
        throw new Error('injectPublicAnalytics: counter id required');
    }
    if (typeof params.initialUrl !== 'string' || params.initialUrl === '') {
        throw new Error('injectPublicAnalytics: initialUrl required');
    }
    const script = buildYandexMetrikaScriptText(ymId);
    const metrika = document.createElement('script');
    metrika.textContent = script;
    document.head.appendChild(metrika);
    trackerState = { yandexMetrikaId: Number(ymId), lastHitUrl: params.initialUrl };
}

/**
 * Инжект уже случился в этой сессии модуля. Ранний выход до чтения бандла
 * и consent-гейта — повторная работа ``_maybeBootstrapPublicAnalytics`` не нужна.
 *
 * @returns {boolean}
 */
export function publicAnalyticsInjected(): boolean {
    return trackerState !== null;
}

/**
 * SPA-хит Яндекс Метрики при смене публичного маршрута.
 *
 * До инжекта и на повторе того же URL — no-op. Первый хит страницы инжекта
 * отдаёт сам `ym init` (url в init-параметрах), поэтому ручной hit нужен
 * только на последующих переходах.
 *
 * @param {string} url текущий location.href
 */
export function trackPublicHit(url: string): void {
    if (typeof url !== 'string' || url === '') {
        throw new Error('trackPublicHit: url required');
    }
    if (trackerState === null) return;
    if (url === trackerState.lastHitUrl) return;
    trackerState = { ...trackerState, lastHitUrl: url };
    const ym = typeof window !== 'undefined' ? window.ym : undefined;
    if (typeof ym !== 'function') {
        throw new Error('trackPublicHit: window.ym required after injection');
    }
    ym(trackerState.yandexMetrikaId, 'hit', url);
}

/**
 * Цели главной, демо и формы заявки заводятся в UI Метрики как JavaScript-события.
 * До согласия события не накапливаются.
 *
 * @param {string} goal идентификатор цели без пользовательских данных
 */
export function trackPublicGoal(goal: string): void {
    if (typeof goal !== 'string' || goal === '') {
        throw new Error('trackPublicGoal: goal required');
    }
    if (trackerState === null) return;
    const ym = typeof window !== 'undefined' ? window.ym : undefined;
    if (typeof ym !== 'function') {
        throw new Error('trackPublicGoal: window.ym required after injection');
    }
    ym(trackerState.yandexMetrikaId, 'reachGoal', goal);
}
