"""
Модели для системы идентификации и авторизации.
"""

from enum import Enum
from typing import ClassVar, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from core.types import JsonObject
from core.utils.time import Instant, utcnow


class UserStatus(str, Enum):
    """Статус пользователя"""

    ACTIVE = "active"
    INACTIVE = "inactive"
    BANNED = "banned"


class AuthProvider(str, Enum):
    """Перечисление доступных провайдеров авторизации"""

    YANDEX = "yandex"
    GOOGLE = "google"
    GITHUB = "github"
    APPLE = "apple"
    DEMO = "demo"
    BADGE = "badge"


ANONYMOUS_USER_ID = "anonymous"
GUEST_USER_ID_PREFIX = "guest:"
SYSTEM_COMPANY_ID = "system"
AI_PROVIDERS_METADATA_KEY = "ai_providers"
"""Компания платформы: системный tenant админов и событий вне контекста компании."""


def is_platform_user_id(user_id: str) -> bool:
    """Идентичность из реестра пользователей: не аноним и не гость звонка по ссылке."""
    return user_id not in ("", ANONYMOUS_USER_ID) and not user_id.startswith(GUEST_USER_ID_PREFIX)


class ProviderUserInfo(BaseModel):
    """Информация о пользователе от провайдера"""

    provider_user_id: str = Field(description="ID пользователя у провайдера")
    email: str = Field(description="Email пользователя")
    name: str = Field(description="Имя пользователя")
    avatar_url: str | None = Field(default=None, description="URL аватара")
    raw_data: JsonObject = Field(default_factory=dict, description="Сырые данные от провайдера")


class AuthRequest(BaseModel):
    """Запрос на завершение авторизации"""

    provider: AuthProvider = Field(description="Провайдер авторизации")
    code: str = Field(description="Код авторизации от провайдера")
    state: str = Field(description="State для проверки CSRF")
    redirect_uri: str | None = Field(default=None, description="URI для редиректа")
    oauth_first_login_user_json: str | None = Field(
        default=None,
        description="Apple: JSON из query-параметра user при первой авторизации (имя)",
    )


class MobileLogin(BaseModel):
    app_id: str = Field(min_length=3, max_length=128)
    challenge: str = Field(pattern=r"^[0-9a-f]{64}$")


class AuthState(BaseModel):
    """Временное OAuth state, сохраненное между start_auth и callback."""

    provider: AuthProvider = Field(description="Провайдер авторизации")
    redirect_uri: str = Field(description="OAuth redirect_uri, использованный при старте")
    original_host: str | None = Field(default=None, description="Хост, с которого начат вход")
    return_path: str | None = Field(default=None, description="Путь возврата после входа")
    mobile: MobileLogin | None = None
    created_at: Instant = Field(
        default_factory=utcnow,
        description="Время создания state",
    )


class AuthCodeCache(BaseModel):
    """Кеш результата OAuth callback для одноразового provider code."""

    user_id: str = Field(description="ID авторизованного пользователя")
    session_id: str = Field(description="ID созданной auth-сессии")
    token: str = Field(description="JWT, выпущенный для callback")


class SidebarNavEntry(BaseModel):
    """Элемент дерева бокового меню пространства (NetWorkle).

    Лист: задан ``route_key``. Группа: непустой ``children``.
    """

    model_config: ClassVar[ConfigDict] = ConfigDict(extra="forbid")

    nav_id: str = Field(min_length=1, description="Стабильный id для active state и редактора")
    label: str = Field(description="Подпись пункта")
    icon: str | None = Field(default=None, description="Имя иконки platform-icon")
    route_key: str | None = Field(default=None, description="Ключ маршрута SPA (лист)")
    search: str = Field(
        default="",
        description="Query с ведущим ? для history",
    )
    children: list["SidebarNavEntry"] = Field(default_factory=list)

    @model_validator(mode="after")
    def _leaf_or_group(self) -> "SidebarNavEntry":
        has_children = len(self.children) > 0
        rk = (self.route_key or "").strip()
        if bool(has_children):
            if bool(rk):
                raise ValueError('SidebarNavEntry: group must not set route_key')
            sch = (self.search or "").strip()
            if bool(sch):
                raise ValueError('SidebarNavEntry: group must not set search')
        else:
            if not bool(rk):
                raise ValueError('SidebarNavEntry: leaf requires a non-empty route_key')
        return self


class NamespaceAutomationRule(BaseModel):
    """Правило автоматизации пространства (контракт хранения; исполнитель — flows/scheduler)."""

    model_config: ClassVar[ConfigDict] = ConfigDict(extra="forbid")

    rule_id: str = Field(min_length=1)
    entity_type: str = Field(min_length=1)
    trigger: str = Field(min_length=1, description="entity_created | stage_changed | …")
    action: str = Field(min_length=1, description="run_flow | notify | …")
    flow_id: str | None = Field(default=None)


class SuggestsSettings(BaseModel):
    """Настройки фоновой генерации саджестов (дубли/пропущенные)."""

    enabled: bool = Field(default=False, title="Включить фоновый поиск саджестов")
    cron: str = Field(default="0 2 * * *", title="Cron-расписание для генерации")
    schedule_task_id: str | None = Field(
        default=None, description="ID платформенной задачи расписания"
    )


class AgentMemoryDisposition(BaseModel):
    """Характер рассуждения банка памяти: structured traits для reflect.

    У Hindsight disposition — свободный текст; structured traits дают UI-контролы
    и предсказуемое влияние на промпт.
    """

    skepticism: Literal["low", "medium", "high"] = Field(
        default="medium",
        title="Скептицизм",
        description="При high reflect явно маркирует слабо подтверждённое",
    )
    citation_strictness: Literal["relaxed", "strict"] = Field(
        default="strict",
        title="Строгость цитат",
    )
    answer_verbosity: Literal["concise", "standard", "detailed"] = Field(
        default="standard",
        title="Форма ответа",
    )


class NamespaceNetworkleSettings(BaseModel):
    """Настройки NETWORKLE для namespace (заметки: голос, контекст, метаданные интеграций)."""

    show_note_voice_ui: bool = Field(default=True, title="Показывать выбор голоса")
    default_note_voice: Literal["self", "none", "last"] = Field(
        default="self",
        title="Голос по умолчанию для новой заметки",
    )
    default_context_entity_id: str | None = Field(
        default=None,
        title="Якорь контекста по умолчанию",
    )
    integrations: dict[str, JsonObject] = Field(
        default_factory=dict,
        title="Метаданные интеграций по ключу провайдера",
        description=(
            "Только отображение и подсказки; секреты хранятся в OAuth credentials. "
            "Для автосинка (если поддерживает коннектор): auto_sync_enabled, auto_sync_cron, "
            "auto_sync_timezone, auto_sync_schedule_task_id, auto_sync_oauth_user_id."
        ),
    )
    sidebar_navigation: list[SidebarNavEntry] | None = Field(
        default=None,
        title="Дерево основного меню сайдбара",
        description="None: клиент строит меню из типов пространства",
    )
    default_flow_by_entity_type: dict[str, str] = Field(
        default_factory=dict,
        title="Идентификатор flow по умолчанию для типа сущности",
    )
    automation_rules: list[NamespaceAutomationRule] = Field(default_factory=list)
    suggests: SuggestsSettings = Field(
        default_factory=SuggestsSettings,
        title="Настройки саджестов",
    )
    agent_memory_bank: bool = Field(
        default=False,
        title="Банк памяти агента",
        description="True только у пространства, созданного из шаблона agent_memory",
    )
    agent_memory_recall_mission: str | None = Field(
        default=None,
        title="Миссия recall памяти",
    )
    agent_memory_observation_mission: str | None = Field(
        default=None,
        title="Миссия наблюдений памяти",
    )
    agent_memory_disposition: AgentMemoryDisposition | None = Field(
        default=None,
        title="Характер памяти",
        description="Structured traits reflect: скептицизм, строгость цитат, форма ответа",
    )

    @model_validator(mode="after")
    def _validate_agent_memory_missions(self) -> "NamespaceNetworkleSettings":
        if not self.agent_memory_bank:
            return self
        if self.agent_memory_recall_mission is None or not self.agent_memory_recall_mission.strip():
            raise ValueError("agent_memory_recall_mission is required for agent memory bank")
        if self.agent_memory_observation_mission is None or not self.agent_memory_observation_mission.strip():
            raise ValueError("agent_memory_observation_mission is required for agent memory bank")
        return self


class NamespaceSyncSettings(BaseModel):
    """Настройки Sync для namespace (поведение каналов и звонков пространства)."""

    transcribe_voice_messages: bool = Field(
        default=False,
        title="Авто-расшифровка голосовых",
        description="Автоматически отправлять голосовые сообщения на STT после загрузки",
    )
    speech_to_chat_enabled: bool = Field(
        default=False,
        title="Речь звонка в ленту",
        description="Постить расшифрованные сегменты речи звонка как сообщения в ленту канала",
    )


class NamespaceKind(str, Enum):
    """Вид платформенного namespace (company workspace / personal / technical)."""

    COMPANY_WORKSPACE = "company_workspace"
    PERSONAL = "personal"
    TECHNICAL = "technical"


_ = SidebarNavEntry.model_rebuild()
