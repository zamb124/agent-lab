"""Платформенный триумвират скоупов user/agent/session — единый стандарт видимости."""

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
    "scope_stamp_attributes",
    "scope_visible",
]
