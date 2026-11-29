/**
 * Шапка лендинга — шапка лендинга с навигацией
 */
import { html, css } from 'lit';
import { classMap } from 'lit/directives/class-map.js';
import { PlatformElement } from '@platform/lib/platform-element/index.js';

import { isAllowedLandingScrollSectionId, storePendingLandingSectionTarget } from './landing-section-scroll.js';
import { getPlatformBrandBootstrap } from '@platform/lib/utils/platform-brand.js';
import type {CSSResultGroup, PropertyDeclarations, PropertyValues, TemplateResult} from 'lit';
import type { SelectController } from '@platform/lib/events/select-controller.js';

const INTERNAL_HREF_TO_ROUTE = Object.freeze({
    '/': 'landing',
    '/products/linnex-agent': 'product-linnex-agent',
    '/products/worktracker': 'product-worktracker',
    '/products/stock':      'product-stock',
    '/products/agents':    'product-agents',
    '/products/crm':       'product-crm',
    '/products/sync':      'product-sync',
    '/products/documents': 'product-documents',
    '/products/geo':       'product-geo',
    '/products/wiki':      'product-wiki',
    '/products/shop':      'product-shop',
    '/support':            'support',
    '/dashboard':          'dashboard',
    '/blog':               'blog',
    '/about':              'about',
    '/roadmap':            'roadmap',
});

function hasOwnKey<T extends object>(catalog: T, key: string): key is Extract<keyof T, string> {
    return Object.prototype.hasOwnProperty.call(catalog, key);
}

export class LandingHeader extends PlatformElement {
    static i18nNamespace = 'landing';

    static override styles: CSSResultGroup = [
        PlatformElement.styles,
        css`
            :host {
                display: block;
                position: sticky;
                top: 0;
                z-index: 100;
                width: 100%;
                max-width: 100%;
                box-sizing: border-box;
                overflow-x: clip;
                background: var(--marketing-header-bg);
                backdrop-filter: blur(10px);
                border-bottom: 1px solid var(--glass-border-medium);
            }
            
            .header-container {
                max-width: 1440px;
                width: 100%;
                min-width: 0;
                margin: 0 auto;
                padding-block: max(20px, var(--platform-safe-top)) max(20px, var(--platform-safe-bottom));
                padding-inline: max(
                    20px,
                    var(--platform-safe-left),
                    var(--platform-safe-right)
                );
                display: flex;
                align-items: center;
                justify-content: space-between;
                gap: 20px;
                box-sizing: border-box;
            }
            
            .logo {
                display: flex;
                align-items: center;
                gap: 10px;
                text-decoration: none;
                white-space: nowrap;
                flex: 0 0 auto;
                overflow: visible;
            }
            
            .logo-icon {
                width: 32px;
                height: 32px;
                display: flex;
                align-items: center;
                justify-content: center;
            }
            
            .logo-icon img {
                width: 100%;
                height: 100%;
                object-fit: contain;
            }
            
            .logo-text {
                font-family: var(--font-sans); letter-spacing: var(--tracking-tight);
                font-size: 18px;
                font-weight: 500;
                color: var(--text-secondary);
                overflow: hidden;
                text-overflow: ellipsis;
            }

            .logo-wordmark {
                height: 40px;
                width: auto;
                object-fit: contain;
                display: block;
                flex: 0 0 auto;
                filter: var(--marketing-logo-filter, none);
            }
            
            .nav {
                display: none;
                align-items: center;
                gap: clamp(16px, 1.5vw, 24px);
                flex: 0 1 auto;
                margin: 0 auto;
            }
            
            .nav-link {
                font-family: var(--font-sans);
                font-size: 16px;
                text-decoration: none;
                transition: color 0.3s;
                white-space: nowrap;
            }

            /* PlatformElement has a more specific :any-link rule inside Shadow DOM. */
            .nav a.nav-link:any-link,
            button.nav-dropdown-trigger {
                color: var(--text-secondary);
                font-size: 14px;
                letter-spacing: 0.06em;
                text-transform: uppercase;
            }

            .nav a.nav-link:any-link:hover,
            button.nav-dropdown-trigger:hover {
                color: var(--accent);
            }

            .nav-dropdown {
                position: relative;
            }
            
            button.nav-dropdown-trigger {
                display: flex;
                align-items: center;
                gap: 6px;
                font-family: var(--font-sans);
                font-weight: 400;
                text-decoration: none;
                transition: color 0.3s;
                white-space: nowrap;
                cursor: pointer;
                background: none;
                border: none;
                padding: 0;
            }
            
            .nav-dropdown-trigger svg {
                width: 12px;
                height: 12px;
                transition: transform 0.3s;
            }
            
            .nav-dropdown.open .nav-dropdown-trigger svg {
                transform: rotate(180deg);
            }
            
            .nav-dropdown-menu {
                position: absolute;
                top: 100%;
                left: 50%;
                transform: translateX(-50%) translateY(8px) scale(0.97);
                transform-origin: top center;
                margin-top: 16px;
                min-width: 620px;
                max-width: calc(100vw - 48px);
                background: var(--glass-solid-strong);
                backdrop-filter: blur(var(--glass-blur-subtle));
                border: 1px solid var(--glass-border-medium);
                border-radius: var(--radius-lg);
                padding: 14px;
                display: none;
                grid-template-columns: repeat(4, 1fr);
                gap: 8px;
                box-shadow: var(--glass-shadow-strong), 0 0 40px color-mix(in srgb, var(--marketing-cosmic-cyan) 8%, transparent);
                max-height: calc(100vh - 96px);
                overflow-y: auto;
                opacity: 0;
            }

            .nav-dropdown.open .nav-dropdown-menu {
                display: grid;
                animation: nav-menu-in var(--motion-duration-layout) var(--motion-ease-emphasized) forwards;
            }

            @keyframes nav-menu-in {
                to {
                    opacity: 1;
                    transform: translateX(-50%) translateY(0) scale(1);
                }
            }

            .product-nav-card {
                position: relative;
                display: flex;
                flex-direction: column;
                align-items: flex-start;
                gap: var(--space-3);
                padding: var(--space-4) var(--space-3);
                color: var(--marketing-cosmic-muted);
                text-decoration: none;
                border-radius: var(--radius-md);
                border: 1px solid var(--marketing-cosmic-panel-border);
                background: var(--marketing-cosmic-glass);
                overflow: hidden;
                transition: var(--motion-transition-interactive);
                opacity: 0;
            }

            .nav-dropdown.open .product-nav-card,
            .mobile-menu.active .product-nav-card {
                animation: nav-tile-in var(--motion-duration-layout) var(--motion-ease-emphasized) both;
            }

            .nav-dropdown.open .product-nav-card:nth-child(1),
            .mobile-menu.active .product-nav-card:nth-child(1) { animation-delay: 0.02s; }
            .nav-dropdown.open .product-nav-card:nth-child(2),
            .mobile-menu.active .product-nav-card:nth-child(2) { animation-delay: 0.05s; }
            .nav-dropdown.open .product-nav-card:nth-child(3),
            .mobile-menu.active .product-nav-card:nth-child(3) { animation-delay: 0.08s; }
            .nav-dropdown.open .product-nav-card:nth-child(4),
            .mobile-menu.active .product-nav-card:nth-child(4) { animation-delay: 0.11s; }
            .nav-dropdown.open .product-nav-card:nth-child(5),
            .mobile-menu.active .product-nav-card:nth-child(5) { animation-delay: 0.14s; }
            .nav-dropdown.open .product-nav-card:nth-child(6),
            .mobile-menu.active .product-nav-card:nth-child(6) { animation-delay: 0.17s; }
            .nav-dropdown.open .product-nav-card:nth-child(7),
            .mobile-menu.active .product-nav-card:nth-child(7) { animation-delay: 0.20s; }
            .nav-dropdown.open .product-nav-card:nth-child(8),
            .mobile-menu.active .product-nav-card:nth-child(8) { animation-delay: 0.23s; }
            .nav-dropdown.open .product-nav-card:nth-child(9),
            .mobile-menu.active .product-nav-card:nth-child(9) { animation-delay: 0.26s; }
            .nav-dropdown.open .product-nav-card:nth-child(10),
            .mobile-menu.active .product-nav-card:nth-child(10) { animation-delay: 0.29s; }

            @keyframes nav-tile-in {
                from {
                    opacity: 0;
                    transform: translateY(10px) scale(0.94);
                }
                to {
                    opacity: 1;
                    transform: translateY(0) scale(1);
                }
            }

            .product-nav-card::before {
                content: '';
                position: absolute;
                inset: 0;
                border-radius: inherit;
                background: radial-gradient(
                    120px circle at var(--tile-glow-x, 50%) var(--tile-glow-y, 0%),
                    color-mix(in srgb, var(--marketing-cosmic-cyan) 14%, transparent),
                    transparent 70%
                );
                opacity: 0;
                transition: opacity var(--motion-duration-enter) var(--motion-ease-standard);
                pointer-events: none;
            }

            .product-nav-card:hover,
            .product-nav-card:focus-visible {
                border-color: color-mix(in srgb, var(--marketing-cosmic-cyan) 42%, transparent);
                color: var(--marketing-cosmic-text);
                transform: translateY(-3px);
                box-shadow:
                    var(--glass-shadow-medium),
                    0 0 24px color-mix(in srgb, var(--marketing-cosmic-cyan) 14%, transparent);
            }

            .product-nav-card:hover::before,
            .product-nav-card:focus-visible::before {
                opacity: 1;
            }

            .product-nav-card-icon {
                width: 34px;
                height: 34px;
                flex-shrink: 0;
                display: flex;
                align-items: center;
                justify-content: center;
                border-radius: 10px;
                background: color-mix(in srgb, var(--marketing-cosmic-cyan) 10%, transparent);
                border: 1px solid color-mix(in srgb, var(--marketing-cosmic-cyan) 18%, transparent);
                transition: var(--motion-transition-interactive);
            }

            .product-nav-card-icon img {
                width: 22px;
                height: 22px;
                object-fit: contain;
            }

            .product-nav-card:hover .product-nav-card-icon,
            .product-nav-card:focus-visible .product-nav-card-icon {
                background: color-mix(in srgb, var(--marketing-cosmic-cyan) 20%, transparent);
                border-color: color-mix(in srgb, var(--marketing-cosmic-cyan) 45%, transparent);
                box-shadow: 0 0 16px color-mix(in srgb, var(--marketing-cosmic-cyan) 35%, transparent);
                transform: scale(1.06);
            }

            .product-nav-card-content {
                display: flex;
                flex-direction: column;
                gap: 3px;
            }

            .product-nav-card-title {
                font-family: var(--font-sans);
                font-size: 14px;
                font-weight: 600;
                color: var(--marketing-cosmic-text);
                letter-spacing: -0.01em;
            }

            .product-nav-card-desc {
                font-family: var(--font-sans);
                font-size: 11px;
                line-height: 1.4;
                color: var(--marketing-cosmic-muted);
            }

            @media (max-width: 1400px) {
                .nav-dropdown-menu {
                    min-width: 480px;
                    grid-template-columns: repeat(2, 1fr);
                }
            }
            
            .header-actions {
                display: flex;
                align-items: center;
                gap: 16px;
                flex: 0 0 auto;
                min-width: 0;
            }
            
            .lang-switcher {
                display: flex;
                align-items: center;
                gap: 4px;
                background: transparent;
                border: none;
                color: var(--text-secondary);
                font-family: var(--font-sans);
                font-size: 14px;
            }
            
            .lang-option {
                border: 0;
                background: transparent;
                padding: 4px 8px;
                color: var(--text-secondary);
                font: inherit;
                cursor: pointer;
                transition: color 0.3s;
            }
            
            .lang-option.active {
                color: var(--text-secondary);
            }
            
            .lang-option:hover {
                color: var(--accent);
            }
            
            .lang-separator {
                color: var(--text-disabled);
            }

            .theme-toggle {
                width: 34px;
                height: 34px;
                border: 1px solid var(--glass-border-medium);
                border-radius: 50%;
                display: grid;
                place-items: center;
                color: var(--text-secondary);
                background: var(--glass-bg-subtle);
                cursor: pointer;
                transition: var(--motion-transition-interactive);
            }

            .theme-toggle:hover {
                color: var(--accent);
                border-color: var(--accent);
                transform: translateY(-1px);
            }
            
            .login-btn {
                display: flex;
                padding: 8px 20px;
                background: var(--platform-btn-primary-bg);
                border: none;
                border-radius: 0;
                clip-path: var(--marketing-cosmic-btn-clip);
                color: var(--platform-btn-primary-text);
                font-family: var(--font-sans);
                font-size: 14px;
                font-weight: 500;
                cursor: pointer;
                transition: background 0.3s;
                white-space: nowrap;
            }

            .login-btn:hover {
                background: var(--platform-btn-primary-bg-hover);
            }

            .dashboard-btn {
                display: flex;
                padding: 8px 20px;
                background: transparent;
                border: 1px solid var(--accent);
                border-radius: 0;
                clip-path: var(--marketing-cosmic-btn-clip);
                color: var(--text-secondary);
                font-family: var(--font-sans);
                font-size: 14px;
                font-weight: 500;
                cursor: pointer;
                transition: var(--motion-transition-interactive);
                white-space: nowrap;
                text-decoration: none;
            }
            
            .dashboard-btn:hover {
                background: var(--accent);
                color: var(--text-on-accent);
            }
            
            .burger {
                display: flex;
                flex-direction: column;
                gap: 4px;
                background: none;
                border: none;
                cursor: pointer;
                padding: 8px;
            }
            
            .burger-line {
                width: 24px;
                height: 2px;
                background: var(--text-secondary);
                transition: var(--motion-transition-interactive);
            }
            
            .burger.active .burger-line:nth-child(1) {
                transform: rotate(45deg) translateY(7px);
            }
            
            .burger.active .burger-line:nth-child(2) {
                opacity: 0;
            }
            
            .burger.active .burger-line:nth-child(3) {
                transform: rotate(-45deg) translateY(-7px);
            }
            
            .mobile-menu {
                position: fixed;
                inset: 0;
                top: var(--marketing-header-height);
                box-sizing: border-box;
                padding:
                    clamp(var(--space-3), 2.5vw, var(--space-6))
                    max(var(--space-3), env(safe-area-inset-right, 0px))
                    max(var(--space-4), env(safe-area-inset-bottom, 0px))
                    max(var(--space-3), env(safe-area-inset-left, 0px));
                z-index: 10000;
                background:
                    radial-gradient(38rem circle at 16% 0%, var(--marketing-cosmic-nebula-a), transparent 72%),
                    radial-gradient(42rem circle at 92% 18%, var(--marketing-cosmic-nebula-b), transparent 76%),
                    var(--marketing-cosmic-bg);
                overflow-y: auto;
                overscroll-behavior: contain;
                -webkit-overflow-scrolling: touch;
                min-height: calc(100vh - var(--marketing-header-height));
                min-height: calc(100dvh - var(--marketing-header-height));
                max-width: 100vw;
                opacity: 0;
                visibility: hidden;
                pointer-events: none;
                transform: translate3d(0, -0.5rem, 0);
                transition:
                    opacity var(--motion-duration-enter) var(--motion-ease-decelerate),
                    transform var(--motion-duration-enter) var(--motion-ease-decelerate),
                    visibility 0s linear var(--motion-duration-enter);
            }

            .mobile-menu.active {
                opacity: 1;
                visibility: visible;
                pointer-events: auto;
                transform: translate3d(0, 0, 0);
                transition-delay: 0s;
            }

            .mobile-menu-panel {
                width: min(100%, 68rem);
                margin: 0 auto;
                box-sizing: border-box;
                display: flex;
                flex-direction: column;
                gap: var(--space-5);
                padding: clamp(var(--space-4), 3vw, var(--space-8));
                border: 1px solid var(--marketing-cosmic-panel-border);
                border-radius: var(--radius-2xl);
                background: var(--marketing-cosmic-panel-bg);
                box-shadow: var(--marketing-cosmic-panel-shadow);
                backdrop-filter: blur(var(--glass-blur-medium));
            }

            .mobile-menu-primary {
                display: grid;
                grid-template-columns: repeat(2, minmax(0, 1fr));
                gap: var(--space-3);
            }

            .mobile-primary-link {
                position: relative;
                display: flex;
                align-items: center;
                justify-content: space-between;
                gap: var(--space-3);
                min-height: 3.5rem;
                box-sizing: border-box;
                padding: 0 var(--space-4);
                border: 1px solid var(--marketing-cosmic-panel-border);
                border-radius: var(--radius-lg);
                background: var(--marketing-cosmic-glass);
                color: var(--marketing-cosmic-text);
                font-family: var(--font-sans);
                font-size: var(--text-base);
                font-weight: 600;
                line-height: 1.2;
                text-decoration: none;
                transition: var(--motion-transition-interactive);
            }

            .mobile-primary-link platform-icon {
                color: var(--marketing-cosmic-cyan);
                transition: transform var(--motion-duration-micro) var(--motion-ease-standard);
            }

            .mobile-primary-link:hover,
            .mobile-primary-link:focus-visible {
                border-color: var(--marketing-cosmic-panel-border-strong);
                background: var(--marketing-cosmic-glass-strong);
                color: var(--marketing-cosmic-text);
            }

            .mobile-primary-link:hover platform-icon,
            .mobile-primary-link:focus-visible platform-icon {
                transform: translateX(0.25rem);
            }

            .mobile-products-group {
                display: flex;
                flex-direction: column;
                gap: var(--space-3);
                width: 100%;
                box-sizing: border-box;
            }

            .mobile-section-heading {
                display: flex;
                align-items: center;
                gap: var(--space-3);
                min-height: 1.5rem;
            }

            .mobile-section-title {
                font-family: var(--font-mono);
                font-size: var(--text-xs);
                font-weight: 600;
                color: var(--marketing-cosmic-label);
                text-transform: uppercase;
                letter-spacing: 0.1em;
                white-space: nowrap;
            }

            .mobile-section-line {
                height: 1px;
                flex: 1;
                background: var(--marketing-cosmic-line);
            }

            .mobile-products-grid {
                display: grid;
                grid-template-columns: repeat(2, minmax(0, 1fr));
                gap: var(--space-3);
            }

            .mobile-product-card {
                min-width: 0;
                min-height: 9.25rem;
                padding: var(--space-3);
                gap: var(--space-2);
                border-radius: var(--radius-lg);
                background: var(--marketing-cosmic-glass);
            }

            .mobile-product-card .product-nav-card-icon {
                width: 2rem;
                height: 2rem;
                border-radius: var(--radius-sm);
            }

            .mobile-product-card .product-nav-card-icon img {
                width: 1.25rem;
                height: 1.25rem;
            }

            .mobile-product-card .product-nav-card-content {
                min-width: 0;
            }

            .mobile-product-card .product-nav-card-title {
                font-size: var(--text-sm);
                line-height: 1.2;
            }

            .mobile-product-card .product-nav-card-desc {
                color: var(--marketing-cosmic-muted);
                font-size: var(--text-xs);
                line-height: 1.35;
            }

            .mobile-menu-secondary {
                display: flex;
                flex-direction: column;
                gap: var(--space-3);
                width: 100%;
                box-sizing: border-box;
            }

            .mobile-secondary-grid {
                display: grid;
                grid-template-columns: repeat(2, minmax(0, 1fr));
                gap: var(--space-2);
            }

            .mobile-secondary-link {
                display: flex;
                align-items: center;
                justify-content: center;
                min-height: 2.75rem;
                box-sizing: border-box;
                padding: 0 var(--space-3);
                border: 1px solid var(--marketing-cosmic-panel-border);
                border-radius: var(--radius-md);
                background: color-mix(in srgb, var(--marketing-cosmic-glass) 72%, transparent);
                color: var(--marketing-cosmic-muted);
                font-family: var(--font-sans);
                font-size: var(--text-sm);
                font-weight: 500;
                line-height: 1.2;
                text-align: center;
                text-decoration: none;
                transition: var(--motion-transition-interactive);
            }

            .mobile-secondary-link:hover,
            .mobile-secondary-link:focus-visible {
                border-color: var(--marketing-cosmic-panel-border-strong);
                background: var(--marketing-cosmic-glass-strong);
                color: var(--marketing-cosmic-text);
            }

            .mobile-menu-footer {
                padding-top: var(--space-4);
                border-top: 1px solid var(--marketing-cosmic-line);
            }

            .mobile-menu .login-btn,
            .mobile-menu .dashboard-btn {
                display: flex;
                align-items: center;
                justify-content: center;
                box-sizing: border-box;
                width: 100%;
                min-height: 3.25rem;
                padding: 0 var(--space-5);
                font-size: var(--text-lg);
                text-align: center;
            }

            .mobile-menu a:focus-visible,
            .mobile-menu button:focus-visible {
                outline: 2px solid var(--marketing-cosmic-cyan);
                outline-offset: 2px;
            }

            @media (prefers-reduced-motion: reduce) {
                .mobile-menu,
                .product-nav-card,
                .nav-dropdown.open .product-nav-card,
                .mobile-menu.active .product-nav-card,
                .product-nav-card::before,
                .product-nav-card-icon,
                .mobile-primary-link,
                .mobile-primary-link platform-icon,
                .mobile-secondary-link {
                    animation: none;
                    transition: none;
                }

                .product-nav-card {
                    opacity: 1;
                    transform: none;
                }
            }

            @media (max-width: 390px) {
                .mobile-menu-panel {
                    gap: var(--space-4);
                    border-radius: var(--radius-xl);
                }

                .mobile-products-grid {
                    gap: var(--space-2);
                }

                .mobile-product-card {
                    min-height: 8.75rem;
                    padding: var(--space-2);
                }
            }

            @media (min-width: 640px) {
                .mobile-menu-primary {
                    gap: var(--space-4);
                }

                .mobile-primary-link {
                    min-height: 4rem;
                    font-size: var(--text-lg);
                }

                .mobile-products-grid {
                    grid-template-columns: repeat(3, minmax(0, 1fr));
                    gap: var(--space-4);
                }

                .mobile-product-card {
                    min-height: 10rem;
                    padding: var(--space-4);
                }

                .mobile-secondary-grid {
                    grid-template-columns: repeat(3, minmax(0, 1fr));
                    gap: var(--space-3);
                }
            }

            @media (min-width: 1024px) {
                .mobile-products-grid {
                    grid-template-columns: repeat(4, minmax(0, 1fr));
                }

                .mobile-secondary-grid {
                    grid-template-columns: repeat(5, minmax(0, 1fr));
                }
            }

            /* Шапка: CTA только в нижней части выезжающего меню, без дубля рядом с бургером */
            @media (max-width: 1099px) {
                .header-actions > .login-btn,
                .header-actions > .dashboard-btn {
                    display: none;
                }
            }
            
            @media (max-width: 480px) {
                .header-container {
                    gap: 8px;
                    padding-block: max(16px, var(--platform-safe-top)) max(16px, var(--platform-safe-bottom));
                    padding-inline: max(
                        12px,
                        var(--platform-safe-left),
                        var(--platform-safe-right)
                    );
                }
            
                .header-actions {
                    gap: 6px;
                }

                .header-actions > .login-btn,
                .header-actions > .dashboard-btn {
                    padding: 6px 12px;
                    font-size: 12px;
                }
            }
            
            @media (min-width: 768px) {
                .header-container {
                    padding: 24px 40px;
                }
                
                .logo-icon {
                    width: 36px;
                    height: 36px;
                }
                
                .logo-text {
                    font-size: 20px;
                }
                
                .lang-switcher {
                    display: flex;
                }
                
                .login-btn,
                .dashboard-btn {
                    display: block;
                }
            }
            
            @media (min-width: 1500px) {
                .nav {
                    display: flex;
                }
                
                .burger,
                .mobile-menu {
                    display: none;
                }
            }
            
            /*
             * The expanded navigation needs more than a 1440px viewport in RU.
             * Enabling it earlier makes the non-wrapping links push actions off-screen.
             */
            @media (min-width: 1800px) {
                .header-container {
                    max-width: 1680px;
                    padding: 30px 56px;
                }
                
                .logo-icon {
                    width: 40px;
                    height: 40px;
                }
                
                .logo-text {
                    font-size: 22px;
                }
                
                .lang-switcher {
                    font-size: 16px;
                }
                
                .login-btn {
                    padding: 10px 24px;
                    font-size: 16px;
                }
                
                .nav {
                    gap: 26px;
                }
                
                .nav a.nav-link:any-link,
                button.nav-dropdown-trigger {
                    font-size: 20px;
                }
                
                .login-btn,
                .dashboard-btn {
                    padding: 12px 24px;
                    font-size: 18px;
                }
            }
            
        `
    ];

    static override properties: PropertyDeclarations = {
        mobileMenuOpen: { type: Boolean },
        productsDropdownOpen: { type: Boolean }
    }
    declare mobileMenuOpen: boolean;
    declare productsDropdownOpen: boolean;
    private _headerResizeObserver: ResizeObserver | null = null;
;

    constructor() {
        super();
        this.mobileMenuOpen = false;
        this.productsDropdownOpen = false;
        this._authSel = this.select((s) => ({ status: s.auth.status, user: s.auth.user }));
        this._localeSel = this.select((s) => s.i18n.locale);
        this._themeSel = this.select((s) => s.theme.mode);
    }
    private _authSel: SelectController<any>;
    private _localeSel: SelectController<any>;
    private _themeSel: SelectController<any>;


    get isAuthenticated() {
        const v = this._authSel.value;
        return !!(v && v.status === 'authenticated');
    }

    get user() {
        const v = this._authSel.value;
        if (!v || !v.user) return null;
        if (v.user.raw) return v.user.raw;
        return v.user;
    }

    _lt(key: string) {
        return this.t(key);
    }

    _toggleMobileMenu() {
        this.mobileMenuOpen = !this.mobileMenuOpen;
    }

    _closeMobileMenu() {
        this.mobileMenuOpen = false;
    }

    override updated(changedProperties: PropertyValues<this>): void {
        super.updated(changedProperties);
        if (changedProperties.has('mobileMenuOpen') && this.mobileMenuOpen) {
            const firstLink = this.shadowRoot?.querySelector('.mobile-menu a');
            if (firstLink instanceof HTMLElement) {
                firstLink.focus();
            }
        }
    }

    _onMobileMenuShellClick(e: Event) {
        if (e.target === e.currentTarget) {
            this._closeMobileMenu();
        }
    }

    _handleKeydown(e: KeyboardEvent) {
        if (e.key !== 'Escape') {
            return;
        }
        if (this.mobileMenuOpen) {
            e.preventDefault();
            this._closeMobileMenu();
            const burger = this.shadowRoot?.querySelector('.burger');
            if (burger instanceof HTMLElement) {
                burger.focus();
            }
        }
        if (this.productsDropdownOpen) {
            e.preventDefault();
            this._closeProductsDropdown();
        }
    }

    _onHeaderBarClick(e: Event) {
        if (!this.mobileMenuOpen) {
            return;
        }
        const path = e.composedPath();
        const burger = this.shadowRoot?.querySelector('.burger');
        if (burger && path.includes(burger)) {
            return;
        }
        this._closeMobileMenu();
    }

    _setLang(lang: string) {
        if (lang !== 'ru' && lang !== 'en') {
            throw new Error(`LandingHeader._setLang: invalid locale "${lang}"`);
        }
        if (this._localeSel.value === lang) {
            return;
        }
        this.setLocale(lang);
        // URL следует локали: /en/* — английское зеркало, без префикса — ru.
        // pushState без router-события: routeKey тот же, меняется только видимый путь.
        const path = window.location.pathname.replace(/\/+$/, '') || '/';
        if (lang === 'en' && !(path === '/en' || path.startsWith('/en/'))) {
            history.pushState({}, '', path === '/' ? '/en' : `/en${path}`);
        } else if (lang === 'ru' && (path === '/en' || path.startsWith('/en/'))) {
            history.pushState({}, '', path === '/en' ? '/' : path.slice('/en'.length));
        }
    }

    _toggleTheme() {
        const mode = this._themeSel.value;
        if (mode !== 'dark' && mode !== 'light') {
            throw new Error(`LandingHeader._toggleTheme: invalid theme "${mode}"`);
        }
        this.setTheme(mode === 'dark' ? 'light' : 'dark');
    }

    _navigateRoute(routeKey: string) {
        this.navigate(routeKey);
    }

    _resolveLandingPage() {
        const root = this.getRootNode();
        if (!(root instanceof ShadowRoot)) {
            return null;
        }
        const host = root.host;
        if (host?.tagName?.toLowerCase() !== 'landing-page') {
            return null;
        }
        return host;
    }

    _scrollToLandingSection(sectionId: string) {
        const page = this._resolveLandingPage();
        if (!page) {
            return;
        }
        const target = page.shadowRoot?.getElementById(sectionId);
        if (!target) {
            return;
        }
        target.scrollIntoView({ behavior: 'smooth', block: 'start' });
    }

    _handleNavClick(e: Event) {
        const target = e.currentTarget;
        if (!(target instanceof Element)) {
            throw new Error('landing-header: nav click target required');
        }
        const href = target.getAttribute('href');
        if (typeof href === 'string' && href.startsWith('#')) {
            e.preventDefault();
            const sectionId = href.slice(1);
            if (this._resolveLandingPage()) {
                this._scrollToLandingSection(sectionId);
            } else if (isAllowedLandingScrollSectionId(sectionId)) {
                storePendingLandingSectionTarget(sectionId);
                this.navigate('landing');
            }
        } else if (typeof href === 'string' && hasOwnKey(INTERNAL_HREF_TO_ROUTE, href)) {
            e.preventDefault();
            this._navigateRoute(INTERNAL_HREF_TO_ROUTE[href]);
        }
        this._closeMobileMenu();
        this._closeProductsDropdown();
    }

    _toggleProductsDropdown(e: Event) {
        e.preventDefault();
        e.stopPropagation();
        this.productsDropdownOpen = !this.productsDropdownOpen;
    }

    _closeProductsDropdown() {
        this.productsDropdownOpen = false;
    }

    _onDropdownPointerMove(e: PointerEvent) {
        const item = (e.target as Element).closest?.('.product-nav-card');
        if (!(item instanceof HTMLElement)) return;
        const r = item.getBoundingClientRect();
        item.style.setProperty('--tile-glow-x', `${e.clientX - r.left}px`);
        item.style.setProperty('--tile-glow-y', `${e.clientY - r.top}px`);
    }

    override connectedCallback(): void {
        super.connectedCallback();
        this._handleOutsideClick = this._handleOutsideClick.bind(this);
        this._handleKeydown = this._handleKeydown.bind(this);
        this._syncLandingHeaderHeight = this._syncLandingHeaderHeight.bind(this);
        this.useDomEvent(document, 'click', this._handleOutsideClick);
        this.useDomEvent(document, 'keydown', this._handleKeydown);
        this.useDomEvent(window, 'resize', () => {
            if (window.innerWidth >= 1500) {
                this._closeMobileMenu();
            }
        });
    }

    override firstUpdated() {
        this._headerResizeObserver = new ResizeObserver(() => {
            this._syncLandingHeaderHeight();
        });
        this._headerResizeObserver.observe(this);
        this._syncLandingHeaderHeight();
    }

    override disconnectedCallback(): void {
        if (this._headerResizeObserver !== null) {
            this._headerResizeObserver.disconnect();
            this._headerResizeObserver = null;
        }
        document.documentElement.style.removeProperty('--marketing-header-height');
        super.disconnectedCallback();
    }

    _syncLandingHeaderHeight() {
        const headerHeightPx = Math.ceil(this.getBoundingClientRect().height);
        if (headerHeightPx <= 0) {
            throw new Error('landing-header: header height must be positive');
        }
        document.documentElement.style.setProperty('--marketing-header-height', `${headerHeightPx}px`);
    }

    _handleOutsideClick(e: Event) {
        const path = e.composedPath();
        const dropdown = this.shadowRoot?.querySelector('.nav-dropdown');
        if (dropdown && !path.includes(dropdown)) {
            this._closeProductsDropdown();
        }
    }

    _handleLoginClick() {
        this.openModal('auth.login');
    }

    _renderProductNavCard(href: string, iconSrc: string, title: string, desc: string, mobile: boolean): TemplateResult {
        return html`
            <a
                href=${href}
                class=${classMap({ 'product-nav-card': true, 'mobile-product-card': mobile })}
                @click=${this._handleNavClick}
            >
                <div class="product-nav-card-icon">
                    <img src=${iconSrc} alt="" aria-hidden="true" />
                </div>
                <div class="product-nav-card-content">
                    <span class="product-nav-card-title">${title}</span>
                    <span class="product-nav-card-desc">${desc}</span>
                </div>
            </a>
        `;
    }

    override render(): TemplateResult {
        const uiLocale = this._localeSel.value;
        const themeMode = this._themeSel.value;
        if (themeMode !== 'dark' && themeMode !== 'light') {
            throw new Error(`LandingHeader.render: invalid theme "${themeMode}"`);
        }
        const h = (sub: string) => this._lt(`header.${sub}`);
        const brand = getPlatformBrandBootstrap();
        if (!brand) {
            throw new Error('landing-header: platform brand bootstrap required');
        }
        return html`
            <header class="header-container" @click=${this._onHeaderBarClick}>
                <a href="/" class="logo" @click=${this._closeMobileMenu}>
                    <img class="logo-wordmark" src="/static/core/assets/service_logos/linnex_test.png" alt="${brand.platformName}" />
                </a>
                
                <nav class="nav">
                    <a href="#about" class="nav-link" @click=${this._handleNavClick}>${h('anchor_about')}</a>
                    <a href="#abilities" class="nav-link" @click=${this._handleNavClick}>${h('features')}</a>
                    <div class=${classMap({ 'nav-dropdown': true, 'open': this.productsDropdownOpen })}>
                        <button
                            class="nav-dropdown-trigger"
                            aria-haspopup="true"
                            aria-expanded=${this.productsDropdownOpen ? 'true' : 'false'}
                            aria-controls="landing-products-menu"
                            @click=${this._toggleProductsDropdown}
                        >
                            ${h('solutions')}
                            <platform-icon name="arrow-down" size="12"></platform-icon>
                        </button>
                        <div id="landing-products-menu" class="nav-dropdown-menu" @pointermove=${this._onDropdownPointerMove}>
                            ${this._renderProductNavCard(
                                '/products/linnex-agent',
                                '/static/core/assets/service_logos/linnex_agent_logo.svg',
                                h('product_linnex_agent_title'),
                                h('product_linnex_agent_desc'),
                                false,
                            )}
                            ${this._renderProductNavCard(
                                '/products/agents',
                                '/static/core/assets/service_logos/agents_logo.svg',
                                h('product_agents_title'),
                                h('product_agents_desc'),
                                false,
                            )}
                            ${this._renderProductNavCard(
                                '/products/worktracker',
                                '/static/core/assets/service_logos/worktracker_logo.svg',
                                h('product_worktracker_title'),
                                h('product_worktracker_desc'),
                                false,
                            )}
                            ${this._renderProductNavCard(
                                '/products/stock',
                                '/static/core/assets/service_logos/stock_logo.svg',
                                h('product_stock_title'),
                                h('product_stock_desc'),
                                false,
                            )}
                            ${this._renderProductNavCard(
                                '/products/crm',
                                '/static/core/assets/service_logos/crm_logo.svg',
                                h('product_crm_title'),
                                h('product_crm_desc'),
                                false,
                            )}
                            ${this._renderProductNavCard(
                                '/products/sync',
                                '/static/core/assets/service_logos/sync_logo.svg',
                                h('product_sync_title'),
                                h('product_sync_desc'),
                                false,
                            )}
                            ${this._renderProductNavCard(
                                '/products/documents',
                                '/static/core/assets/service_logos/documents_logo.svg',
                                h('product_documents_title'),
                                h('product_documents_desc'),
                                false,
                            )}
                            ${this._renderProductNavCard(
                                '/products/wiki',
                                '/static/core/assets/service_logos/wiki_logo.svg',
                                h('product_wiki_title'),
                                h('product_wiki_desc'),
                                false,
                            )}
                            ${this._renderProductNavCard(
                                '/products/shop',
                                '/static/core/assets/service_logos/shop_logo.svg',
                                h('product_shop_title'),
                                h('product_shop_desc'),
                                false,
                            )}
                            ${this._renderProductNavCard(
                                '/products/geo',
                                '/static/core/assets/service_logos/geo_logo.svg',
                                h('product_geo_title'),
                                h('product_geo_desc'),
                                false,
                            )}
                        </div>
                    </div>
                    <a href="/documentation" class="nav-link">${h('docs')}</a>
                    <a href="/support" class="nav-link" @click=${this._handleNavClick}>${h('support')}</a>
                    <a href="/blog" class="nav-link" @click=${this._handleNavClick}>${h('blog')}</a>
                    <a href="/about" class="nav-link" @click=${this._handleNavClick}>${h('company_page')}</a>
                    <a href="/roadmap" class="nav-link" @click=${this._handleNavClick}>${h('roadmap')}</a>
                </nav>
                
                <div class="header-actions">
                    <div class="lang-switcher">
                        <button
                            type="button"
                            class=${classMap({ 'lang-option': true, active: uiLocale === 'en' })}
                            @click=${() => void this._setLang('en')}
                        >en</button>
                        <span class="lang-separator">|</span>
                        <button
                            type="button"
                            class=${classMap({ 'lang-option': true, active: uiLocale === 'ru' })}
                            @click=${() => void this._setLang('ru')}
                        >ru</button>
                    </div>

                    <button
                        class="theme-toggle"
                        type="button"
                        title=${themeMode === 'dark' ? h('theme_light') : h('theme_dark')}
                        aria-label=${themeMode === 'dark' ? h('theme_light') : h('theme_dark')}
                        @click=${this._toggleTheme}
                    >
                        <platform-icon name=${themeMode === 'dark' ? 'sun' : 'moon'} size="17"></platform-icon>
                    </button>
                    
                    ${this.isAuthenticated
                        ? html`<a href="/dashboard" class="dashboard-btn" @click=${this._handleNavClick}>${h('dashboard')}</a>`
                        : html`<button class="login-btn" @click=${this._handleLoginClick}>${h('login')}</button>`
                    }
                    
                    <button 
                        class=${classMap({ burger: true, active: this.mobileMenuOpen })}
                        @click=${this._toggleMobileMenu}
                        aria-label=${h('mobile_nav_aria')}
                        aria-expanded=${this.mobileMenuOpen ? 'true' : 'false'}
                        aria-controls="landing-mobile-menu"
                    >
                        <span class="burger-line"></span>
                        <span class="burger-line"></span>
                        <span class="burger-line"></span>
                    </button>
                </div>
            </header>
            
            <div
                id="landing-mobile-menu"
                class=${classMap({ 'mobile-menu': true, active: this.mobileMenuOpen })}
                role="dialog"
                aria-modal="true"
                aria-label=${h('mobile_nav_aria')}
                @click=${this._onMobileMenuShellClick}
            >
                <div class="mobile-menu-panel">
                    <nav class="mobile-menu-primary" aria-label=${h('mobile_nav_aria')}>
                        <a href="#about" class="mobile-primary-link" @click=${this._handleNavClick}>
                            <span>${h('anchor_about')}</span>
                            <platform-icon name="chevron-right" size="16"></platform-icon>
                        </a>
                        <a href="#abilities" class="mobile-primary-link" @click=${this._handleNavClick}>
                            <span>${h('features')}</span>
                            <platform-icon name="chevron-right" size="16"></platform-icon>
                        </a>
                    </nav>

                    <div class="mobile-products-group">
                        <div class="mobile-section-heading">
                            <span class="mobile-section-title">${h('solutions')}</span>
                            <span class="mobile-section-line"></span>
                        </div>
                        <div class="mobile-products-grid" @pointermove=${this._onDropdownPointerMove}>
                            ${this._renderProductNavCard(
                                '/products/linnex-agent',
                                '/static/core/assets/service_logos/linnex_agent_logo.svg',
                                h('product_linnex_agent_title'),
                                h('product_linnex_agent_desc'),
                                true,
                            )}
                            ${this._renderProductNavCard(
                                '/products/agents',
                                '/static/core/assets/service_logos/agents_logo.svg',
                                h('product_agents_title'),
                                h('product_agents_desc'),
                                true,
                            )}
                            ${this._renderProductNavCard(
                                '/products/worktracker',
                                '/static/core/assets/service_logos/worktracker_logo.svg',
                                h('product_worktracker_title'),
                                h('product_worktracker_desc'),
                                true,
                            )}
                            ${this._renderProductNavCard(
                                '/products/stock',
                                '/static/core/assets/service_logos/stock_logo.svg',
                                h('product_stock_title'),
                                h('product_stock_desc'),
                                true,
                            )}
                            ${this._renderProductNavCard(
                                '/products/crm',
                                '/static/core/assets/service_logos/crm_logo.svg',
                                h('product_crm_title'),
                                h('product_crm_desc'),
                                true,
                            )}
                            ${this._renderProductNavCard(
                                '/products/sync',
                                '/static/core/assets/service_logos/sync_logo.svg',
                                h('product_sync_title'),
                                h('product_sync_desc'),
                                true,
                            )}
                            ${this._renderProductNavCard(
                                '/products/documents',
                                '/static/core/assets/service_logos/documents_logo.svg',
                                h('product_documents_title'),
                                h('product_documents_desc'),
                                true,
                            )}
                            ${this._renderProductNavCard(
                                '/products/wiki',
                                '/static/core/assets/service_logos/wiki_logo.svg',
                                h('product_wiki_title'),
                                h('product_wiki_desc'),
                                true,
                            )}
                            ${this._renderProductNavCard(
                                '/products/shop',
                                '/static/core/assets/service_logos/shop_logo.svg',
                                h('product_shop_title'),
                                h('product_shop_desc'),
                                true,
                            )}
                            ${this._renderProductNavCard(
                                '/products/geo',
                                '/static/core/assets/service_logos/geo_logo.svg',
                                h('product_geo_title'),
                                h('product_geo_desc'),
                                true,
                            )}
                        </div>
                    </div>

                    <nav class="mobile-menu-secondary" aria-label=${h('mobile_nav_aria')}>
                        <div class="mobile-section-heading">
                            <span class="mobile-section-title">${h('mobile_nav_aria')}</span>
                            <span class="mobile-section-line"></span>
                        </div>
                        <div class="mobile-secondary-grid">
                            <a href="/documentation" class="mobile-secondary-link" @click=${this._handleNavClick}>${h('docs')}</a>
                            <a href="/support" class="mobile-secondary-link" @click=${this._handleNavClick}>${h('support')}</a>
                            <a href="/blog" class="mobile-secondary-link" @click=${this._handleNavClick}>${h('blog')}</a>
                            <a href="/about" class="mobile-secondary-link" @click=${this._handleNavClick}>${h('company_page')}</a>
                            <a href="/roadmap" class="mobile-secondary-link" @click=${this._handleNavClick}>${h('roadmap')}</a>
                        </div>
                    </nav>

                    <div class="mobile-menu-footer">
                        ${this.isAuthenticated
                            ? html`<a href="/dashboard" class="dashboard-btn" @click=${this._handleNavClick}>${h('dashboard')}</a>`
                            : html`<button class="login-btn" @click=${() => {
                                this._closeMobileMenu();
                                this._handleLoginClick();
                            }}>${h('login')}</button>`}
                    </div>
                </div>
            </div>
        `;
    }
}

customElements.define('landing-header', LandingHeader);
