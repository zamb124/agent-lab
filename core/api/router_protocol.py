"""Internal Router paths. Session auth is replaced by service auth only on these exact endpoints."""

ROUTER_CONTROL_PATH = "/frontend/api/internal/router/{action}"
ROUTER_ADMISSION_ACTIONS = ("admit", "reconnect")
ROUTER_INFERENCE_ACTION = "inference"
ROUTER_BEARER_ACTIONS = ("catalog", ROUTER_INFERENCE_ACTION, *ROUTER_ADMISSION_ACTIONS)
ROUTER_CONTROL_ACTIONS = ("ready", *ROUTER_BEARER_ACTIONS, "finish")
