/**
 * Marketing / product landing section layouts — core Design System.
 * Только semantic tokens из tokens.css; без локальных brand hex.
 */
import { css } from 'lit';
import { glassStyles } from './glass.styles.js';

export const marketingPageHostStyles = css`
    :host {
        display: block;
        width: 100%;
        min-height: var(--app-vh, 100vh);
        background: var(--marketing-page-bg);
        color: var(--text-primary);
        --marketing-product-accent: var(--accent);
        --marketing-product-accent-subtle: var(--accent-subtle);
    }

    :host([product-accent='success']) {
        --marketing-product-accent: var(--success);
        --marketing-product-accent-subtle: var(--success-bg);
    }

    :host([product-accent='accent-secondary']) {
        --marketing-product-accent: var(--accent-secondary);
        --marketing-product-accent-subtle: var(--accent-secondary-subtle);
    }

    .marketing-page-container {
        width: 100%;
        /* clip, а не hidden: hidden превращает контейнер в scroll container
           (overflow-y вычисляется в auto) и ломает position: sticky пин-секций. */
        overflow-x: clip;
    }
`;

export const marketingHeroStyles = css`
    .marketing-hero {
        max-width: var(--marketing-content-max-width);
        margin: 0 auto;
        padding: var(--marketing-hero-padding-top) var(--marketing-section-padding-x)
            var(--space-12);
        text-align: center;
        background: var(--marketing-hero-bg);
    }

    .marketing-hero-badge {
        display: inline-block;
        padding: var(--space-2) var(--space-5);
        background: var(--marketing-product-accent-subtle);
        border: 1px solid var(--glass-border-medium);
        border-radius: var(--radius-full);
        font-size: var(--text-sm);
        font-weight: var(--font-medium);
        color: var(--marketing-product-accent);
        margin-bottom: var(--space-6);
    }

    .marketing-hero-title {
        font-size: var(--text-display-md);
        font-weight: var(--font-semibold);
        line-height: var(--leading-tight);
        letter-spacing: var(--tracking-tight);
        margin: 0 0 var(--space-6);
        background: var(--marketing-hero-title-gradient);
        -webkit-background-clip: text;
        -webkit-text-fill-color: transparent;
        background-clip: text;
    }

    .marketing-hero-shot {
        max-width: 62.5rem;
        margin: 0 auto var(--space-8);
        border-radius: var(--marketing-shot-radius);
        overflow: hidden;
        border: 1px solid var(--marketing-shot-border);
        box-shadow: var(--marketing-shot-shadow);
    }

    .marketing-hero-shot img {
        width: 100%;
        height: auto;
        display: block;
    }

    .marketing-hero-description {
        font-size: var(--text-lg);
        line-height: var(--leading-relaxed);
        color: var(--text-secondary);
        max-width: 43.75rem;
        margin: 0 auto var(--space-10);
    }

    .marketing-hero-cta {
        margin-top: var(--space-2);
    }

    @media (min-width: 768px) {
        .marketing-hero {
            padding-top: calc(var(--space-16) + var(--space-4));
            padding-bottom: var(--space-16);
        }
    }
`;

export const marketingFeatureGridStyles = css`
    .marketing-features {
        max-width: var(--marketing-content-max-width);
        margin: 0 auto;
        padding: var(--space-12) var(--marketing-section-padding-x);
    }

    .marketing-features-grid {
        display: grid;
        grid-template-columns: 1fr;
        gap: var(--space-6);
    }

    .marketing-feature-card {
        border-radius: var(--radius-xl);
        padding: var(--space-8);
    }

    .marketing-feature-card::before {
        content: '';
        display: block;
        width: 2.75rem;
        height: 0.25rem;
        border-radius: var(--radius-sm);
        margin-bottom: var(--space-5);
        background: var(--accent-gradient);
    }

    .marketing-feature-title {
        font-size: var(--text-xl);
        font-weight: var(--font-semibold);
        margin: 0 0 var(--space-3);
        color: var(--text-primary);
    }

    .marketing-feature-description {
        font-size: var(--text-base);
        line-height: var(--leading-relaxed);
        color: var(--text-secondary);
        margin: 0;
    }

    @media (min-width: 768px) {
        .marketing-features-grid {
            grid-template-columns: repeat(2, 1fr);
        }
    }

    @media (min-width: 1024px) {
        .marketing-features-grid {
            grid-template-columns: repeat(4, 1fr);
        }
    }
`;

export const marketingStepsStyles = css`
    .marketing-steps {
        padding: var(--marketing-section-padding-y) var(--marketing-section-padding-x);
        background: var(--glass-tint-subtle);
    }

    .marketing-steps-container {
        max-width: var(--marketing-content-max-width);
        margin: 0 auto;
    }

    .marketing-steps-title {
        font-size: var(--text-section-title);
        font-weight: var(--font-semibold);
        text-align: center;
        margin: 0 0 var(--space-12);
        color: var(--text-primary);
    }

    .marketing-steps-grid {
        display: grid;
        grid-template-columns: 1fr;
        gap: var(--space-8);
    }

    .marketing-step-item {
        display: flex;
        gap: var(--space-5);
        align-items: flex-start;
    }

    .marketing-step-number {
        flex-shrink: 0;
        width: 2.75rem;
        height: 2.75rem;
        border-radius: var(--radius-full);
        display: flex;
        align-items: center;
        justify-content: center;
        font-size: var(--text-lg);
        font-weight: var(--font-semibold);
        color: var(--text-primary);
        background: var(--marketing-product-accent-subtle);
        border: 1px solid var(--glass-border-medium);
    }

    .marketing-step-content h3 {
        font-size: var(--text-lg);
        font-weight: var(--font-semibold);
        margin: 0 0 var(--space-2);
        color: var(--text-primary);
    }

    .marketing-step-content p {
        font-size: var(--text-base);
        line-height: var(--leading-relaxed);
        color: var(--text-secondary);
        margin: 0;
    }

    @media (min-width: 768px) {
        .marketing-steps-grid {
            grid-template-columns: repeat(2, 1fr);
        }
    }

    @media (min-width: 1024px) {
        .marketing-steps-grid {
            grid-template-columns: repeat(4, 1fr);
        }
    }
`;

export const marketingUseCasesStyles = css`
    .marketing-use-cases {
        max-width: var(--marketing-content-max-width);
        margin: 0 auto;
        padding: var(--marketing-section-padding-y) var(--marketing-section-padding-x);
    }

    .marketing-use-cases-title {
        font-size: var(--text-section-title);
        font-weight: var(--font-semibold);
        text-align: center;
        margin: 0 0 var(--space-10);
        color: var(--text-primary);
    }

    .marketing-use-cases-grid {
        display: grid;
        grid-template-columns: 1fr;
        gap: var(--space-4);
    }

    .marketing-use-case-item {
        display: flex;
        align-items: center;
        gap: var(--space-4);
        padding: var(--space-5);
        border-radius: var(--radius-lg);
        border: 1px solid var(--glass-border-medium);
        background: var(--glass-bg-subtle);
    }

    .marketing-use-case-num {
        flex-shrink: 0;
        width: 2rem;
        height: 2rem;
        border-radius: var(--radius-full);
        display: flex;
        align-items: center;
        justify-content: center;
        font-size: var(--text-sm);
        font-weight: var(--font-semibold);
        color: var(--marketing-product-accent);
        background: var(--marketing-product-accent-subtle);
    }

    .marketing-use-case-text {
        font-size: var(--text-base);
        line-height: var(--leading-normal);
        color: var(--text-primary);
    }

    @media (min-width: 768px) {
        .marketing-use-cases-grid {
            grid-template-columns: repeat(2, 1fr);
        }
    }
`;

export const marketingGalleryStyles = css`
    .marketing-gallery {
        max-width: var(--marketing-content-max-width);
        margin: 0 auto;
        padding: 0 var(--marketing-section-padding-x) var(--space-12);
    }

    .marketing-gallery-grid {
        display: grid;
        grid-template-columns: 1fr;
        gap: var(--space-6);
    }

    @media (min-width: 768px) {
        .marketing-gallery-grid {
            grid-template-columns: repeat(2, 1fr);
        }
    }
`;

export const marketingBenefitsStyles = css`
    .marketing-benefits {
        background: var(--marketing-benefits-band-bg);
        border-top: 1px solid var(--marketing-benefits-band-border);
        border-bottom: 1px solid var(--marketing-benefits-band-border);
        padding: var(--marketing-section-padding-y) var(--marketing-section-padding-x);
    }

    .marketing-benefits-container {
        max-width: var(--marketing-content-max-width);
        margin: 0 auto;
    }

    .marketing-benefits-title {
        font-size: var(--text-section-title);
        font-weight: var(--font-semibold);
        text-align: center;
        margin: 0 0 var(--space-12);
        color: var(--text-primary);
    }

    .marketing-benefits-grid {
        display: grid;
        grid-template-columns: 1fr;
        gap: var(--space-8);
    }

    .marketing-benefit-item {
        display: flex;
        align-items: flex-start;
        gap: var(--space-5);
    }

    .marketing-benefit-marker {
        flex-shrink: 0;
        width: 0.25rem;
        min-height: 3.25rem;
        border-radius: var(--radius-sm);
        margin-top: var(--space-1);
        background: var(--accent-gradient);
    }

    .marketing-benefit-content h3 {
        font-size: var(--text-lg);
        font-weight: var(--font-semibold);
        margin: 0 0 var(--space-2);
        color: var(--text-primary);
    }

    .marketing-benefit-content p {
        font-size: var(--text-base);
        line-height: var(--leading-relaxed);
        color: var(--text-secondary);
        margin: 0;
    }

    @media (min-width: 768px) {
        .marketing-benefits-grid {
            grid-template-columns: repeat(2, 1fr);
        }
    }

    @media (min-width: 1024px) {
        .marketing-benefits-grid {
            grid-template-columns: repeat(3, 1fr);
        }
    }
`;

export const marketingFaqStyles = css`
    .marketing-faq {
        padding: var(--marketing-section-padding-y) var(--marketing-section-padding-x);
        max-width: var(--marketing-narrow-max-width);
        margin: 0 auto;
    }

    .marketing-faq-title {
        font-size: var(--text-section-title);
        font-weight: var(--font-semibold);
        text-align: center;
        margin: 0 0 var(--space-10);
        color: var(--text-primary);
    }

    .marketing-faq-list {
        display: flex;
        flex-direction: column;
        gap: var(--space-3);
    }

    details.marketing-faq-item {
        border: 1px solid var(--glass-border-medium);
        border-radius: var(--radius-lg);
        padding: 0 var(--space-5);
        background: var(--glass-bg-subtle);
    }

    details.marketing-faq-item summary {
        cursor: pointer;
        font-weight: var(--font-semibold);
        font-size: var(--text-base);
        padding: var(--space-4) 0;
        list-style: none;
        color: var(--text-primary);
    }

    details.marketing-faq-item summary::-webkit-details-marker {
        display: none;
    }

    .marketing-faq-answer {
        font-size: var(--text-base);
        line-height: var(--leading-relaxed);
        color: var(--text-secondary);
        padding: 0 0 var(--space-4);
        margin: 0;
    }
`;

export const marketingCtaStyles = css`
    .marketing-cta {
        max-width: var(--marketing-narrow-max-width);
        margin: 0 auto;
        padding: var(--marketing-section-padding-y) var(--marketing-section-padding-x);
        text-align: center;
    }

    .marketing-cta-title {
        font-size: var(--text-section-title);
        font-weight: var(--font-semibold);
        margin: 0 0 var(--space-4);
        color: var(--text-primary);
    }

    .marketing-cta-subtitle {
        font-size: var(--text-lg);
        color: var(--text-secondary);
        margin: 0 0 var(--space-8);
    }

    .marketing-back-link {
        display: inline-flex;
        align-items: center;
        gap: var(--space-2);
        padding: var(--space-3) var(--space-6);
        color: var(--text-secondary);
        text-decoration: none;
        font-size: var(--text-base);
        transition: var(--motion-transition-interactive);
        margin-top: var(--space-6);
    }

    .marketing-back-link:hover {
        color: var(--marketing-product-accent);
    }
`;

export const marketingDownloadStyles = css`
    .marketing-download {
        max-width: var(--marketing-narrow-max-width);
        margin: 0 auto;
        padding: 0 var(--marketing-section-padding-x) var(--marketing-section-padding-y);
        text-align: center;
    }

    .marketing-download-logo {
        width: 5rem;
        height: 5rem;
        margin: 0 auto var(--space-8);
        border-radius: var(--radius-xl);
        display: flex;
        align-items: center;
        justify-content: center;
        background: var(--accent-subtle);
        border: 1px solid var(--glass-border-medium);
        overflow: hidden;
    }

    .marketing-download-logo img {
        width: 3rem;
        height: 3rem;
        object-fit: contain;
    }

    .marketing-release-banner {
        margin: 0 auto var(--space-6);
        max-width: 45rem;
        padding: var(--space-3) var(--space-4);
        border-radius: var(--radius-md);
        font-size: var(--text-sm);
        text-align: center;
    }

    .marketing-release-banner[data-ready='true'] {
        background: var(--success-bg);
        border: 1px solid var(--success-border);
        color: var(--success);
    }

    .marketing-release-banner[data-ready='false'] {
        background: var(--error-bg);
        border: 1px solid var(--error-border);
        color: var(--error);
    }

    .marketing-download-title {
        font-size: var(--text-3xl);
        font-weight: var(--font-bold);
        margin: 0 0 var(--space-3);
        color: var(--text-primary);
    }

    .marketing-download-subtitle {
        font-size: var(--text-lg);
        line-height: var(--leading-relaxed);
        color: var(--text-secondary);
        margin: 0 auto var(--space-8);
        max-width: 40rem;
    }

    .marketing-download-actions {
        display: flex;
        flex-wrap: wrap;
        justify-content: center;
        gap: var(--space-3);
        margin-bottom: var(--space-6);
    }

    .marketing-download-other {
        margin-bottom: var(--space-10);
    }

    .marketing-download-other-label {
        display: block;
        font-size: var(--text-sm);
        color: var(--text-tertiary);
        margin-bottom: var(--space-3);
    }

    .marketing-download-other-grid {
        display: flex;
        flex-wrap: wrap;
        justify-content: center;
        gap: var(--space-2);
    }

    .marketing-download-other-grid .marketing-download-link--secondary {
        padding: var(--space-2) var(--space-4);
        font-size: var(--text-sm);
    }

    .marketing-download-quickstart {
        max-width: 34rem;
        margin: 0 auto;
        text-align: left;
    }

    .marketing-download-quickstart-title {
        font-size: var(--text-lg);
        font-weight: var(--font-semibold);
        color: var(--text-primary);
        margin: 0 0 var(--space-3);
        text-align: center;
    }

    .marketing-download-quickstart-list {
        margin: 0;
        padding-left: var(--space-6);
        color: var(--text-secondary);
        font-size: var(--text-base);
        line-height: var(--leading-relaxed);
    }

    .marketing-download-quickstart-list li {
        margin-bottom: var(--space-2);
    }

    .marketing-download-quickstart-list code {
        font-family: var(--font-mono);
        font-size: var(--text-sm);
        background: var(--accent-subtle);
        padding: 0 var(--space-1);
        border-radius: var(--radius-sm);
    }

    .marketing-download-link {
        display: inline-flex;
        align-items: center;
        justify-content: center;
        gap: var(--space-2);
        padding: var(--space-4) var(--space-8);
        border-radius: var(--btn-radius);
        font-size: var(--text-lg);
        font-weight: var(--font-medium);
        text-decoration: none;
        transition: var(--motion-transition-interactive);
        box-sizing: border-box;
    }

    a.marketing-download-link.marketing-download-link--primary,
    a.marketing-download-link.marketing-download-link--primary:hover,
    a.marketing-download-link.marketing-download-link--primary:visited,
    a.marketing-download-link.marketing-download-link--primary:active {
        color: var(--platform-btn-primary-text);
        -webkit-text-fill-color: currentColor;
        background: var(--platform-btn-primary-bg);
        box-shadow: var(--platform-btn-primary-shadow);
    }

    a.marketing-download-link.marketing-download-link--primary:hover {
        background: var(--platform-btn-primary-bg-hover);
        box-shadow: var(--platform-btn-primary-shadow-hover);
        transform: translateY(-1px);
    }

    a.marketing-download-link.marketing-download-link--secondary,
    a.marketing-download-link.marketing-download-link--secondary:hover,
    a.marketing-download-link.marketing-download-link--secondary:visited,
    a.marketing-download-link.marketing-download-link--secondary:active {
        color: var(--platform-btn-secondary-text);
        -webkit-text-fill-color: currentColor;
        background: var(--platform-btn-secondary-bg);
        border: 1px solid var(--glass-border-medium);
    }

    a.marketing-download-link.marketing-download-link--secondary:hover {
        background: var(--platform-btn-secondary-bg-hover);
    }

    .marketing-download-login {
        margin-top: var(--space-8);
        font-size: var(--text-base);
        color: var(--text-secondary);
    }

    .marketing-download-login a {
        color: var(--accent);
        text-decoration: none;
    }

    .marketing-download-login a:hover {
        text-decoration: underline;
    }

    .marketing-download-footer-note {
        margin-top: var(--space-6);
        font-size: var(--text-sm);
        color: var(--text-tertiary);
    }
`;

export const marketingContentStyles = css`
    .marketing-content {
        max-width: var(--marketing-narrow-max-width);
        margin: 0 auto;
        padding: var(--marketing-hero-padding-top) var(--marketing-section-padding-x)
            var(--marketing-section-padding-y);
        box-sizing: border-box;
    }

    .marketing-content-hero {
        text-align: center;
        margin-bottom: var(--space-10);
    }

    .marketing-content-title {
        font-size: var(--text-display-sm);
        font-weight: var(--font-semibold);
        line-height: var(--leading-tight);
        letter-spacing: var(--tracking-tight);
        margin: 0 0 var(--space-4);
        color: var(--text-primary);
    }

    .marketing-content-lede {
        font-size: var(--text-lg);
        line-height: var(--leading-relaxed);
        color: var(--text-secondary);
        margin: 0 auto;
        max-width: 36rem;
    }

    .marketing-content-stack {
        display: flex;
        flex-direction: column;
        gap: var(--space-6);
    }

    .marketing-content-panel {
        border-radius: var(--radius-xl);
        padding: var(--space-8);
    }

    .marketing-content-panel-compact {
        padding: var(--space-6) var(--space-8);
    }

    .marketing-content-section-label {
        font-size: var(--text-xs);
        font-weight: var(--font-semibold);
        text-transform: uppercase;
        letter-spacing: var(--tracking-wide);
        color: var(--text-tertiary);
        margin: 0 0 var(--space-4);
    }

    .marketing-contact-row {
        display: flex;
        align-items: flex-start;
        gap: var(--space-4);
    }

    .marketing-contact-icon {
        flex-shrink: 0;
        width: 2.5rem;
        height: 2.5rem;
        border-radius: var(--radius-md);
        display: flex;
        align-items: center;
        justify-content: center;
        background: var(--accent-subtle);
        border: 1px solid var(--glass-border-medium);
        color: var(--accent);
    }

    a.marketing-contact-link,
    a.marketing-contact-link:any-link {
        color: var(--accent);
        font-size: var(--text-lg);
        font-weight: var(--font-medium);
        word-break: break-all;
        text-decoration: none;
    }

    a.marketing-contact-link:hover {
        text-decoration: underline;
    }

    .marketing-form-stack {
        display: flex;
        flex-direction: column;
        gap: var(--space-5);
    }

    .marketing-form-actions {
        margin-top: var(--space-2);
    }

    .marketing-form-status {
        font-size: var(--text-sm);
        margin-top: var(--space-3);
        min-height: 1.25em;
    }

    .marketing-form-status.is-error {
        color: var(--error);
    }

    .marketing-form-status.is-ok {
        color: var(--success);
    }

    .marketing-form-note {
        font-size: var(--text-sm);
        color: var(--text-tertiary);
        margin-top: var(--space-4);
        line-height: var(--leading-relaxed);
    }

    .marketing-content-aside {
        margin-top: var(--space-10);
        padding-top: var(--space-6);
        border-top: 1px solid var(--glass-border-subtle);
        text-align: center;
    }

    a.marketing-content-aside-link,
    a.marketing-content-aside-link:any-link {
        color: var(--accent);
        display: inline-flex;
        align-items: center;
        gap: var(--space-2);
        font-size: var(--text-sm);
        text-decoration: none;
    }

    a.marketing-content-aside-link:hover {
        text-decoration: underline;
    }

    .marketing-prose {
        overflow-wrap: anywhere;
        --text-secondary: color-mix(in srgb, var(--text-primary) 65%, var(--marketing-cosmic-muted));
    }

    .marketing-prose h2 {
        font-size: var(--text-xl);
        font-weight: var(--font-semibold);
        margin: var(--space-8) 0 var(--space-3);
        color: var(--text-primary);
    }

    .marketing-prose h2:first-child {
        margin-top: 0;
    }

    .marketing-prose p {
        font-size: var(--text-base);
        line-height: var(--leading-relaxed);
        color: var(--text-secondary);
        margin: 0 0 var(--space-4);
    }

    .marketing-prose ul,
    .marketing-prose ol {
        padding-left: var(--space-5);
        margin: 0 0 var(--space-4);
    }

    .marketing-prose li {
        font-size: var(--text-base);
        line-height: var(--leading-relaxed);
        color: var(--text-secondary);
        margin-bottom: var(--space-2);
    }

    .marketing-prose .updated {
        color: var(--text-tertiary);
        font-size: var(--text-sm);
        margin-bottom: var(--space-8);
    }

    .marketing-prose figure {
        margin: var(--space-6) 0 var(--space-8);
    }

    .marketing-prose figure img,
    .marketing-prose .cover img {
        display: block;
        width: 100%;
        height: auto;
        border-radius: var(--radius-xl);
        border: 1px solid var(--border-subtle);
        box-shadow: var(--marketing-shot-shadow);
    }

    .marketing-prose figcaption {
        margin-top: var(--space-2);
        font-size: var(--text-sm);
        line-height: var(--leading-normal);
        color: var(--text-tertiary);
        text-align: center;
    }

    .marketing-prose .cover {
        margin: 0 0 var(--space-8);
    }

    .marketing-content-card-cover {
        display: block;
        width: calc(100% + var(--space-8) * 2);
        margin: calc(var(--space-6) * -1) calc(var(--space-8) * -1) var(--space-4);
        border-radius: var(--radius-xl) var(--radius-xl) 0 0;
        aspect-ratio: 8 / 5;
        object-fit: cover;
    }

    .marketing-content-card-list {
        list-style: none;
        padding: 0;
        margin: 0;
        display: flex;
        flex-direction: column;
        gap: var(--space-4);
    }

    .marketing-content-card {
        border-radius: var(--radius-xl);
        padding: var(--space-6) var(--space-8);
    }

    .marketing-content-card-title {
        font-size: var(--text-lg);
        font-weight: var(--font-semibold);
        margin: 0 0 var(--space-2);
        color: var(--text-primary);
    }

    .marketing-content-card-summary {
        font-size: var(--text-base);
        line-height: var(--leading-relaxed);
        color: var(--text-secondary);
        margin: 0 0 var(--space-4);
    }

    .marketing-text-link {
        background: transparent;
        border: none;
        color: var(--accent);
        font: inherit;
        font-size: var(--text-base);
        font-weight: var(--font-medium);
        cursor: pointer;
        padding: 0;
        text-decoration: underline;
    }

    .marketing-text-muted {
        color: var(--text-tertiary);
        font-size: var(--text-sm);
        line-height: var(--leading-relaxed);
    }

    .marketing-text-error {
        color: var(--error);
        font-size: var(--text-base);
    }

    .marketing-content-cta {
        margin-top: var(--space-10);
        padding-top: var(--space-8);
        border-top: 1px solid var(--glass-border-subtle);
    }
`;

export const marketingStatsStyles = css`
    .marketing-stats {
        max-width: var(--marketing-content-max-width);
        margin: 0 auto;
        padding: var(--marketing-section-padding-y) var(--marketing-section-padding-x);
    }

    .marketing-stat-row {
        display: grid;
        grid-template-columns: minmax(16rem, 0.9fr) 1.1fr;
        gap: var(--space-8);
        align-items: baseline;
        padding: var(--space-8) 0;
        border-top: 1px solid var(--glass-border-subtle);
    }

    .marketing-stat-row:last-child {
        border-bottom: 1px solid var(--glass-border-subtle);
    }

    .marketing-stat-value {
        font-size: clamp(3rem, 5.6vw, 4.75rem);
        font-weight: var(--font-bold);
        letter-spacing: var(--tracking-tight);
        line-height: var(--leading-tight);
        color: var(--marketing-product-accent);
        font-variant-numeric: tabular-nums;
        white-space: nowrap;
    }

    .marketing-stat-label {
        font-size: var(--text-xl);
        font-weight: var(--font-semibold);
        color: var(--text-primary);
        margin: 0 0 var(--space-2);
    }

    .marketing-stat-note {
        font-size: var(--text-base);
        line-height: var(--leading-relaxed);
        color: var(--text-secondary);
        margin: 0;
    }

    @media (max-width: 768px) {
        .marketing-stat-row {
            grid-template-columns: 1fr;
            gap: var(--space-3);
            padding: var(--space-6) 0;
        }
    }
`;

export const marketingModelStyles = css`
    .marketing-model {
        max-width: var(--marketing-content-max-width);
        margin: 0 auto;
        padding: var(--marketing-section-padding-y) var(--marketing-section-padding-x);
    }

    .marketing-model-head {
        display: grid;
        grid-template-columns: minmax(9rem, 0.35fr) 1fr;
        gap: var(--space-8);
        align-items: baseline;
        margin-bottom: var(--space-8);
    }

    .marketing-model-label {
        font-size: var(--text-xs);
        font-weight: var(--font-semibold);
        text-transform: uppercase;
        letter-spacing: var(--tracking-wide);
        color: var(--text-tertiary);
        margin: 0;
    }

    .marketing-model-title {
        font-size: var(--text-section-title);
        font-weight: var(--font-semibold);
        color: var(--text-primary);
        margin: 0 0 var(--space-3);
    }

    .marketing-model-sub {
        font-size: var(--text-lg);
        line-height: var(--leading-relaxed);
        color: var(--text-secondary);
        margin: 0;
        max-width: 46rem;
    }

    @media (max-width: 768px) {
        .marketing-model-head {
            grid-template-columns: 1fr;
            gap: var(--space-3);
        }
    }
`;

export const marketingCompareStyles = css`
    .marketing-compare {
        max-width: var(--marketing-content-max-width);
        margin: 0 auto;
        padding: var(--marketing-section-padding-y) var(--marketing-section-padding-x);
    }

    .marketing-compare-head {
        display: grid;
        grid-template-columns: minmax(9rem, 0.35fr) 1fr;
        gap: var(--space-8);
        align-items: baseline;
        margin-bottom: var(--space-8);
    }

    .marketing-compare-label {
        font-size: var(--text-xs);
        font-weight: var(--font-semibold);
        text-transform: uppercase;
        letter-spacing: var(--tracking-wide);
        color: var(--text-tertiary);
        margin: 0;
    }

    .marketing-compare-title {
        font-size: var(--text-section-title);
        font-weight: var(--font-semibold);
        color: var(--text-primary);
        margin: 0 0 var(--space-3);
    }

    .marketing-compare-sub {
        font-size: var(--text-lg);
        line-height: var(--leading-relaxed);
        color: var(--text-secondary);
        margin: 0;
        max-width: 46rem;
    }

    .marketing-gridtable {
        border: 1px solid var(--glass-border-medium);
        border-radius: var(--radius-xl);
        overflow: hidden;
        background: var(--glass-bg-subtle);
    }

    .marketing-gridtable-row {
        display: grid;
        border-top: 1px solid var(--glass-border-subtle);
    }

    .marketing-gridtable-row:first-child {
        border-top: none;
    }

    .marketing-gridtable-row--head {
        background: var(--glass-bg-subtle);
    }

    .marketing-gridtable-cell {
        padding: var(--space-4) var(--space-5);
        font-size: var(--text-base);
        line-height: var(--leading-normal);
        color: var(--text-secondary);
        border-left: 1px solid var(--glass-border-subtle);
    }

    .marketing-gridtable-cell:first-child {
        border-left: none;
        color: var(--text-primary);
        font-weight: var(--font-medium);
    }

    .marketing-gridtable-row--head .marketing-gridtable-cell {
        font-weight: var(--font-semibold);
        color: var(--text-primary);
        font-size: var(--text-sm);
        letter-spacing: var(--tracking-wide);
        text-transform: uppercase;
    }

    .marketing-gridtable-cell--ours {
        background: var(--marketing-product-accent-subtle);
        color: var(--text-primary);
    }

    .marketing-gridtable-row--head .marketing-gridtable-cell--ours {
        color: var(--marketing-product-accent);
    }

    .marketing-gridtable-cell--dim {
        color: var(--text-tertiary);
    }

    .marketing-compare-verdict {
        margin-top: var(--space-6);
        padding: var(--space-5) var(--space-6);
        border-radius: var(--radius-lg);
        border: 1px solid var(--glass-border-medium);
        background: var(--marketing-product-accent-subtle);
        font-size: var(--text-lg);
        font-weight: var(--font-medium);
        line-height: var(--leading-relaxed);
        color: var(--text-primary);
    }

    .marketing-compare-note {
        margin-top: var(--space-4);
        font-size: var(--text-base);
        line-height: var(--leading-relaxed);
        color: var(--text-secondary);
        max-width: 46rem;
    }

    @media (max-width: 900px) {
        .marketing-gridtable {
            overflow-x: auto;
        }

        .marketing-gridtable-row {
            min-width: 40rem;
        }

        .marketing-compare-head {
            grid-template-columns: 1fr;
            gap: var(--space-3);
        }
    }
`;

export const marketingCycleStyles = css`
    .marketing-cycle {
        max-width: var(--marketing-content-max-width);
        margin: 0 auto;
        padding: var(--marketing-section-padding-y) var(--marketing-section-padding-x);
    }

    .marketing-cycle-head {
        display: grid;
        grid-template-columns: minmax(9rem, 0.35fr) 1fr;
        gap: var(--space-8);
        align-items: baseline;
        margin-bottom: var(--space-8);
    }

    .marketing-cycle-label {
        font-size: var(--text-xs);
        font-weight: var(--font-semibold);
        text-transform: uppercase;
        letter-spacing: var(--tracking-wide);
        color: var(--text-tertiary);
        margin: 0;
    }

    .marketing-cycle-title {
        font-size: var(--text-section-title);
        font-weight: var(--font-semibold);
        color: var(--text-primary);
        margin: 0 0 var(--space-3);
    }

    .marketing-cycle-sub {
        font-size: var(--text-lg);
        line-height: var(--leading-relaxed);
        color: var(--text-secondary);
        margin: 0;
        max-width: 46rem;
    }

    .marketing-cycle-step {
        display: grid;
        grid-template-columns: 5.5rem 1.05fr 1.25fr;
        gap: var(--space-8);
        padding: var(--space-8) 0;
        border-top: 1px solid var(--glass-border-subtle);
        align-items: start;
    }

    .marketing-cycle-num {
        font-size: clamp(2.5rem, 4vw, 3.5rem);
        font-weight: var(--font-bold);
        letter-spacing: var(--tracking-tight);
        line-height: var(--leading-tight);
        color: var(--text-tertiary);
        font-variant-numeric: tabular-nums;
    }

    .marketing-cycle-name {
        font-size: var(--text-xl);
        font-weight: var(--font-semibold);
        color: var(--text-primary);
        margin: 0 0 var(--space-3);
    }

    .marketing-cycle-pain {
        font-size: var(--text-base);
        line-height: var(--leading-relaxed);
        color: var(--text-tertiary);
        margin: 0;
    }

    .marketing-cycle-sol {
        font-size: var(--text-base);
        line-height: var(--leading-relaxed);
        color: var(--text-secondary);
        margin: 0 0 var(--space-4);
    }

    .marketing-cycle-loss {
        display: inline-flex;
        align-items: baseline;
        gap: var(--space-2);
        padding: var(--space-2) var(--space-4);
        border-radius: var(--radius-md);
        border: 1px solid var(--error-border);
        background: var(--error-bg);
        color: var(--error);
        font-size: var(--text-sm);
        font-weight: var(--font-semibold);
    }

    .marketing-cycle-total {
        margin-top: var(--space-4);
        padding: var(--space-6) var(--space-8);
        border-radius: var(--radius-xl);
        border: 1px solid var(--glass-border-medium);
        background: var(--glass-bg-subtle);
        display: flex;
        align-items: baseline;
        justify-content: space-between;
        gap: var(--space-6);
        flex-wrap: wrap;
    }

    .marketing-cycle-total-label {
        font-size: var(--text-lg);
        color: var(--text-secondary);
        margin: 0;
    }

    .marketing-cycle-total-value {
        font-size: var(--text-2xl);
        font-weight: var(--font-bold);
        color: var(--error);
        font-variant-numeric: tabular-nums;
        white-space: nowrap;
    }

    @media (max-width: 768px) {
        .marketing-cycle-head {
            grid-template-columns: 1fr;
            gap: var(--space-3);
        }

        .marketing-cycle-step {
            grid-template-columns: 1fr;
            gap: var(--space-3);
            padding: var(--space-6) 0;
        }
    }
`;

export const marketingScreensStyles = css`
    .marketing-screens {
        max-width: var(--marketing-content-max-width);
        margin: 0 auto;
        padding: var(--marketing-section-padding-y) var(--marketing-section-padding-x);
    }

    .marketing-screens-title {
        font-size: var(--text-section-title);
        font-weight: var(--font-semibold);
        color: var(--text-primary);
        margin: 0 0 var(--space-3);
        text-align: center;
    }

    .marketing-screens-sub {
        font-size: var(--text-lg);
        line-height: var(--leading-relaxed);
        color: var(--text-secondary);
        margin: 0 auto var(--space-10);
        max-width: 44rem;
        text-align: center;
    }

    .marketing-screen-row {
        display: grid;
        grid-template-columns: minmax(13rem, 0.32fr) 1fr;
        gap: var(--space-8);
        align-items: start;
        padding: var(--space-8) 0;
        border-top: 1px solid var(--glass-border-subtle);
    }

    .marketing-screen-caption {
        font-size: var(--text-base);
        line-height: var(--leading-relaxed);
        color: var(--text-secondary);
        margin: 0;
    }

    .marketing-screen-caption strong {
        display: block;
        font-size: var(--text-xl);
        font-weight: var(--font-semibold);
        color: var(--text-primary);
        margin-bottom: var(--space-2);
    }

    @media (max-width: 900px) {
        .marketing-screen-row {
            grid-template-columns: 1fr;
            gap: var(--space-4);
        }
    }
`;

export const marketingDigestStyles = css`
    .marketing-digest {
        max-width: var(--marketing-content-max-width);
        margin: 0 auto;
        padding: var(--marketing-section-padding-y) var(--marketing-section-padding-x);
    }

    .marketing-digest-title {
        font-size: var(--text-section-title);
        font-weight: var(--font-semibold);
        color: var(--text-primary);
        margin: 0 0 var(--space-3);
        text-align: center;
    }

    .marketing-digest-sub {
        font-size: var(--text-lg);
        line-height: var(--leading-relaxed);
        color: var(--text-secondary);
        margin: 0 auto var(--space-10);
        max-width: 44rem;
        text-align: center;
    }

    .marketing-digest-grid {
        display: grid;
        grid-template-columns: minmax(19rem, 0.38fr) 1fr;
        gap: var(--space-8);
        align-items: start;
    }

    .marketing-digest-card {
        border-radius: var(--radius-xl);
        padding: var(--space-6);
        border: 1px solid var(--glass-border-medium);
        background: var(--marketing-product-accent-subtle);
    }

    .marketing-digest-when {
        font-size: var(--text-xs);
        font-weight: var(--font-semibold);
        letter-spacing: var(--tracking-wide);
        text-transform: uppercase;
        color: var(--marketing-product-accent);
        margin: 0 0 var(--space-3);
    }

    .marketing-digest-card-title {
        font-size: var(--text-xl);
        font-weight: var(--font-semibold);
        color: var(--text-primary);
        margin: 0 0 var(--space-5);
    }

    .marketing-digest-row {
        display: flex;
        justify-content: space-between;
        align-items: baseline;
        gap: var(--space-4);
        padding: var(--space-2) 0;
        border-top: 1px solid var(--glass-border-subtle);
        font-size: var(--text-base);
    }

    .marketing-digest-row-k {
        color: var(--text-secondary);
    }

    .marketing-digest-row-v {
        font-weight: var(--font-semibold);
        color: var(--text-primary);
        text-align: right;
        font-variant-numeric: tabular-nums;
        white-space: nowrap;
    }

    .marketing-digest-tip {
        margin-top: var(--space-5);
        padding: var(--space-4) var(--space-5);
        border-radius: var(--radius-lg);
        border: 1px solid var(--glass-border-medium);
        background: var(--glass-bg-subtle);
        font-size: var(--text-sm);
        line-height: var(--leading-relaxed);
        color: var(--text-secondary);
    }

    .marketing-digest-tip strong {
        color: var(--marketing-product-accent);
    }

    .marketing-digest-chips {
        display: flex;
        flex-wrap: wrap;
        gap: var(--space-3);
        margin-top: var(--space-6);
    }

    .marketing-digest-chip {
        padding: var(--space-2) var(--space-4);
        border-radius: var(--radius-full);
        border: 1px solid var(--glass-border-medium);
        background: var(--glass-bg-subtle);
        font-size: var(--text-sm);
        color: var(--text-secondary);
        white-space: nowrap;
    }

    @media (max-width: 900px) {
        .marketing-digest-grid {
            grid-template-columns: 1fr;
        }
    }
`;

export const marketingRoiStyles = css`
    .marketing-roi {
        max-width: var(--marketing-narrow-max-width);
        margin: 0 auto;
        padding: var(--marketing-section-padding-y) var(--marketing-section-padding-x);
    }

    .marketing-roi-head {
        display: grid;
        grid-template-columns: minmax(9rem, 0.35fr) 1fr;
        gap: var(--space-8);
        align-items: baseline;
        margin-bottom: var(--space-8);
    }

    .marketing-roi-label {
        font-size: var(--text-xs);
        font-weight: var(--font-semibold);
        text-transform: uppercase;
        letter-spacing: var(--tracking-wide);
        color: var(--text-tertiary);
        margin: 0;
    }

    .marketing-roi-title {
        font-size: var(--text-section-title);
        font-weight: var(--font-semibold);
        color: var(--text-primary);
        margin: 0 0 var(--space-3);
    }

    .marketing-roi-sub {
        font-size: var(--text-lg);
        line-height: var(--leading-relaxed);
        color: var(--text-secondary);
        margin: 0;
    }

    .marketing-roi-note {
        margin-top: var(--space-4);
        font-size: var(--text-sm);
        color: var(--text-tertiary);
    }

    @media (max-width: 768px) {
        .marketing-roi-head {
            grid-template-columns: 1fr;
            gap: var(--space-3);
        }
    }
`;

export const marketingPublicContentPageStyles = [
    glassStyles,
    marketingPageHostStyles,
    marketingContentStyles,
];

export const marketingProductPageStyles = [
    glassStyles,
    marketingPageHostStyles,
    marketingHeroStyles,
    marketingFeatureGridStyles,
    marketingStepsStyles,
    marketingUseCasesStyles,
    marketingGalleryStyles,
    marketingBenefitsStyles,
    marketingFaqStyles,
    marketingCtaStyles,
    marketingDownloadStyles,
    marketingStatsStyles,
    marketingModelStyles,
    marketingCompareStyles,
    marketingCycleStyles,
    marketingScreensStyles,
    marketingDigestStyles,
    marketingRoiStyles,
];
