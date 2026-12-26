/**
 * Базовые стили для PlatformElement
 */
import { css } from 'lit';

export const baseStyles = css`
    :host {
        box-sizing: border-box;
        font-family: var(--font-sans);
        font-feature-settings: var(--font-feature-sans);
    }

    /*
     * reset.css (button/input font: inherit) не действует внутри Shadow DOM.
     * Без font: inherit UA stylesheet задаёт button font-family (Arial) поверх platform tokens.
     * color: inherit на :host button запрещён: специфичность (0,1,1) перебивает
     * .btn-primary / .cta-btn (0,1,0) и в light theme даёт тёмный --text-primary на violet CTA.
     * Цвет кнопки — только variant-токены (--platform-btn-*-text) или локальный class.
     *
     * :host input (0,1,1) сильнее класса .title-input (0,1,0): локальный
     * font-size/weight на input нужно писать как :host input.title-input, иначе
     * shorthand font: inherit съест размер заголовка страницы.
     */
    :host button {
        font: inherit;
    }

    /*
     * :where() обнуляет специфичность reset (0,0,0): иначе :host input (0,1,1)
     * перебивает токенные классы полей .field-pill-input (0,1,0) и их
     * color: var(--field-pill-input-color) мёртв — текст инпутов наследует
     * цвет контекста вместо токена поля.
     */
    :host :where(input, textarea, select) {
        font: inherit;
        color: inherit;
    }
    
    :host *, :host *::before, :host *::after {
        box-sizing: inherit;
    }
    
    :host([hidden]) {
        display: none !important;
    }

    /* Ссылки в Shadow DOM получают базовый цвет. Компонент задаёт свой вид
       обычным классом независимо от состояния ссылки. */
    :where(a:any-link) {
        color: var(--accent);
        text-decoration: none;
        transition: color var(--motion-duration-micro) var(--motion-ease-standard);
    }

    :where(a:any-link:hover) { color: var(--accent-hover); }
    :where(a:any-link:active) { color: var(--accent-active); }
`;

export { formStyles } from '../styles/shared/form.styles.js';
export { buttonStyles, iconButtonStyles } from '../styles/shared/button.styles.js';

