/**
 * OfficeApp — корневой компонент сервиса Документы (`/documents`).
 *
 * Полностью event-driven canon: все доменные сущности — в фабриках
 * `events/resources/*.resource.js`, регистрируются через `static factories`.
 * Маршрутизация — через core router.effect (`createRouterEffect`),
 * SPA сервится по `/documents`. i18n — единственный бандл `documents`
 * (см. `core/i18n/translations/{ru,en}/documents.json`).
 *
 * Маршруты:
 *   /documents                                   → documents_list
 *   /documents/edit/:fileId                      → document_editor
 *   /documents/embed/edit/:fileId                → document_editor_embed
 */

import { html } from 'lit';
import { platformFileCreateOp } from '@platform/lib/events/factories/platform-file-create.js';
import { PlatformApp } from '@platform/lib/base/PlatformApp.js';
import { createRouterEffect } from '@platform/lib/events/effects/router.effect.js';

import { integrationStatusOp } from '../events/resources/integration.resource.js';
import {
    namespacesResource,
    namespaceCreateForm,
    namespaceTemplatesOp,
} from '../events/resources/namespaces.resource.js';
import {
    catalogsResource,
    catalogCreateForm,
    catalogEditForm,
} from '../events/resources/catalogs.resource.js';
import {
    catalogMembersOp,
    catalogMemberAddOp,
    catalogMemberRemoveOp,
} from '../events/resources/catalog-members.resource.js';
import {
    catalogRagStatusOp,
    catalogRagEnableOp,
    catalogRagDisableOp,
    catalogRagRebuildOp,
    catalogRagSettingsOp,
} from '../events/resources/catalog-rag.resource.js';
import { catalogRagSearchOp } from '../events/resources/catalog-rag-search.resource.js';
import { companyMembersOp } from '../events/resources/company-members.resource.js';
import {
    documentsOp,
    documentCreateEmptyOp,
    documentUploadOp,
    documentRenameOp,
    documentRemoveOp,
    documentRenameForm,
    deletedDocumentsOp,
    documentRestoreOp,
    documentPermanentDeleteOp,
    documentMoveOp,
    documentShareCreateOp,
} from '../events/resources/documents.resource.js';
import {
    catalogAccessGetOp,
    catalogAccessPatchOp,
    catalogAccessRotateLinkOp,
    documentAccessGetOp,
    documentAccessPatchOp,
    documentAccessRotateLinkOp,
    publicResolveOp,
    publicOpenOp,
    publicCatalogItemsOp,
    publicCatalogBindingOpenOp,
} from '../events/resources/access.resource.js';
import { documentEditorConfigOp } from '../events/resources/editor.resource.js';
import { applyCompanyHostRedirectIfNeeded } from '@platform/lib/utils/company-host-guard.js';
import { COMPANIES_EVENTS } from '@platform/lib/events/reducers/companies.js';
import { buildOfficeAssistantContext } from '../_helpers/platform-assistant-context.js';
import { isPlainRecord } from '@platform/lib/events/payload.js';

import '../components/office-sidebar.js';
import '../components/sheets/office-workspace-picker-sheet.js';
import '@platform/lib/components/platform-onlyoffice-host.js';
import '../components/office-integration-banner.js';
import '../pages/documents-explorer-page.js';
import '../components/sheets/office-catalog-picker-sheet.js';
import '@platform/lib/components/platform-file-table.js';
import '@platform/lib/components/platform-file-row.js';
import '@platform/lib/components/platform-file-card.js';
import '../pages/document-editor-page.js';
import '../modals/namespace-create-modal.js';
import '../modals/catalog-create-modal.js';
import '../modals/catalog-edit-modal.js';
import '../modals/catalog-members-modal.js';
import '../modals/catalog-rag-modal.js';
import '../modals/document-rename-modal.js';
import '../modals/document-create-empty-modal.js';
import '../modals/document-upload-modal.js';
import '../modals/office-access-modal.js';
import '../pages/office-public-preview-page.js';
import type { PropertyValues } from 'lit';
import type { SelectController } from '@platform/lib/events/select-controller.js';
import type { EventEffect } from '@platform/lib/events/bus.js';
import type { RouterRoute } from '@platform/lib/events/reducers/router.js';

const OFFICE_ROUTES = [
    { key: 'documents_list',     path: '',                                           titleKey: 'routes.documents_list' },
    { key: 'documents_recent',   path: 'recent',           parent: 'documents_list', titleKey: 'routes.documents_recent' },
    { key: 'platform_services',  path: 'services',           parent: 'documents_list', titleKey: 'routes.platform_services' },
    { key: 'documents_public_preview', path: 'p/:token', titleKey: 'routes.documents_public_preview' },
    { key: 'document_editor',    path: 'edit/:fileId',    parent: 'documents_list', titleKey: 'routes.document_editor' },
    { key: 'document_editor_embed', path: 'embed/edit/:fileId', titleKey: 'routes.document_editor' },
];

/**
 * Нижняя навигация (mobile shell 2026): Documents, Recent, Profile.
 */
const OFFICE_BOTTOM_NAV_ITEMS = [
    { key: 'documents', routeKey: 'documents_list',     icon: 'doc-detail', labelKey: 'bottom_nav.documents' },
    { key: 'recent',    routeKey: 'documents_recent',   icon: 'clock',      labelKey: 'bottom_nav.recent' },
    { key: 'spaces', sheet: 'office.workspace_picker', icon: 'layers', labelKey: 'bottom_nav.spaces' },
    { key: 'profile',   sheet: 'platform.service_switcher', icon: 'user',   labelKey: 'bottom_nav.profile' },
];

const OFFICE_BOTTOM_NAV_HIDE_ON_ROUTES = ['document_editor', 'documents_public_preview'];

export class OfficeApp extends PlatformApp {
    static defaultI18nNamespace = 'documents';
    static bottomNavItems = OFFICE_BOTTOM_NAV_ITEMS;
    static bottomNavHideOnRoutes = OFFICE_BOTTOM_NAV_HIDE_ON_ROUTES;
    static platformAssistant = {
        branchId: 'documents',
        serviceId: 'office',
        showLauncher: true,
    };

    constructor() {
        super();
        this._companiesListSel = this.select((s) => s.companies.list);
        this._companiesLoadingSel = this.select((s) => s.companies.loading);
        this._assistantDocumentsSel = this.select((s) => s.officeDocuments);
    }

    private _companiesListSel: SelectController<unknown>;
    private _companiesLoadingSel: SelectController<unknown>;
    private _assistantDocumentsSel: SelectController<unknown>;

    static factories = [
        integrationStatusOp,
        namespacesResource,
        namespaceCreateForm,
        namespaceTemplatesOp,
        catalogsResource,
        catalogCreateForm,
        catalogEditForm,
        catalogMembersOp,
        catalogMemberAddOp,
        catalogMemberRemoveOp,
        catalogRagStatusOp,
        catalogRagEnableOp,
        catalogRagDisableOp,
        catalogRagRebuildOp,
        catalogRagSettingsOp,
        catalogRagSearchOp,
        companyMembersOp,
        documentsOp,
        documentCreateEmptyOp,
        platformFileCreateOp,
        documentUploadOp,
        documentRenameOp,
        documentRemoveOp,
        documentRenameForm,
        deletedDocumentsOp,
        documentRestoreOp,
        documentPermanentDeleteOp,
    documentMoveOp,
    documentShareCreateOp,
    documentEditorConfigOp,
    catalogAccessGetOp,
    catalogAccessPatchOp,
    catalogAccessRotateLinkOp,
    documentAccessGetOp,
    documentAccessPatchOp,
    documentAccessRotateLinkOp,
    publicResolveOp,
    publicOpenOp,
    publicCatalogItemsOp,
    publicCatalogBindingOpenOp,
];

    override getBaseUrl() { return '/documents'; }

    override getRoutes(): RouterRoute[] { return []; }

    override getServiceEffects(): EventEffect[] {
        return [
            createRouterEffect({ baseUrl: '/documents', routes: OFFICE_ROUTES }),
        ];
    }

    override updated(changed: PropertyValues<this>): void {
        super.updated(changed);
        const auth = this._authSelect.value;
        const companies = this._companiesListSel.value;
        if (companies !== undefined && companies !== null && !Array.isArray(companies)) {
            throw new Error('office: companies list must be an array');
        }
        applyCompanyHostRedirectIfNeeded(
            auth,
            (Array.isArray(companies) ? companies : []) as never[],
            Boolean(this._companiesLoadingSel.value),
            { loadCompanies: () => this.dispatch(COMPANIES_EVENTS.LOAD_REQUESTED, null) },
        );
    }

    override rendersUnauthenticated() {
        if (typeof window === 'undefined') {
            return false;
        }
        const path = window.location.pathname;
        return /^\/documents\/p\/[^/]+/.test(path);
    }

    override shouldRenderPlatformAssistant(routeKey: string | null) {
        return routeKey !== 'documents_public_preview' && routeKey !== 'document_editor_embed';
    }

    override shouldShowAssistantLauncher(routeKey: string | null) {
        return routeKey !== 'document_editor';
    }

    override async getPlatformAssistantContextVariables(routeKey: string, params: Record<string, string>): Promise<Record<string, unknown>> {
        const rawDocuments = this._assistantDocumentsSel.value;
        if (rawDocuments !== undefined && rawDocuments !== null && !isPlainRecord(rawDocuments)) {
            throw new Error('office: assistant documents state must be an object');
        }
        const documents = isPlainRecord(rawDocuments) ? rawDocuments : {};
        return buildOfficeAssistantContext(routeKey, params, documents);
    }

    override renderRoute(routeKey: string | null, params: Record<string, string>) {
        let content;
        switch (routeKey) {
            case 'platform_services':
                content = html`<platform-services-page></platform-services-page>`;
                break;
            case 'documents_list':
            case 'documents_recent':
                content = html`<office-documents-explorer-page
                    .initialExplorerView=${routeKey === 'documents_recent' ? 'recent' : 'catalog'}
                ></office-documents-explorer-page>`;
                break;
            case 'document_editor':
            case 'document_editor_embed':
                return this.renderIsland(html`
                    <office-document-editor-page
                        .fileId=${params.fileId}
                        ?embedded=${routeKey === 'document_editor_embed'}
                    ></office-document-editor-page>
                `, { padding: 'none', contentNoScroll: true });
            case 'documents_public_preview':
                return this.renderIsland(html`
                    <office-public-preview-page .token=${params.token}></office-public-preview-page>
                `, { padding: 'none', contentNoScroll: true });
            default:
                content = html`<office-documents-explorer-page></office-documents-explorer-page>`;
        }
        const explorer = routeKey !== 'platform_services';
        return this.renderIsland(content, {
            sidebar: html`<office-sidebar></office-sidebar>`,
            padding: explorer ? 'none' : 'md',
            contentNoScroll: explorer,
        });
    }
}

customElements.define('office-app', OfficeApp);
