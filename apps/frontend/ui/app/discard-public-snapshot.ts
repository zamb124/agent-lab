/**
 * SEO-снимок содержит сериализованный DOM без маркеров Lit SSR.
 * PlatformElement всё равно заменит его при первом рендере. Убираем дерево
 * до customElements.define, иначе вложенные компоненты успеют подключиться
 * и запросить данные раньше, чем frontend-app создаст platform bus.
 */
document.querySelector('frontend-app[data-platform-app]')?.shadowRoot?.replaceChildren();
