/**
 * О нас на лендинге — о нас и статистика
 */
import { html, css } from 'lit';
import { unsafeHTML } from 'lit/directives/unsafe-html.js';
import { PlatformElement } from '@platform/lib/platform-element/index.js';
import type {CSSResultGroup, TemplateResult} from 'lit';
export class LandingAbout extends PlatformElement {
    static i18nNamespace = 'landing';

    static override styles: CSSResultGroup = [
        PlatformElement.styles,
        css`
            :host {
                display: block;
                padding: 80px 20px;
            }
            
            .about-container {
                max-width: 1440px;
                margin: 0 auto;
            }
            
            .about-header {
                text-align: center;
                margin-bottom: 60px;
            }
            
            .about-title {
                font-family: var(--font-sans); letter-spacing: var(--tracking-tight);
                font-size: 32px;
                font-weight: 500;
                line-height: 1.3;
                color: var(--text-secondary);
                margin: 0 0 24px 0;
            }
            
            .about-description {
                font-family: var(--font-sans);
                font-size: 16px;
                line-height: 1.6;
                color: var(--text-secondary);
                max-width: 800px;
                margin: 0 auto;
            }
            
            .stats-grid {
                display: grid;
                grid-template-columns: 1fr;
                gap: 20px;
                margin-bottom: 60px;
            }
            
            .stat-card {
                background: radial-gradient(circle at top left, color-mix(in srgb, var(--accent) 10%, transparent), transparent);
                border: 1px solid var(--glass-border-medium);
                border-radius: 20px;
                padding: 30px;
                backdrop-filter: blur(10px);
                transition: var(--motion-transition-interactive);
            }
            
            .stat-card:hover {
                border-color: var(--marketing-product-accent);
                transform: translateY(-5px);
                box-shadow: 0 10px 40px color-mix(in srgb, var(--accent) 20%, transparent);
            }
            
            .stat-value {
                font-family: var(--font-sans); letter-spacing: var(--tracking-tight);
                font-size: 48px;
                font-weight: 700;
                color: var(--marketing-product-accent);
                margin: 0 0 8px 0;
            }
            
            .stat-label {
                font-family: var(--font-sans);
                font-size: 18px;
                color: var(--text-secondary);
                margin: 0;
            }
            
            .integrations {
                display: flex;
                flex-direction: column;
                gap: 20px;
            }
            
            .integrations-title {
                font-family: var(--font-sans);
                font-size: 20px;
                color: var(--text-secondary);
                text-align: center;
                margin: 0 0 20px 0;
            }
            
            .integrations-cloud {
                display: flex;
                flex-wrap: wrap;
                justify-content: center;
                gap: 12px 16px;
                max-width: 900px;
                margin: 0 auto;
                padding: 20px 0;
            }
            
            .integration-badge {
                padding: 12px 20px;
                background: var(--glass-bg-subtle);
                border: 1px solid var(--glass-border-strong);
                border-radius: 24px;
                font-size: 14px;
                color: var(--text-secondary);
                text-decoration: none;
                backdrop-filter: blur(10px);
                transition: var(--motion-transition-interactive);
                animation: float 4s ease-in-out infinite;
            }
            
            .integration-badge:nth-child(1) { animation-delay: 0s; transform: translateY(3px); }
            .integration-badge:nth-child(2) { animation-delay: 0.3s; transform: translateY(-5px); }
            .integration-badge:nth-child(3) { animation-delay: 0.6s; transform: translateY(2px); }
            .integration-badge:nth-child(4) { animation-delay: 0.9s; transform: translateY(-3px); }
            .integration-badge:nth-child(5) { animation-delay: 1.2s; transform: translateY(4px); }
            .integration-badge:nth-child(6) { animation-delay: 0.4s; transform: translateY(-2px); }
            .integration-badge:nth-child(7) { animation-delay: 0.7s; transform: translateY(5px); }
            .integration-badge:nth-child(8) { animation-delay: 1s; transform: translateY(-4px); }
            .integration-badge:nth-child(9) { animation-delay: 0.2s; transform: translateY(1px); }
            .integration-badge:nth-child(10) { animation-delay: 0.5s; transform: translateY(-6px); }
            .integration-badge:nth-child(11) { animation-delay: 0.8s; transform: translateY(3px); }
            .integration-badge:nth-child(12) { animation-delay: 1.1s; transform: translateY(-2px); }
            .integration-badge:nth-child(13) { animation-delay: 0.15s; transform: translateY(4px); }
            .integration-badge:nth-child(14) { animation-delay: 0.45s; transform: translateY(-5px); }
            .integration-badge:nth-child(15) { animation-delay: 0.75s; transform: translateY(2px); }
            .integration-badge:nth-child(16) { animation-delay: 0.25s; transform: translateY(-3px); }
            .integration-badge:nth-child(17) { animation-delay: 0.55s; transform: translateY(4px); }
            .integration-badge:nth-child(18) { animation-delay: 0.85s; transform: translateY(-2px); }
            
            .integration-badge:hover {
                border-color: var(--marketing-product-accent);
                transform: translateY(-8px) scale(1.05);
                animation-play-state: paused;
                box-shadow: 0 8px 24px color-mix(in srgb, var(--accent) 30%, transparent);
            }
            
            .integration-badge.product {
                text-decoration: none;
                cursor: pointer;
                border-color: var(--marketing-product-accent);
                background: color-mix(in srgb, var(--accent) 15%, transparent);
                font-weight: 500;
            }
            
            .integration-badge.product:hover {
                background: color-mix(in srgb, var(--accent) 30%, transparent);
            }
            
            .integration-badge.highlight {
                background: color-mix(in srgb, var(--accent) 8%, transparent);
                border-color: color-mix(in srgb, var(--accent) 40%, transparent);
            }
            
            @keyframes float {
                0%, 100% {
                    transform: translateY(0);
                }
                50% {
                    transform: translateY(-10px);
                }
            }
            
            @media (min-width: 768px) {
                :host {
                    padding: 100px 40px;
                }
                
                .about-title {
                    font-size: 48px;
                }
                
                .about-description {
                    font-size: 18px;
                }
                
                .stats-grid {
                    grid-template-columns: repeat(2, 1fr);
                    gap: 30px;
                }
                
                .stat-card {
                    padding: 40px;
                }
                
                .stat-value {
                    font-size: 56px;
                }
                
                .stat-label {
                    font-size: 20px;
                }
                
                .integrations-title {
                    font-size: 24px;
                }
                
                .integration-badge {
                    padding: 12px 20px;
                    font-size: 16px;
                }
            }
            
            @media (min-width: 1440px) {
                :host {
                    padding: 120px 80px;
                }
                
                .about-title {
                    font-size: 60px;
                }
                
                .about-description {
                    font-size: 20px;
                }
                
                .stats-grid {
                    grid-template-columns: repeat(4, 1fr);
                    gap: 40px;
                }
                
                .stat-value {
                    font-size: 64px;
                }
                
                .stat-label {
                    font-size: 22px;
                }
                
                .integrations-title {
                    font-size: 28px;
                }
                
                .integration-badge {
                    padding: 14px 24px;
                    font-size: 18px;
                }
            }
        `
    ];

    override connectedCallback(): void {
        super.connectedCallback();
    }

    override disconnectedCallback(): void {
        super.disconnectedCallback();
    }

    private readonly _marketingLocale = this.select((state) => state.i18n.locale);

    override render(): TemplateResult {
        const prefix = this._marketingLocale.value === 'en' ? '/en' : '';
        const t = (key: string) => (this.t(key) || key);
        return html`
            <div class="about-container">
                <div class="about-header">
                    <h2 class="about-title">
                        ${t('about.title')}
                    </h2>
                    <p class="about-description">
                        ${t('about.subtitle_landing')}
                    </p>
                </div>
                
                <div class="stats-grid">
                    <div class="stat-card">
                        <div class="stat-value">${t('about.metric_tools_value')}</div>
                        <p class="stat-label">${unsafeHTML(t('about.metric_tools_label'))}</p>
                    </div>
                    
                    <div class="stat-card">
                        <div class="stat-value">${t('about.metric_models_value')}</div>
                        <p class="stat-label">${unsafeHTML(t('about.metric_models_label'))}</p>
                    </div>
                    
                    <div class="stat-card">
                        <div class="stat-value">${t('about.metric_start_value')}</div>
                        <p class="stat-label">${unsafeHTML(t('about.metric_start_label'))}</p>
                    </div>
                    
                    <div class="stat-card">
                        <div class="stat-value">${t('about.metric_auto_value')}</div>
                        <p class="stat-label">${unsafeHTML(t('about.metric_auto_label'))}</p>
                    </div>
                </div>
                
                <div class="integrations">
                    <h3 class="integrations-title">${t('about.integrations_title')}</h3>
                    
                    <div class="integrations-cloud">
                        <a href=${prefix + '/products/agents'} class="integration-badge product">${t('about.integ_ai_studio')}</a>
                        <span class="integration-badge">${t('about.integ_telegram')}</span>
                        <span class="integration-badge highlight">${t('about.integ_speech')}</span>
                        <a href=${prefix + '/products/documents'} class="integration-badge product">${t('about.integ_kb')}</a>
                        <span class="integration-badge">${t('about.integ_whatsapp')}</span>
                        <span class="integration-badge">${t('about.integ_rest')}</span>
                        <span class="integration-badge highlight">${t('about.integ_pdf')}</span>
                        <a href=${prefix + '/products/networkle'} class="integration-badge product">${t('about.integ_networkle')}</a>
                        <a href=${prefix + '/products/documents'} class="integration-badge product">${t('about.integ_documents')}</a>
                        <a href=${prefix + '/products/sync'} class="integration-badge product">${t('about.integ_sync')}</a>
                        <a href=${prefix + '/products/sync'} class="integration-badge product">${t('about.integ_chat')}</a>
                        <a href=${prefix + '/products/sync'} class="integration-badge highlight">${t('about.integ_video')}</a>
                        <span class="integration-badge">${t('about.integ_email')}</span>
                        <span class="integration-badge highlight">${t('about.integ_graph')}</span>
                        <span class="integration-badge">${t('about.integ_amocrm')}</span>
                        <span class="integration-badge">${t('about.integ_webhooks')}</span>
                        <span class="integration-badge highlight">${t('about.integ_semantic')}</span>
                        <span class="integration-badge">${t('about.integ_python_sdk')}</span>
                        <span class="integration-badge highlight">${t('about.integ_models_500')}</span>
                    </div>
                </div>
            </div>
        `;
    }
}

customElements.define('landing-about', LandingAbout);
