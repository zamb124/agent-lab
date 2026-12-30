# Экранные компоненты и слои Linnex

[К аудиту](README.md) · [План дизайна](plan/platform-design.md) · Срез 26 декабря 2026 года на базе `2fa9af629`

Единица учёта — явная регистрация тега с окончанием `-page` или вызов `registerModalKind` / `registerBottomSheetKind` в TypeScript. Для двух режимов одного тега оставлены оба ключа. В колонке «Ключ» записано выражение из кода, включая ссылки на статические поля. Учтены вызовы в синтаксических деревьях `apps/*/ui/**/*.ts` и `core/frontend/static/lib/**/*.ts`. Ссылки ведут к месту регистрации на момент среза. Экран локальных моделей теперь входит в `frontend`.

Реестр нужен для выбора сценариев. Он не подтверждает открытие, права или интерактивность. Вне подсчёта остались динамические маршруты, содержимое Flow UI, окна оболочек, встроенные редакторы, неименованные popover и страницы с другим шаблоном имени. Для навигации также нужны [маршруты](../../../tests/ui/e2e/test_ui_audit_screenshots.py), [дополнительные страницы](../../../tests/ui/e2e/test_ui_page_gallery.py) и [диалоги](../../../tests/ui/e2e/test_ui_dialog_gallery.py).

| Владелец | Файлы TS | Страницы | Модалки | Нижние панели |
|---|---:|---:|---:|---:|
| [networkle](#networkle) | 118 | 17 | 11 | 1 |
| [flows](#flows) | 212 | 5 | 39 | 0 |
| [frontend](#frontend) | 153 | 45 | 17 | 1 |
| [geo](#geo) | 12 | 5 | 3 | 0 |
| [office](#office) | 38 | 3 | 9 | 2 |
| [rag](#rag) | 11 | 4 | 1 | 0 |
| [shop](#shop) | 20 | 6 | 4 | 0 |
| [stock](#stock) | 46 | 26 | 5 | 2 |
| [sync](#sync) | 54 | 4 | 8 | 0 |
| [wiki](#wiki) | 21 | 4 | 3 | 4 |
| [worktracker](#worktracker) | 35 | 6 | 3 | 1 |
| [core](#core) | 529 | 3 | 12 | 1 |
| **Всего** | 1249 | 128 | 115 | 12 |

## networkle

| Вид | Тег или константа | Ключ | Исходник |
|---|---|---|---|
| BottomSheet | `networkle-workspace-picker-sheet` | `NetworkleWorkspacePickerSheet.bottomSheetKind` | [networkle-workspace-picker-sheet.ts · 12](../../../apps/networkle/ui/components/sheets/networkle-workspace-picker-sheet.ts#L12) |
| Modal | `networkle-access-request-modal` | `NetworkleAccessRequestModal.modalKind` | [access-request-modal.ts · 392](../../../apps/networkle/ui/modals/access-request-modal.ts#L392) |
| Modal | `networkle-activity-task-create-modal` | `NetworkleActivityTaskCreateModal.modalKind` | [activity-task-create-modal.ts · 185](../../../apps/networkle/ui/modals/activity-task-create-modal.ts#L185) |
| Modal | `networkle-ai-analysis-modal` | `NetworkleAiAnalysisModal.modalKind` | [ai-analysis-modal.ts · 2886](../../../apps/networkle/ui/modals/ai-analysis-modal.ts#L2886) |
| Modal | `networkle-entity-delete-modal` | `NetworkleEntityDeleteModal.modalKind` | [entity-delete-modal.ts · 189](../../../apps/networkle/ui/modals/entity-delete-modal.ts#L189) |
| Modal | `networkle-entity-merge-modal` | `NetworkleEntityMergeModal.modalKind` | [entity-merge-modal.ts · 763](../../../apps/networkle/ui/modals/entity-merge-modal.ts#L763) |
| Modal | `networkle-entity-type-create-mode-modal` | `NetworkleEntityTypeCreateModeModal.modalKind` | [entity-type-create-mode-modal.ts · 129](../../../apps/networkle/ui/modals/entity-type-create-mode-modal.ts#L129) |
| Modal | `networkle-entity-type-preset-picker-modal` | `NetworkleEntityTypePresetPickerModal.modalKind` | [entity-type-preset-picker-modal.ts · 718](../../../apps/networkle/ui/modals/entity-type-preset-picker-modal.ts#L718) |
| Modal | `networkle-knowledge-import-modal` | `NetworkleKnowledgeImportModal.modalKind` | [knowledge-import-modal.ts · 876](../../../apps/networkle/ui/modals/knowledge-import-modal.ts#L876) |
| Modal | `networkle-namespace-modal` | `NetworkleNamespaceModal.modalKind` | [namespace-modal.ts · 1309](../../../apps/networkle/ui/modals/namespace-modal.ts#L1309) |
| Modal | `networkle-note-graph-modal` | `NetworkleNoteGraphModal.modalKind` | [note-graph-modal.ts · 153](../../../apps/networkle/ui/modals/note-graph-modal.ts#L153) |
| Modal | `networkle-share-modal` | `NetworkleShareModal.modalKind` | [share-modal.ts · 692](../../../apps/networkle/ui/modals/share-modal.ts#L692) |
| Page | `networkle-access-requests-page` | — | [access-requests-page.ts · 337](../../../apps/networkle/ui/pages/access-requests-page.ts#L337) |
| Page | `networkle-daily-notes-page` | — | [daily-notes-page.ts · 1667](../../../apps/networkle/ui/pages/daily-notes-page.ts#L1667) |
| Page | `networkle-entities-page` | — | [entities-page.ts · 1830](../../../apps/networkle/ui/pages/entities-page.ts#L1830) |
| Page | `networkle-entity-create-page` | — | [entity-create-page.ts · 156](../../../apps/networkle/ui/pages/entity-create-page.ts#L156) |
| Page | `networkle-entity-detail-page` | — | [entity-detail-page.ts · 1061](../../../apps/networkle/ui/pages/entity-detail-page.ts#L1061) |
| Page | `networkle-graph-page` | — | [graph-page.ts · 43](../../../apps/networkle/ui/pages/graph-page.ts#L43) |
| Page | `networkle-memory-page` | — | [memory-page.ts · 31](../../../apps/networkle/ui/pages/memory-page.ts#L31) |
| Page | `networkle-namespace-detail-page` | — | [namespace-detail-page.ts · 1418](../../../apps/networkle/ui/pages/namespace-detail-page.ts#L1418) |
| Page | `networkle-namespace-integrations-page` | — | [namespace-integrations-page.ts · 711](../../../apps/networkle/ui/pages/namespace-integrations-page.ts#L711) |
| Page | `networkle-namespace-tasks-page` | — | [namespace-tasks-page.ts · 557](../../../apps/networkle/ui/pages/namespace-tasks-page.ts#L557) |
| Page | `networkle-namespaces-page` | — | [namespaces-page.ts · 220](../../../apps/networkle/ui/pages/namespaces-page.ts#L220) |
| Page | `networkle-note-page` | — | [note-page.ts · 736](../../../apps/networkle/ui/pages/note-page.ts#L736) |
| Page | `networkle-relationship-types-page` | — | [relationship-types-page.ts · 420](../../../apps/networkle/ui/pages/relationship-types-page.ts#L420) |
| Page | `networkle-settings-hub-page` | — | [settings-hub-page.ts · 183](../../../apps/networkle/ui/pages/settings-hub-page.ts#L183) |
| Page | `networkle-suggests-page` | — | [suggests-page.ts · 895](../../../apps/networkle/ui/pages/suggests-page.ts#L895) |
| Page | `networkle-tasks-page` | — | [tasks-page.ts · 272](../../../apps/networkle/ui/pages/tasks-page.ts#L272) |
| Page | `networkle-templates-page` | — | [templates-page.ts · 1446](../../../apps/networkle/ui/pages/templates-page.ts#L1446) |

## flows

| Вид | Тег или константа | Ключ | Исходник |
|---|---|---|---|
| Modal | `LIB_TAG` | `flows.code_node_templates` | [flows-library-picker-modal.ts · 2271](../../../apps/flows/ui/modals/flows-library-picker-modal.ts#L2271) |
| Modal | `LIB_TAG` | `flows.tool_picker` | [flows-library-picker-modal.ts · 2270](../../../apps/flows/ui/modals/flows-library-picker-modal.ts#L2270) |
| Modal | `flows-agent-skill-create-modal` | `FlowsAgentSkillCreateModal.modalKind` | [flows-agent-skill-create-modal.ts · 228](../../../apps/flows/ui/modals/flows-agent-skill-create-modal.ts#L228) |
| Modal | `flows-agent-skill-edit-modal` | `FlowsAgentSkillEditModal.modalKind` | [flows-agent-skill-edit-modal.ts · 221](../../../apps/flows/ui/modals/flows-agent-skill-edit-modal.ts#L221) |
| Modal | `flows-agent-skill-import-modal` | `FlowsAgentSkillImportModal.modalKind` | [flows-agent-skill-import-modal.ts · 325](../../../apps/flows/ui/modals/flows-agent-skill-import-modal.ts#L325) |
| Modal | `flows-agent-skill-picker-modal` | `FlowsAgentSkillPickerModal.modalKind` | [flows-agent-skill-picker-modal.ts · 271](../../../apps/flows/ui/modals/flows-agent-skill-picker-modal.ts#L271) |
| Modal | `flows-api-console-modal` | `FlowsApiConsoleModal.modalKind` | [flows-api-console-modal.ts · 1952](../../../apps/flows/ui/modals/flows-api-console-modal.ts#L1952) |
| Modal | `flows-branch-create-modal` | `FlowsBranchCreateModal.modalKind` | [flows-branch-create-modal.ts · 97](../../../apps/flows/ui/modals/flows-branch-create-modal.ts#L97) |
| Modal | `flows-browser-preview-modal` | `FlowsBrowserPreviewModal.modalKind` | [flows-browser-preview-modal.ts · 160](../../../apps/flows/ui/modals/flows-browser-preview-modal.ts#L160) |
| Modal | `flows-canvas-help-modal` | `FlowsCanvasHelpModal.modalKind` | [flows-canvas-help-modal.ts · 121](../../../apps/flows/ui/modals/flows-canvas-help-modal.ts#L121) |
| Modal | `flows-code-docs-modal` | `FlowsCodeDocsModal.modalKind` | [flows-code-docs-modal.ts · 362](../../../apps/flows/ui/modals/flows-code-docs-modal.ts#L362) |
| Modal | `flows-code-examples-modal` | `FlowsCodeExamplesModal.modalKind` | [flows-code-examples-modal.ts · 812](../../../apps/flows/ui/modals/flows-code-examples-modal.ts#L812) |
| Modal | `flows-code-modal` | `FlowsCodeModal.modalKind` | [flows-code-modal.ts · 62](../../../apps/flows/ui/modals/flows-code-modal.ts#L62) |
| Modal | `flows-code-node-drop-modal` | `FlowsCodeNodeDropModal.modalKind` | [flows-code-node-drop-modal.ts · 93](../../../apps/flows/ui/modals/flows-code-node-drop-modal.ts#L93) |
| Modal | `flows-durable-history-modal` | `FlowsDurableHistoryModal.modalKind` | [flows-durable-history-modal.ts · 1525](../../../apps/flows/ui/modals/flows-durable-history-modal.ts#L1525) |
| Modal | `flows-edge-condition-modal` | `FlowsEdgeConditionModal.modalKind` | [flows-edge-condition-modal.ts · 555](../../../apps/flows/ui/modals/flows-edge-condition-modal.ts#L555) |
| Modal | `flows-embedded-tool-config-modal` | `FlowsEmbeddedToolConfigModal.modalKind` | [flows-embedded-tool-config-modal.ts · 526](../../../apps/flows/ui/modals/flows-embedded-tool-config-modal.ts#L526) |
| Modal | `flows-employee-settings-modal` | `FlowsEmployeeSettingsModal.modalKind` | [flows-employee-settings-modal.ts · 560](../../../apps/flows/ui/modals/flows-employee-settings-modal.ts#L560) |
| Modal | `flows-flow-create-modal` | `FlowsFlowCreateModal.modalKind` | [flows-flow-create-modal.ts · 563](../../../apps/flows/ui/modals/flows-flow-create-modal.ts#L563) |
| Modal | `flows-flow-edit-modal` | `FlowsFlowEditModal.modalKind` | [flows-flow-edit-modal.ts · 241](../../../apps/flows/ui/modals/flows-flow-edit-modal.ts#L241) |
| Modal | `flows-incoming-policy-modal` | `FlowsIncomingPolicyModal.modalKind` | [flows-incoming-policy-modal.ts · 154](../../../apps/flows/ui/modals/flows-incoming-policy-modal.ts#L154) |
| Modal | `flows-integrations-modal` | `FlowsIntegrationsModal.modalKind` | [flows-integrations-modal.ts · 465](../../../apps/flows/ui/modals/flows-integrations-modal.ts#L465) |
| Modal | `flows-interface-html-editor-modal` | `FlowsInterfaceHtmlEditorModal.modalKind` | [flows-interface-html-editor-modal.ts · 601](../../../apps/flows/ui/modals/flows-interface-html-editor-modal.ts#L601) |
| Modal | `flows-interface-template-modal` | `FlowsInterfaceTemplateModal.modalKind` | [flows-interface-template-modal.ts · 154](../../../apps/flows/ui/modals/flows-interface-template-modal.ts#L154) |
| Modal | `flows-logs-modal` | `FlowsLogsModal.modalKind` | [flows-logs-modal.ts · 904](../../../apps/flows/ui/modals/flows-logs-modal.ts#L904) |
| Modal | `flows-mcp-servers-modal` | `FlowsMcpServersModal.modalKind` | [flows-mcp-servers-modal.ts · 2023](../../../apps/flows/ui/modals/flows-mcp-servers-modal.ts#L2023) |
| Modal | `flows-node-run-result-modal` | `FlowsNodeRunResultModal.modalKind` | [flows-node-run-result-modal.ts · 724](../../../apps/flows/ui/modals/flows-node-run-result-modal.ts#L724) |
| Modal | `flows-preview-share-modal` | `FlowsPreviewShareModal.modalKind` | [flows-preview-share-modal.ts · 201](../../../apps/flows/ui/modals/flows-preview-share-modal.ts#L201) |
| Modal | `flows-raw-json-modal` | `FlowsRawJsonModal.modalKind` | [flows-raw-json-modal.ts · 105](../../../apps/flows/ui/modals/flows-raw-json-modal.ts#L105) |
| Modal | `flows-sessions-modal` | `FlowsSessionsModal.modalKind` | [flows-sessions-modal.ts · 461](../../../apps/flows/ui/modals/flows-sessions-modal.ts#L461) |
| Modal | `flows-span-details-modal` | `FlowsSpanDetailsModal.modalKind` | [flows-span-details-modal.ts · 144](../../../apps/flows/ui/modals/flows-span-details-modal.ts#L144) |
| Modal | `flows-state-modal` | `FlowsStateModal.modalKind` | [flows-state-modal.ts · 91](../../../apps/flows/ui/modals/flows-state-modal.ts#L91) |
| Modal | `flows-tool-create-modal` | `FlowsToolCreateModal.modalKind` | [flows-tool-create-modal.ts · 222](../../../apps/flows/ui/modals/flows-tool-create-modal.ts#L222) |
| Modal | `flows-tracing-modal` | `FlowsTracingModal.modalKind` | [flows-tracing-modal.ts · 279](../../../apps/flows/ui/modals/flows-tracing-modal.ts#L279) |
| Modal | `flows-trigger-editor-modal` | `FlowsTriggerEditorModal.modalKind` | [flows-trigger-editor-modal.ts · 2682](../../../apps/flows/ui/modals/flows-trigger-editor-modal.ts#L2682) |
| Modal | `flows-triggers-modal` | `FlowsTriggersModal.modalKind` | [flows-triggers-modal.ts · 340](../../../apps/flows/ui/modals/flows-triggers-modal.ts#L340) |
| Modal | `flows-variable-editor-modal` | `FlowsVariableEditorModal.modalKind` | [flows-variable-editor-modal.ts · 253](../../../apps/flows/ui/modals/flows-variable-editor-modal.ts#L253) |
| Modal | `flows-variable-mapping-modal` | `FlowsVariableMappingModal.modalKind` | [flows-variable-mapping-modal.ts · 292](../../../apps/flows/ui/modals/flows-variable-mapping-modal.ts#L292) |
| Modal | `flows-variables-modal` | `FlowsVariablesModal.modalKind` | [flows-variables-modal.ts · 292](../../../apps/flows/ui/modals/flows-variables-modal.ts#L292) |
| Page | `flow-editor-page` | — | [flow-editor-page.ts · 1049](../../../apps/flows/ui/pages/flow-editor-page.ts#L1049) |
| Page | `flows-agent-skills-page` | — | [flows-agent-skills-page.ts · 260](../../../apps/flows/ui/pages/flows-agent-skills-page.ts#L260) |
| Page | `flows-chat-page` | — | [chat-page.ts · 382](../../../apps/flows/ui/pages/chat-page.ts#L382) |
| Page | `flows-evaluation-page` | — | [flows-evaluation-page.ts · 1351](../../../apps/flows/ui/pages/flows-evaluation-page.ts#L1351) |
| Page | `flows-home-page` | — | [flows-home-page.ts · 807](../../../apps/flows/ui/pages/flows-home-page.ts#L807) |

## frontend

| Вид | Тег или константа | Ключ | Исходник |
|---|---|---|---|
| BottomSheet | `frontend-access-why-sheet` | `FrontendAccessWhySheet.bottomSheetKind` | [access-why-sheet.ts · 142](../../../apps/frontend/ui/components/sheets/access-why-sheet.ts#L142) |
| Modal | `frontend-ai-custom-provider-modal` | `FrontendAiCustomProviderModal.modalKind` | [ai-custom-provider-modal.ts · 377](../../../apps/frontend/ui/modals/ai-custom-provider-modal.ts#L377) |
| Modal | `frontend-balance-grant-modal` | `FrontendBalanceGrantModal.modalKind` | [balance-grant-modal.ts · 102](../../../apps/frontend/ui/modals/balance-grant-modal.ts#L102) |
| Modal | `frontend-crawl-domain-add-modal` | `FrontendCrawlDomainAddModal.modalKind` | [crawl-domain-add-modal.ts · 168](../../../apps/frontend/ui/modals/crawl-domain-add-modal.ts#L168) |
| Modal | `frontend-crawl-domain-edit-modal` | `FrontendCrawlDomainEditModal.modalKind` | [crawl-domain-edit-modal.ts · 218](../../../apps/frontend/ui/modals/crawl-domain-edit-modal.ts#L218) |
| Modal | `frontend-crawl-profile-settings-modal` | `FrontendCrawlProfileSettingsModal.modalKind` | [crawl-profile-settings-modal.ts · 281](../../../apps/frontend/ui/modals/crawl-profile-settings-modal.ts#L281) |
| Modal | `frontend-crawl-url-add-modal` | `FrontendCrawlUrlAddModal.modalKind` | [crawl-url-add-modal.ts · 121](../../../apps/frontend/ui/modals/crawl-url-add-modal.ts#L121) |
| Modal | `frontend-crawl-url-detail-modal` | `FrontendCrawlUrlDetailModal.modalKind` | [crawl-url-detail-modal.ts · 308](../../../apps/frontend/ui/modals/crawl-url-detail-modal.ts#L308) |
| Modal | `frontend-create-api-key-modal` | `FrontendCreateApiKeyModal.modalKind` | [create-api-key-modal.ts · 526](../../../apps/frontend/ui/modals/create-api-key-modal.ts#L526) |
| Modal | `frontend-create-embed-modal` | `FrontendCreateEmbedModal.modalKind` | [create-embed-modal.ts · 779](../../../apps/frontend/ui/modals/create-embed-modal.ts#L779) |
| Modal | `frontend-create-scheduler-task-modal` | `FrontendCreateSchedulerTaskModal.modalKind` | [create-scheduler-task-modal.ts · 323](../../../apps/frontend/ui/modals/create-scheduler-task-modal.ts#L323) |
| Modal | `frontend-edit-api-key-modal` | `FrontendEditApiKeyModal.modalKind` | [edit-api-key-modal.ts · 125](../../../apps/frontend/ui/modals/edit-api-key-modal.ts#L125) |
| Modal | `frontend-embed-code-modal` | `FrontendEmbedCodeModal.modalKind` | [embed-code-modal.ts · 219](../../../apps/frontend/ui/modals/embed-code-modal.ts#L219) |
| Modal | `frontend-lead-form-modal` | `FrontendLeadFormModal.modalKind` | [lead-form-modal.ts · 312](../../../apps/frontend/ui/modals/lead-form-modal.ts#L312) |
| Modal | `frontend-namespace-create-modal` | `FrontendNamespaceCreateModal.modalKind` | [namespace-create-modal.ts · 29](../../../apps/frontend/ui/modals/namespace-create-modal.ts#L29) |
| Modal | `frontend-router-project-limits-modal` | `RouterProjectLimitsModal.modalKind` | [router-project-limits-modal.ts · 129](../../../apps/frontend/ui/modals/router-project-limits-modal.ts#L129) |
| Modal | `frontend-system-access-modal` | `FrontendSystemAccessModal.modalKind` | [system-access-modal.ts · 87](../../../apps/frontend/ui/modals/system-access-modal.ts#L87) |
| Modal | `frontend-topup-modal` | `FrontendTopupModal.modalKind` | [topup-modal.ts · 168](../../../apps/frontend/ui/modals/topup-modal.ts#L168) |
| Page | `about-page` | — | [about-page.ts · 66](../../../apps/frontend/ui/pages/about-page.ts#L66) |
| Page | `blog-list-page` | — | [blog-list-page.ts · 112](../../../apps/frontend/ui/pages/blog-list-page.ts#L112) |
| Page | `blog-post-page` | — | [blog-post-page.ts · 168](../../../apps/frontend/ui/pages/blog-post-page.ts#L168) |
| Page | `dashboard-page` | — | [dashboard-page.ts · 61](../../../apps/frontend/ui/pages/dashboard-page.ts#L61) |
| Page | `desktop-auth-page` | — | [desktop-auth-page.ts · 176](../../../apps/frontend/ui/pages/desktop-auth-page.ts#L176) |
| Page | `frontend-access-page` | — | [access-page.ts · 1156](../../../apps/frontend/ui/pages/access/access-page.ts#L1156) |
| Page | `frontend-api-keys-page` | — | [api-keys-page.ts · 1315](../../../apps/frontend/ui/pages/api-keys/api-keys-page.ts#L1315) |
| Page | `frontend-billing-admin-page` | — | [billing-admin-page.ts · 2408](../../../apps/frontend/ui/pages/admin/billing-admin-page.ts#L2408) |
| Page | `frontend-billing-page` | — | [billing-page.ts · 471](../../../apps/frontend/ui/pages/billing/billing-page.ts#L471) |
| Page | `frontend-company-variables-page` | — | [company-variables-page.ts · 42](../../../apps/frontend/ui/pages/company-variables/company-variables-page.ts#L42) |
| Page | `frontend-company-voice-providers-page` | — | [company-voice-providers-page.ts · 1146](../../../apps/frontend/ui/pages/company-voice-providers/company-voice-providers-page.ts#L1146) |
| Page | `frontend-crawl-report-page` | — | [crawl-report-page.ts · 1243](../../../apps/frontend/ui/pages/admin/crawl-report-page.ts#L1243) |
| Page | `frontend-embed-configs-page` | — | [embed-configs-page.ts · 155](../../../apps/frontend/ui/pages/embed-configs-page.ts#L155) |
| Page | `frontend-leads-requests-page` | — | [leads-requests-page.ts · 220](../../../apps/frontend/ui/pages/leads-requests-page.ts#L220) |
| Page | `frontend-namespaces-page` | — | [namespaces-page.ts · 176](../../../apps/frontend/ui/pages/namespaces/namespaces-page.ts#L176) |
| Page | `frontend-scheduler-tasks-page` | — | [scheduler-tasks-page.ts · 415](../../../apps/frontend/ui/pages/scheduler-tasks-page.ts#L415) |
| Page | `frontend-settings-page` | — | [settings-page.ts · 1438](../../../apps/frontend/ui/pages/settings/settings-page.ts#L1438) |
| Page | `frontend-team-page` | — | [team-page.ts · 446](../../../apps/frontend/ui/pages/team/team-page.ts#L446) |
| Page | `frontend-tracing-page` | — | [tracing-page.ts · 543](../../../apps/frontend/ui/pages/admin/tracing-page.ts#L543) |
| Page | `join-page` | — | [join-page.ts · 287](../../../apps/frontend/ui/pages/join-page.ts#L287) |
| Page | `landing-digital-workers-page` | — | [landing-digital-workers-page.ts · 196](../../../apps/frontend/ui/pages/landing-digital-workers-page.ts#L196) |
| Page | `landing-page` | — | [landing-page.ts · 92](../../../apps/frontend/ui/pages/landing-page.ts#L92) |
| Page | `legal-page` | — | [legal-page.ts · 196](../../../apps/frontend/ui/pages/legal-page.ts#L196) |
| Page | `linnex-local-models-page` | — | [inference-models-page.ts · 492](../../../apps/frontend/ui/pages/api-keys/inference-models-page.ts#L492) |
| Page | `login-page` | — | [login-page.ts · 67](../../../apps/frontend/ui/pages/login-page.ts#L67) |
| Page | `product-agents-page` | — | [product-agents-page.ts · 813](../../../apps/frontend/ui/pages/products/product-agents-page.ts#L813) |
| Page | `product-ai-router-page` | — | [product-ai-router-page.ts · 159](../../../apps/frontend/ui/pages/products/product-ai-router-page.ts#L159) |
| Page | `product-documents-page` | — | [product-documents-page.ts · 22](../../../apps/frontend/ui/pages/products/product-documents-page.ts#L22) |
| Page | `product-geo-page` | — | [product-geo-page.ts · 24](../../../apps/frontend/ui/pages/products/product-geo-page.ts#L24) |
| Page | `product-linnex-agent-page` | — | [product-linnex-agent-page.ts · 39](../../../apps/frontend/ui/pages/products/product-linnex-agent-page.ts#L39) |
| Page | `product-memory-page` | — | [product-memory-page.ts · 334](../../../apps/frontend/ui/pages/products/product-memory-page.ts#L334) |
| Page | `product-networkle-page` | — | [product-networkle-page.ts · 33](../../../apps/frontend/ui/pages/products/product-networkle-page.ts#L33) |
| Page | `product-shop-page` | — | [product-shop-page.ts · 65](../../../apps/frontend/ui/pages/products/product-shop-page.ts#L65) |
| Page | `product-stock-page` | — | [product-stock-page.ts · 24](../../../apps/frontend/ui/pages/products/product-stock-page.ts#L24) |
| Page | `product-sync-page` | — | [product-sync-page.ts · 16](../../../apps/frontend/ui/pages/products/product-sync-page.ts#L16) |
| Page | `product-wiki-page` | — | [product-wiki-page.ts · 22](../../../apps/frontend/ui/pages/products/product-wiki-page.ts#L22) |
| Page | `product-worktracker-page` | — | [product-worktracker-page.ts · 22](../../../apps/frontend/ui/pages/products/product-worktracker-page.ts#L22) |
| Page | `public-search-page` | — | [search-page.ts · 1179](../../../apps/frontend/ui/pages/search-page.ts#L1179) |
| Page | `roadmap-page` | — | [roadmap-page.ts · 71](../../../apps/frontend/ui/pages/roadmap-page.ts#L71) |
| Page | `select-company-page` | — | [select-company-page.ts · 281](../../../apps/frontend/ui/pages/select-company-page.ts#L281) |
| Page | `solution-coffee-shop-page` | — | [shop-solutions.ts · 298](../../../apps/frontend/ui/pages/solutions/shop-solutions.ts#L298) |
| Page | `solution-flowers-page` | — | [shop-solutions.ts · 299](../../../apps/frontend/ui/pages/solutions/shop-solutions.ts#L299) |
| Page | `solution-lawyer-page` | — | [lawyer-solution.ts · 160](../../../apps/frontend/ui/pages/solutions/lawyer-solution.ts#L160) |
| Page | `solution-restaurant-page` | — | [shop-solutions.ts · 297](../../../apps/frontend/ui/pages/solutions/shop-solutions.ts#L297) |
| Page | `support-page` | — | [support-page.ts · 212](../../../apps/frontend/ui/pages/support-page.ts#L212) |

## geo

| Вид | Тег или константа | Ключ | Исходник |
|---|---|---|---|
| Modal | `geo-address-editor-modal` | `GeoAddressEditorModal.modalKind` | [geo-address-editor-modal.ts · 316](../../../apps/geo/ui/modals/geo-address-editor-modal.ts#L316) |
| Modal | `geo-feature-admin-modal` | `GeoFeatureAdminModal.modalKind` | [geo-feature-admin-modal.ts · 221](../../../apps/geo/ui/modals/geo-feature-admin-modal.ts#L221) |
| Modal | `geo-region-editor-modal` | `GeoRegionEditorModal.modalKind` | [geo-region-editor-modal.ts · 290](../../../apps/geo/ui/modals/geo-region-editor-modal.ts#L290) |
| Page | `geo-addresses-page` | — | [geo-addresses-page.ts · 326](../../../apps/geo/ui/pages/geo-addresses-page.ts#L326) |
| Page | `geo-map-lab-page` | — | [geo-map-lab-page.ts · 195](../../../apps/geo/ui/pages/geo-map-lab-page.ts#L195) |
| Page | `geo-overview-page` | — | [geo-overview-page.ts · 127](../../../apps/geo/ui/pages/geo-overview-page.ts#L127) |
| Page | `geo-route-lab-page` | — | [geo-route-lab-page.ts · 481](../../../apps/geo/ui/pages/geo-route-lab-page.ts#L481) |
| Page | `geo-sources-page` | — | [geo-sources-page.ts · 443](../../../apps/geo/ui/pages/geo-sources-page.ts#L443) |

## office

| Вид | Тег или константа | Ключ | Исходник |
|---|---|---|---|
| BottomSheet | `office-catalog-picker-sheet` | `OfficeCatalogPickerSheet.bottomSheetKind` | [office-catalog-picker-sheet.ts · 129](../../../apps/office/ui/components/sheets/office-catalog-picker-sheet.ts#L129) |
| BottomSheet | `office-workspace-picker-sheet` | `OfficeWorkspacePickerSheet.bottomSheetKind` | [office-workspace-picker-sheet.ts · 11](../../../apps/office/ui/components/sheets/office-workspace-picker-sheet.ts#L11) |
| Modal | `office-access-modal` | `OfficeAccessModal.modalKind` | [office-access-modal.ts · 540](../../../apps/office/ui/modals/office-access-modal.ts#L540) |
| Modal | `office-catalog-create-modal` | `OfficeCatalogCreateModal.modalKind` | [catalog-create-modal.ts · 127](../../../apps/office/ui/modals/catalog-create-modal.ts#L127) |
| Modal | `office-catalog-edit-modal` | `OfficeCatalogEditModal.modalKind` | [catalog-edit-modal.ts · 143](../../../apps/office/ui/modals/catalog-edit-modal.ts#L143) |
| Modal | `office-catalog-members-modal` | `OfficeCatalogMembersModal.modalKind` | [catalog-members-modal.ts · 288](../../../apps/office/ui/modals/catalog-members-modal.ts#L288) |
| Modal | `office-catalog-rag-modal` | `OfficeCatalogRagModal.modalKind` | [catalog-rag-modal.ts · 364](../../../apps/office/ui/modals/catalog-rag-modal.ts#L364) |
| Modal | `office-document-create-empty-modal` | `OfficeDocumentCreateEmptyModal.modalKind` | [document-create-empty-modal.ts · 167](../../../apps/office/ui/modals/document-create-empty-modal.ts#L167) |
| Modal | `office-document-rename-modal` | `OfficeDocumentRenameModal.modalKind` | [document-rename-modal.ts · 109](../../../apps/office/ui/modals/document-rename-modal.ts#L109) |
| Modal | `office-document-upload-modal` | `OfficeDocumentUploadModal.modalKind` | [document-upload-modal.ts · 308](../../../apps/office/ui/modals/document-upload-modal.ts#L308) |
| Modal | `office-namespace-create-modal` | `OfficeNamespaceCreateModal.modalKind` | [namespace-create-modal.ts · 31](../../../apps/office/ui/modals/namespace-create-modal.ts#L31) |
| Page | `office-document-editor-page` | — | [document-editor-page.ts · 304](../../../apps/office/ui/pages/document-editor-page.ts#L304) |
| Page | `office-documents-explorer-page` | — | [documents-explorer-page.ts · 1448](../../../apps/office/ui/pages/documents-explorer-page.ts#L1448) |
| Page | `office-public-preview-page` | — | [office-public-preview-page.ts · 264](../../../apps/office/ui/pages/office-public-preview-page.ts#L264) |

## rag

| Вид | Тег или константа | Ключ | Исходник |
|---|---|---|---|
| Modal | `rag-namespace-create-modal` | `RagNamespaceCreateModal.modalKind` | [namespace-create-modal.ts · 27](../../../apps/rag/ui/modals/namespace-create-modal.ts#L27) |
| Page | `rag-namespace-page` | — | [namespace-page.ts · 60](../../../apps/rag/ui/pages/namespace-page.ts#L60) |
| Page | `rag-namespaces-page` | — | [namespaces-page.ts · 82](../../../apps/rag/ui/pages/namespaces-page.ts#L82) |
| Page | `rag-search-page` | — | [search-page.ts · 261](../../../apps/rag/ui/pages/search-page.ts#L261) |
| Page | `rag-settings-page` | — | [settings-page.ts · 68](../../../apps/rag/ui/pages/settings-page.ts#L68) |

## shop

| Вид | Тег или константа | Ключ | Исходник |
|---|---|---|---|
| Modal | `shop-banner-modal` | `ShopBannerModal.modalKind` | [shop-banner-modal.ts · 394](../../../apps/shop/ui/modals/shop-banner-modal.ts#L394) |
| Modal | `shop-modifiers-modal` | `ShopModifiersModal.modalKind` | [shop-modifiers-modal.ts · 585](../../../apps/shop/ui/modals/shop-modifiers-modal.ts#L585) |
| Modal | `shop-product-modal` | `ShopProductModal.modalKind` | [shop-product-modal.ts · 543](../../../apps/shop/ui/modals/shop-product-modal.ts#L543) |
| Modal | `shop-shelf-modal` | `ShopShelfModal.modalKind` | [shop-shelf-modal.ts · 266](../../../apps/shop/ui/modals/shop-shelf-modal.ts#L266) |
| Page | `shop-builder-page` | — | [shop-builder-page.ts · 910](../../../apps/shop/ui/pages/shop-builder-page.ts#L910) |
| Page | `shop-home-page` | — | [shop-home-page.ts · 305](../../../apps/shop/ui/pages/shop-home-page.ts#L305) |
| Page | `shop-menu-page` | — | [shop-menu-page.ts · 1376](../../../apps/shop/ui/pages/shop-menu-page.ts#L1376) |
| Page | `shop-orders-page` | — | [shop-orders-page.ts · 387](../../../apps/shop/ui/pages/shop-orders-page.ts#L387) |
| Page | `shop-promos-page` | — | [shop-promos-page.ts · 557](../../../apps/shop/ui/pages/shop-promos-page.ts#L557) |
| Page | `shop-settings-page` | — | [shop-settings-page.ts · 1227](../../../apps/shop/ui/pages/shop-settings-page.ts#L1227) |

## stock

| Вид | Тег или константа | Ключ | Исходник |
|---|---|---|---|
| BottomSheet | `stock-tsd-entity-sheet` | `StockTsdEntitySheet.bottomSheetKind` | [tsd-entity-sheet.ts · 699](../../../apps/stock/ui/pages/tsd/tsd-entity-sheet.ts#L699) |
| BottomSheet | `stock-tsd-exception-sheet` | `StockTsdExceptionSheet.bottomSheetKind` | [tsd-exception-sheet.ts · 381](../../../apps/stock/ui/pages/tsd/tsd-exception-sheet.ts#L381) |
| Modal | `stock-entity-form-modal` | `StockEntityFormModal.modalKind` | [stock-entity-form-modal.ts · 173](../../../apps/stock/ui/modals/stock-entity-form-modal.ts#L173) |
| Modal | `stock-location-modal` | `StockLocationModal.modalKind` | [stock-location-modal.ts · 274](../../../apps/stock/ui/modals/stock-location-modal.ts#L274) |
| Modal | `stock-product-modal` | `StockProductModal.modalKind` | [stock-product-modal.ts · 277](../../../apps/stock/ui/modals/stock-product-modal.ts#L277) |
| Modal | `stock-valuation-correction-modal` | `StockValuationCorrectionModal.modalKind` | [stock-valuation-correction-modal.ts · 162](../../../apps/stock/ui/modals/stock-valuation-correction-modal.ts#L162) |
| Modal | `stock-valuation-revalue-modal` | `StockValuationRevalueModal.modalKind` | [stock-valuation-revalue-modal.ts · 171](../../../apps/stock/ui/modals/stock-valuation-revalue-modal.ts#L171) |
| Page | `stock-container-types-page` | — | [stock-settings-pages.ts · 400](../../../apps/stock/ui/pages/stock-settings-pages.ts#L400) |
| Page | `stock-decisions-page` | — | [stock-settings-pages.ts · 1182](../../../apps/stock/ui/pages/stock-settings-pages.ts#L1182) |
| Page | `stock-home-page` | — | [stock-home-page.ts · 160](../../../apps/stock/ui/pages/stock-home-page.ts#L160) |
| Page | `stock-inventory-page` | — | [stock-inventory-page.ts · 237](../../../apps/stock/ui/pages/stock-inventory-page.ts#L237) |
| Page | `stock-locations-page` | — | [stock-locations-page.ts · 313](../../../apps/stock/ui/pages/stock-locations-page.ts#L313) |
| Page | `stock-lots-page` | — | [stock-settings-pages.ts · 914](../../../apps/stock/ui/pages/stock-settings-pages.ts#L914) |
| Page | `stock-moves-page` | — | [stock-moves-page.ts · 164](../../../apps/stock/ui/pages/stock-moves-page.ts#L164) |
| Page | `stock-op-types-page` | — | [stock-settings-pages.ts · 803](../../../apps/stock/ui/pages/stock-settings-pages.ts#L803) |
| Page | `stock-packages-page` | — | [stock-packages-page.ts · 206](../../../apps/stock/ui/pages/stock-packages-page.ts#L206) |
| Page | `stock-products-page` | — | [stock-products-page.ts · 147](../../../apps/stock/ui/pages/stock-products-page.ts#L147) |
| Page | `stock-putaway-rules-page` | — | [stock-settings-pages.ts · 581](../../../apps/stock/ui/pages/stock-settings-pages.ts#L581) |
| Page | `stock-reorder-rules-page` | — | [stock-settings-pages.ts · 652](../../../apps/stock/ui/pages/stock-settings-pages.ts#L652) |
| Page | `stock-resources-page` | — | [stock-settings-pages.ts · 496](../../../apps/stock/ui/pages/stock-settings-pages.ts#L496) |
| Page | `stock-routes-page` | — | [stock-settings-pages.ts · 684](../../../apps/stock/ui/pages/stock-settings-pages.ts#L684) |
| Page | `stock-stock-report-page` | — | [stock-stock-report-page.ts · 257](../../../apps/stock/ui/pages/stock-stock-report-page.ts#L257) |
| Page | `stock-storage-types-page` | — | [stock-settings-pages.ts · 360](../../../apps/stock/ui/pages/stock-settings-pages.ts#L360) |
| Page | `stock-transfer-page` | — | [stock-transfer-page.ts · 153](../../../apps/stock/ui/pages/stock-transfer-page.ts#L153) |
| Page | `stock-transfers-page` | — | [stock-transfers-page.ts · 76](../../../apps/stock/ui/pages/stock-transfers-page.ts#L76) |
| Page | `stock-tsd-home-page` | — | [stock-tsd-home-page.ts · 1579](../../../apps/stock/ui/pages/tsd/stock-tsd-home-page.ts#L1579) |
| Page | `stock-tsd-login-page` | — | [stock-tsd-login-page.ts · 147](../../../apps/stock/ui/pages/tsd/stock-tsd-login-page.ts#L147) |
| Page | `stock-uoms-page` | — | [stock-uoms-page.ts · 234](../../../apps/stock/ui/pages/stock-uoms-page.ts#L234) |
| Page | `stock-valuation-batches-page` | — | [stock-valuation-batches-page.ts · 261](../../../apps/stock/ui/pages/stock-valuation-batches-page.ts#L261) |
| Page | `stock-valuation-journal-page` | — | [stock-valuation-journal-page.ts · 555](../../../apps/stock/ui/pages/stock-valuation-journal-page.ts#L555) |
| Page | `stock-valuation-page` | — | [stock-valuation-page.ts · 368](../../../apps/stock/ui/pages/stock-valuation-page.ts#L368) |
| Page | `stock-warehouses-page` | — | [stock-settings-pages.ts · 327](../../../apps/stock/ui/pages/stock-settings-pages.ts#L327) |
| Page | `stock-waves-page` | — | [stock-settings-pages.ts · 1054](../../../apps/stock/ui/pages/stock-settings-pages.ts#L1054) |

## sync

| Вид | Тег или константа | Ключ | Исходник |
|---|---|---|---|
| Modal | `sync-call-incoming-modal` | `SyncCallIncomingModal.modalKind` | [sync-call-incoming-modal.ts · 159](../../../apps/sync/ui/modals/sync-call-incoming-modal.ts#L159) |
| Modal | `sync-call-overlay-modal` | `SyncCallOverlayModal.modalKind` | [sync-call-overlay-modal.ts · 2998](../../../apps/sync/ui/modals/sync-call-overlay-modal.ts#L2998) |
| Modal | `sync-channel-create-modal` | `SyncChannelCreateModal.modalKind` | [sync-channel-create-modal.ts · 299](../../../apps/sync/ui/modals/sync-channel-create-modal.ts#L299) |
| Modal | `sync-channel-edit-modal` | `SyncChannelEditModal.modalKind` | [sync-channel-edit-modal.ts · 747](../../../apps/sync/ui/modals/sync-channel-edit-modal.ts#L747) |
| Modal | `sync-channel-members-add-modal` | `SyncChannelMembersAddModal.modalKind` | [sync-channel-members-add-modal.ts · 129](../../../apps/sync/ui/modals/sync-channel-members-add-modal.ts#L129) |
| Modal | `sync-channel-notifications-modal` | `SyncChannelNotificationsModal.modalKind` | [sync-channel-notifications-modal.ts · 88](../../../apps/sync/ui/modals/sync-channel-notifications-modal.ts#L88) |
| Modal | `sync-forward-modal` | `SyncForwardModal.modalKind` | [sync-forward-modal.ts · 181](../../../apps/sync/ui/modals/sync-forward-modal.ts#L181) |
| Modal | `sync-namespace-modal` | `SyncNamespaceModal.modalKind` | [sync-namespace-modal.ts · 191](../../../apps/sync/ui/modals/sync-namespace-modal.ts#L191) |
| Page | `sync-call-join-page` | — | [sync-call-join-page.ts · 482](../../../apps/sync/ui/pages/sync-call-join-page.ts#L482) |
| Page | `sync-channel-page` | — | [sync-channel-page.ts · 202](../../../apps/sync/ui/pages/sync-channel-page.ts#L202) |
| Page | `sync-join-channel-page` | — | [sync-join-channel-page.ts · 125](../../../apps/sync/ui/pages/sync-join-channel-page.ts#L125) |
| Page | `sync-shell-page` | — | [sync-shell-page.ts · 84](../../../apps/sync/ui/pages/sync-shell-page.ts#L84) |

## wiki

| Вид | Тег или константа | Ключ | Исходник |
|---|---|---|---|
| BottomSheet | `wiki-outline-sheet` | `WikiOutlineSheet.bottomSheetKind` | [wiki-outline-sheet.ts · 94](../../../apps/wiki/ui/components/sheets/wiki-outline-sheet.ts#L94) |
| BottomSheet | `wiki-public-tree-sheet` | `WikiPublicTreeSheet.bottomSheetKind` | [wiki-public-tree-sheet.ts · 88](../../../apps/wiki/ui/components/sheets/wiki-public-tree-sheet.ts#L88) |
| BottomSheet | `wiki-tree-sheet` | `WikiTreeSheet.bottomSheetKind` | [wiki-tree-sheet.ts · 139](../../../apps/wiki/ui/components/sheets/wiki-tree-sheet.ts#L139) |
| BottomSheet | `wiki-workspace-picker-sheet` | `WikiWorkspacePickerSheet.bottomSheetKind` | [wiki-workspace-picker-sheet.ts · 11](../../../apps/wiki/ui/components/sheets/wiki-workspace-picker-sheet.ts#L11) |
| Modal | `wiki-import-report-modal` | `WikiImportReportModal.modalKind` | [wiki-import-report-modal.ts · 118](../../../apps/wiki/ui/modals/wiki-import-report-modal.ts#L118) |
| Modal | `wiki-move-page-modal` | `WikiMovePageModal.modalKind` | [wiki-move-page-modal.ts · 208](../../../apps/wiki/ui/modals/wiki-move-page-modal.ts#L208) |
| Modal | `wiki-page-access-modal` | `WikiPageAccessModal.modalKind` | [wiki-page-access-modal.ts · 665](../../../apps/wiki/ui/modals/wiki-page-access-modal.ts#L665) |
| Page | `wiki-history-page` | — | [wiki-history-page.ts · 375](../../../apps/wiki/ui/pages/wiki-history-page.ts#L375) |
| Page | `wiki-home-page` | — | [wiki-home-page.ts · 218](../../../apps/wiki/ui/pages/wiki-home-page.ts#L218) |
| Page | `wiki-public-preview-page` | — | [wiki-public-preview-page.ts · 457](../../../apps/wiki/ui/pages/wiki-public-preview-page.ts#L457) |
| Page | `wiki-search-page` | — | [wiki-search-page.ts · 244](../../../apps/wiki/ui/pages/wiki-search-page.ts#L244) |

## worktracker

| Вид | Тег или константа | Ключ | Исходник |
|---|---|---|---|
| BottomSheet | `worktracker-task-properties-sheet` | `WorktrackerTaskPropertiesSheet.bottomSheetKind` | [worktracker-task-properties-sheet.ts · 58](../../../apps/worktracker/ui/components/sheets/worktracker-task-properties-sheet.ts#L58) |
| Modal | `worktracker-board-create-modal` | `WorktrackerBoardCreateModal.modalKind` | [board-create-modal.ts · 88](../../../apps/worktracker/ui/modals/board-create-modal.ts#L88) |
| Modal | `worktracker-board-settings-modal` | `WorktrackerBoardSettingsModal.modalKind` | [board-settings-modal.ts · 540](../../../apps/worktracker/ui/modals/board-settings-modal.ts#L540) |
| Modal | `worktracker-work-item-create-modal` | `WorkItemCreateModal.modalKind` | [worktracker-work-item-create-modal.ts · 127](../../../core/frontend/static/lib/components/worktracker-work-item-create-modal.ts#L127) |
| Page | `worktracker-board-page` | — | [board-page.ts · 600](../../../apps/worktracker/ui/pages/board-page.ts#L600) |
| Page | `worktracker-inbox-page` | — | [inbox-page.ts · 378](../../../apps/worktracker/ui/pages/inbox-page.ts#L378) |
| Page | `worktracker-my-tasks-page` | — | [my-tasks-page.ts · 149](../../../apps/worktracker/ui/pages/my-tasks-page.ts#L149) |
| Page | `worktracker-queue-detail-page` | — | [queue-detail-page.ts · 317](../../../apps/worktracker/ui/pages/queue-detail-page.ts#L317) |
| Page | `worktracker-queues-page` | — | [queues-page.ts · 219](../../../apps/worktracker/ui/pages/queues-page.ts#L219) |
| Page | `worktracker-work-item-detail-page` | — | [work-item-detail-page.ts · 276](../../../apps/worktracker/ui/pages/work-item-detail-page.ts#L276) |

## core

| Вид | Тег или константа | Ключ | Исходник |
|---|---|---|---|
| BottomSheet | `platform-service-switcher-sheet` | `PlatformServiceSwitcherSheet.bottomSheetKind` | [platform-service-switcher-sheet.ts · 495](../../../core/frontend/static/lib/components/sheets/platform-service-switcher-sheet.ts#L495) |
| Modal | `auth-modal` | `AuthModal.modalKind` | [auth-modal.ts · 334](../../../core/frontend/static/lib/components/auth-modal.ts#L334) |
| Modal | `company-modal` | `CompanyModal.modalKind` | [company-modal.ts · 279](../../../core/frontend/static/lib/components/company-modal.ts#L279) |
| Modal | `platform-calendar-modal` | `PlatformCalendarModal.modalKind` | [platform-calendar-modal.ts · 26](../../../core/frontend/static/lib/components/platform-calendar-modal.ts#L26) |
| Modal | `platform-catalog-product-picker` | `PlatformCatalogProductPicker.modalKind` | [product-picker.ts · 178](../../../core/frontend/static/lib/catalog/product-picker.ts#L178) |
| Modal | `platform-company-variable-editor-modal` | `PlatformCompanyVariableEditorModal.modalKind` | [platform-company-variable-editor-modal.ts · 386](../../../core/frontend/static/lib/components/variables/platform-company-variable-editor-modal.ts#L386) |
| Modal | `platform-file-picker-modal` | `PlatformFilePickerModal.modalKind` | [platform-file-picker-modal.ts · 685](../../../core/frontend/static/lib/components/platform-file-picker-modal.ts#L685) |
| Modal | `platform-file-viewer-modal` | `PlatformFileViewerModal.modalKind` | [platform-file-viewer-modal.ts · 633](../../../core/frontend/static/lib/components/platform-file-viewer-modal.ts#L633) |
| Modal | `platform-mail-modal` | `PlatformMailModal.modalKind` | [platform-mail-modal.ts · 4803](../../../core/frontend/static/lib/components/platform-mail-modal.ts#L4803) |
| Modal | `platform-services-modal` | `PlatformServicesModal.modalKind` | [platform-services-modal.ts · 54](../../../core/frontend/static/lib/components/platform-services-modal.ts#L54) |
| Modal | `platform-user-info-modal` | `PlatformUserInfoModal.modalKind` | [platform-user-info-modal.ts · 1107](../../../core/frontend/static/lib/components/platform-user-info-modal.ts#L1107) |
| Modal | `platform-work-item-modal` | `PlatformWorkItemModal.modalKind` | [platform-work-item-modal.ts · 59](../../../core/frontend/static/lib/components/platform-work-item-modal.ts#L59) |
| Modal | `platform-zone-editor-modal` | `PlatformZoneEditorModal.modalKind` | [platform-zone-editor-modal.ts · 444](../../../core/frontend/static/lib/modals/platform-zone-editor-modal.ts#L444) |
| Page | `flow-ui-page` | — | [flow-ui-page.ts · 174](../../../core/frontend/static/lib/flow-ui/components/flow-ui-page.ts#L174) |
| Page | `platform-services-page` | — | [platform-services-page.ts · 37](../../../core/frontend/static/lib/base/platform-services-page.ts#L37) |
| Page | `platform-shell-page` | — | [platform-shell-page.ts · 127](../../../core/frontend/static/lib/components/platform-shell-page.ts#L127) |
