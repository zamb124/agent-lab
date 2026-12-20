"""
Builtin flow tools package.

Runtime registration uses `apps.flows.tools.builtin_catalog.builtin_tools()`
and imports concrete tool modules explicitly. The package initializer must stay
side-effect free: eager tool imports pull platform services into low-level eval imports.
"""

__all__: list[str] = []
