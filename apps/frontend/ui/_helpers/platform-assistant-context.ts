import { ROUTER_WORKSPACE } from '../app/frontend-routes.js';

const FRONTEND_SCREEN_BY_ROUTE: Readonly<Record<string, string>> = Object.freeze({
    dashboard: 'dashboard',
    platform_services: 'services',
    team: 'team',
    'ai-router-providers': 'ai_router',
    ...Object.fromEntries(ROUTER_WORKSPACE.map(route => [route.key, 'ai_router'])),
    'api-keys': 'api_keys',
    'company-variables': 'company_variables',
    'company-voice-providers': 'company_voice_providers',
    'embed-configs': 'embed_configs',
    billing: 'billing',
    'scheduler-tasks': 'scheduler_tasks',
    settings: 'settings',
    'lead-requests': 'lead_requests',
    'platform-tracing': 'platform_tracing',
    'crawl-report': 'crawl_report',
    'platform-billing': 'platform_billing',
});

export function buildFrontendAssistantContext(routeKey: string) {
    if (typeof routeKey !== 'string' || routeKey.length === 0) {
        throw new Error('buildFrontendAssistantContext: routeKey required');
    }
    const screen = FRONTEND_SCREEN_BY_ROUTE[routeKey];
    if (typeof screen !== 'string') {
        throw new Error(`buildFrontendAssistantContext: unsupported console route ${routeKey}`);
    }
    return {
        service: 'frontend',
        route_key: routeKey,
        screen,
    };
}
