"""NetWorkle OpenFGA helpers (не shared — только NetWorkle domain)."""

from apps.networkle.authz.tuples import (
    networkle_entity_namespace_link,
    networkle_entity_owner_tuple,
    networkle_grant_tuple,
    networkle_namespace_company_editor_tuple,
    networkle_namespace_company_link,
    networkle_namespace_company_viewer_tuple,
)

__all__ = [
    "networkle_entity_namespace_link",
    "networkle_entity_owner_tuple",
    "networkle_grant_tuple",
    "networkle_namespace_company_editor_tuple",
    "networkle_namespace_company_link",
    "networkle_namespace_company_viewer_tuple",
]
