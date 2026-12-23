"""Per-company AI provider storage schema and secret helpers.

Runtime resolution and executable clients are public through ``core.ai``. This
package owns only the persisted ``Company.metadata['ai_providers']`` contract,
and Fernet helpers used by API handlers.
"""

from core.ai.company_settings.crypto import (
    decrypt_secret,
    encrypt_secret,
    mask_encrypted_secret,
    mask_secret_plaintext,
)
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
    "mask_secret_plaintext",
]
