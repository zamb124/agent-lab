"""Платформенный триумвират скоупов user/agent/session — единый стандарт видимости."""

from core.scopes.derivation import (
    artifact_visible_in_context,
    initiator_from_context,
    scope_context_for_execution,
    scope_context_from_context,
    validate_scope_stamp_coherence,
    validate_scope_stamp_mutation,
)
from core.scopes.models import (
    ArtifactScope,
    ScopeContext,
    ScopeDimension,
    scope_visible,
)
from core.scopes.stamping import (
    SCOPE_ATTR,
    SCOPE_FLOW_ID_ATTR,
    SCOPE_SESSION_ID_ATTR,
    SCOPE_SUBJECT_USER_ID_ATTR,
    artifact_scope_from_attributes,
    build_artifact_scope,
    scope_stamp_attributes,
)

__all__ = [
    "SCOPE_ATTR",
    "SCOPE_FLOW_ID_ATTR",
    "SCOPE_SESSION_ID_ATTR",
    "SCOPE_SUBJECT_USER_ID_ATTR",
    "ArtifactScope",
    "ScopeContext",
    "ScopeDimension",
    "artifact_scope_from_attributes",
    "build_artifact_scope",
    "artifact_visible_in_context",
    "initiator_from_context",
    "scope_context_for_execution",
    "scope_context_from_context",
    "scope_stamp_attributes",
    "scope_visible",
    "validate_scope_stamp_coherence",
    "validate_scope_stamp_mutation",
]
