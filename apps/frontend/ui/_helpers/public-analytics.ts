/**
 * Публичная аналитика linnex.io: сниппеты Яндекс Метрики и Google tag (GTM),
 * SPA-хиты и цели конверсии.
 *
 * Инжект случается один раз после согласия на аналитику (cookie-consent-analytics):
 * чистые билдеры отдают текст и URL скриптов, трекер хранит module-state инжекта.
 * Хиты и цели до инжекта — осознанный no-op (152-ФЗ): без согласия трекинга нет.
 * <noscript>-пикселей нет намеренно: посетитель без JS не может дать согласие.
 * Кастомные page_view в dataLayer не пушатся: GA4 enhanced measurement трекает
 * browser history events сам, ручные события дали бы дубли.
 */

declare global {
    interface Window {
        ym?: (counterId: number, command: string, ...args: unknown[]) => void;
        dataLayer?: unknown[];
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
        'ssr:true, webvisor:true, clickmap:true, ecommerce:"dataLayer",',
        'referrer:document.referrer, url:location.href, accurateTrackBounce:true, trackLinks:true',
        '});',
    ].join('');
}

/**
 * URL внешнего скрипта Google tag: единая точка входа GTM-контейнера,
 * GA4 настраивается внутри контейнера (gtag("config") deprecated).
 *
 * @param {string} containerId id контейнера вида "GTM-XXXXXXX"
 * @returns {string}
 */
export function buildGoogleTagScriptSrc(containerId: string): string {
    if (typeof containerId !== 'string' || !containerId.startsWith('GTM-')) {
        throw new Error('buildGoogleTagScriptSrc: GTM- container id required');
    }
    return `https://www.googletagmanager.com/gtm.js?id=${encodeURIComponent(containerId)}`;
}

/**
 * Текст inline-бутстрапа Google tag: очередь dataLayer и стартовый gtag("js").
 *
 * @returns {string}
 */
export function buildGoogleTagBootstrapText(): string {
    return [
        'window.dataLayer = window.dataLayer || [];',
        'function gtag(){dataLayer.push(arguments);}',
        'gtag("js", new Date());',
    ].join('');
}

interface PublicAnalyticsTrackerState {
    yandexMetrikaId: number | null;
    googleTagManager: boolean;
    lastHitUrl: string;
}

let trackerState: PublicAnalyticsTrackerState | null = null;

/**
 * Инжект сниппетов счётчиков в ``<head>``: bootstrap dataLayer и gtm.js Google,
 * затем inline-сниппет Метрики. Владелец всего DOM-инжекта аналитики.
 *
 * Идемпотентно module-state: повторный вызов — no-op, дубля скриптов не бывает.
 * Валидация билдерами происходит до первой вставки, частичный инжект невозможен.
 * Оба id пустые при ``analytics_configured=true`` — конфигурационная аномалия,
 * падение, а не молчаливый пропуск.
 *
 * @param {{
 *   yandexMetrikaId: string | null,
 *   googleTagManagerContainerId: string | null,
 *   initialUrl: string,
 * }} params
 */
export function injectPublicAnalytics(params: {
    yandexMetrikaId?: unknown;
    googleTagManagerContainerId?: unknown;
    initialUrl?: unknown;
}): void {
    if (!params || typeof params !== 'object') {
        throw new Error('injectPublicAnalytics: params required');
    }
    if (trackerState !== null) return;
    const ymId = params.yandexMetrikaId;
    const gtmId = params.googleTagManagerContainerId;
    const ymActive = typeof ymId === 'string' && ymId !== '';
    const gtmActive = typeof gtmId === 'string' && gtmId !== '';
    if (!ymActive && !gtmActive) {
        throw new Error('injectPublicAnalytics: counter id required');
    }
    if (typeof params.initialUrl !== 'string' || params.initialUrl === '') {
        throw new Error('injectPublicAnalytics: initialUrl required');
    }
    // Билдеры валидируют id до первой вставки — частичного инжекта не бывает.
    const gtmBootstrapText = gtmActive ? buildGoogleTagBootstrapText() : null;
    const gtmSrc = gtmActive && typeof gtmId === 'string' ? buildGoogleTagScriptSrc(gtmId) : null;
    const ymText = ymActive && typeof ymId === 'string' ? buildYandexMetrikaScriptText(ymId) : null;
    if (typeof document === 'undefined') {
        throw new Error('injectPublicAnalytics: document required');
    }
    if (gtmBootstrapText !== null && gtmSrc !== null) {
        const bootstrap = document.createElement('script');
        bootstrap.textContent = gtmBootstrapText;
        document.head.appendChild(bootstrap);
        const tag = document.createElement('script');
        tag.async = true;
        tag.src = gtmSrc;
        document.head.appendChild(tag);
    }
    if (ymText !== null) {
        const metrika = document.createElement('script');
        metrika.textContent = ymText;
        document.head.appendChild(metrika);
    }
    trackerState = {
        yandexMetrikaId: ymActive && typeof ymId === 'string' ? Number(ymId) : null,
        googleTagManager: gtmActive,
        lastHitUrl: params.initialUrl,
    };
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
 * только на последующих переходах. GA4 не хитуем: browser history events
 * покрыты enhanced measurement потока.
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
    if (trackerState.yandexMetrikaId === null) return;
    const ym = typeof window !== 'undefined' ? window.ym : undefined;
    if (typeof ym !== 'function') {
        throw new Error('trackPublicHit: window.ym required after injection');
    }
    ym(trackerState.yandexMetrikaId, 'hit', url);
}

/**
 * Цель конверсии: ym reachGoal + событие в dataLayer для GTM.
 *
 * Цели с идентификаторами `lead_submit` и `demo_start` заводятся в UI Метрики
 * как JavaScript-события; в GTM маркетинг вешает триггеры на dataLayer event
 * тем же именем. До инжекта — no-op: без согласия трекинга нет.
 *
 * @param {string} goal идентификатор цели (lead_submit, demo_start)
 */
export function trackPublicGoal(goal: string): void {
    if (typeof goal !== 'string' || goal === '') {
        throw new Error('trackPublicGoal: goal required');
    }
    if (trackerState === null) return;
    if (trackerState.yandexMetrikaId !== null) {
        const ym = typeof window !== 'undefined' ? window.ym : undefined;
        if (typeof ym !== 'function') {
            throw new Error('trackPublicGoal: window.ym required after injection');
        }
        ym(trackerState.yandexMetrikaId, 'reachGoal', goal);
    }
    if (trackerState.googleTagManager) {
        const dataLayer = typeof window !== 'undefined' ? window.dataLayer : undefined;
        if (!Array.isArray(dataLayer)) {
            throw new Error('trackPublicGoal: window.dataLayer required after injection');
        }
        dataLayer.push({ event: goal });
    }
}
