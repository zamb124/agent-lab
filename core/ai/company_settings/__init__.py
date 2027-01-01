"""Per-company AI provider storage schema and secret helpers.

Runtime resolution and executable clients are public through ``core.ai``. This
package owns only the persisted ``Company.metadata['ai_providers']`` contract,
and exposes credential operations for records persisted in this schema.
"""

from core.ai.company_settings.schema import (
    CUSTOM_PROVIDER_REF_PREFIX,
    CUSTOM_PROVIDER_SLUG,
    LINNEX_LLM_FREE_MODEL,
    LINNEX_LLM_PROVIDER,
    METADATA_KEY,
    PLATFORM_LLM_PROVIDERS,
    AICapability,
    CapabilityLiteral,
    CompanyAIProviders,
    CompanyCustomOpenAICompatibleProvider,
    CompanyEmbeddingOverride,
    CompanyLLMOverride,
    CompanyRerankOverride,
    CompanyVoiceOverride,
    LLMContextPatch,
    override_cost_origin,
)
from core.secrets.credentials import (
    decrypt_secret,
    encrypt_secret,
    mask_encrypted_secret,
)

__all__ = [
    "AICapability",
    "CapabilityLiteral",
    "CompanyAIProviders",
    "CompanyCustomOpenAICompatibleProvider",
    "CompanyEmbeddingOverride",
    "CompanyLLMOverride",
    "CompanyRerankOverride",
    "CompanyVoiceOverride",
    "LLMContextPatch",
    "override_cost_origin",
    "CUSTOM_PROVIDER_REF_PREFIX",
    "CUSTOM_PROVIDER_SLUG",
    "LINNEX_LLM_FREE_MODEL",
    "LINNEX_LLM_PROVIDER",
    "METADATA_KEY",
    "PLATFORM_LLM_PROVIDERS",
    "decrypt_secret",
    "encrypt_secret",
    "mask_encrypted_secret",
]
