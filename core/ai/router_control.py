"""Control boundary after authorization. Caller identity and prices never come from the payload."""

from collections.abc import Awaitable, Callable
from datetime import timedelta
from uuid import UUID

from pydantic import Field, StrictBool, model_validator

from core.billing.router import (
    Counter,
    Digest,
    Identifier,
    RouterAdmission,
    RouterBinding,
    RouterConflictError,
    RouterDelivery,
)
from core.billing.service import BillingService
from core.http.router_egress import NetworkPath, RouterEgress
from core.models.base import StrictBaseModel
from core.models.identity_models import Company
from core.models.router_key import ModelName, RouterChatProfile, RouterKeyPolicy
from core.models.router_operation import RouterOperation
from core.types import JsonObject, model_json_object

_IMAGE_FIELDS = ("n", "size", "quality", "output_format", "resolution", "aspect_ratio",
                 "background", "output_compression", "seed")


def image_parameters(payload: JsonObject, *, editing: bool = False) -> JsonObject | None:
    """The same safe projection is used for discovery and preflight."""
    raw = payload.get("image_parameters")
    if not isinstance(raw, dict):
        return None
    result: JsonObject = {}
    if editing:
        references = raw.get("input_references")
        if not isinstance(references, dict):
            return None
        minimum, maximum = references.get("min"), references.get("max")
        if (type(minimum) is not int or type(maximum) is not int
                or not 0 <= minimum <= maximum or max(1, minimum) > min(16, maximum)):
            return None
        bounds: JsonObject = {"type": "range", "min": max(1, minimum), "max": min(16, maximum)}
        for name in ("min_edge", "max_pixels"):
            if name in references:
                limit = references[name]
                if type(limit) is not int or not 0 < limit <= 2**53 - 1:
                    return None
                bounds[name] = limit
        result["image"] = bounds
    for name in _IMAGE_FIELDS:
        if editing and name not in ("n", "size", "quality", "background", "output_format"):
            continue
        rule = raw.get(name)
        if not isinstance(rule, dict):
            continue
        kind = rule.get("type")
        if name in ("seed", "size") and kind == "boolean":
            result[name] = {"type": "boolean"}
        elif name in ("n", "output_compression") and kind == "range":
            lo, hi = rule.get("min"), rule.get("max")
            if type(lo) is int and type(hi) is int and 0 <= lo <= hi <= 100:
                result[name] = {"type": "range", "min": lo, "max": hi}
        elif kind == "enum" and name not in ("n", "seed", "size", "output_compression"):
            options = rule.get("values")
            if isinstance(options, list) and 0 < len(options) <= 128 and all(
                isinstance(option, str) and 0 < len(option) <= 64 for option in options
            ):
                values = [option for option in options if name != "output_format" or option in ("png", "jpeg", "webp")]
                if values:
                    result[name] = {"type": "enum", "values": values}
    return result


class UnsupportedImageParameter(ValueError):
    """The exact model cannot serve this combination. No operation was admitted."""

    @property
    def code(self) -> str:
        match self.args:
            case ("min_edge",):
                return "image_edge_too_short"
            case ("max_pixels",):
                return "image_pixel_limit_exceeded"
            case _:
                return "unsupported_image_parameter"


class ModelChain(StrictBaseModel):
    request_id: UUID
    models: list[ModelName] = Field(min_length=2, max_length=4)


class UnsupportedRouteProfile(ValueError):
    """The actual payload does not match the confirmed model publication."""


class RouterCall(StrictBaseModel):
    operation_id: UUID
    request_digest: Digest
    wire_digest: Digest | None = None
    inference_digest: Digest | None = None
    idempotency_digest: Digest | None
    endpoint: Identifier
    api_version: str | None
    model: Identifier
    fields: list[str]
    route_profile: RouterChatProfile | None = None
    stream: StrictBool
    pricing_dimensions: JsonObject
    body_bytes: Counter
    max_tokens: Counter | None

    chain: ModelChain | None = None

    @model_validator(mode="after")
    def _check_chain(self) -> "RouterCall":
        if self.chain is not None:
            models = self.chain.models
            if (self.endpoint not in {"chat/completions", "responses"} or self.wire_digest is not None
                    or len(set(models)) != len(models) or self.model not in models
                    or (models[0] == self.model) != (self.operation_id == self.chain.request_id)):
                raise ValueError("Invalid Router model sequence")
        return self

    def check_image_parameters(self, parameters: JsonObject) -> None:
        """Check only bounded dimensions from Router, never the prompt or file content."""
        dimensions = self.pricing_dimensions
        if self.endpoint == "images/edits":
            if "mask" in self.fields or "input_fidelity" in self.fields:
                raise UnsupportedImageParameter("image")
            images = dimensions.get("input_images")
            rule = parameters.get("image")
            if not isinstance(rule, dict):
                raise UnsupportedImageParameter("image")
            lo, hi = rule.get("min"), rule.get("max")
            if type(lo) is not int or type(hi) is not int or type(images) is not int or not lo <= images <= hi:
                raise UnsupportedImageParameter("image")
            min_edge, max_pixels = rule.get("min_edge"), rule.get("max_pixels")
            shortest, largest = dimensions.get("smallest_input_edge"), dimensions.get("largest_input_pixels")
            if type(min_edge) is int and (type(shortest) is not int or shortest < min_edge):
                raise UnsupportedImageParameter("min_edge")
            if type(max_pixels) is int and (type(largest) is not int or not 0 < largest <= max_pixels):
                raise UnsupportedImageParameter("max_pixels")
        count = dimensions.get("images")
        if type(count) is not int or not 1 <= count <= 10:
            raise UnsupportedImageParameter("n")
        if "size" in self.fields and ("resolution" in self.fields or "aspect_ratio" in self.fields):
            raise UnsupportedImageParameter("size")
        for name in _IMAGE_FIELDS:
            value = count if name == "n" else dimensions.get(name)
            if name != "n" and name not in self.fields:
                continue
            rule = parameters.get(name)
            if name == "n" and rule is None and count == 1:
                continue
            if name == "size" and isinstance(value, str) and "x" not in value:
                rule = parameters.get("resolution")
            if not isinstance(rule, dict):
                raise UnsupportedImageParameter(name)
            if rule.get("type") == "enum":
                values = rule.get("values")
                if isinstance(value, str) and isinstance(values, list) and value in values:
                    continue
            elif rule.get("type") == "range":
                minimum, maximum = rule.get("min"), rule.get("max")
                if type(minimum) is int and type(maximum) is int and type(value) is int and minimum <= value <= maximum:
                    continue
            elif rule.get("type") == "boolean":
                if name == "seed" and type(value) is int:
                    continue
                if name == "size" and isinstance(value, str):
                    width, _, height = value.partition("x")
                    if all(part.isascii() and part.isdecimal() and int(part) > 0 for part in (width, height)):
                        continue
            raise UnsupportedImageParameter(name)

    def permitted_by(self, policy: RouterKeyPolicy) -> bool:
        return all(policy.allows(model, self.endpoint) for model in (self.chain.models if self.chain else [self.model]))

    def bind(self, binding: RouterBinding, *, selection_digest: str | None = None) -> RouterAdmission:
        if (self.chain is None) != (selection_digest is None):
            raise ValueError("Expected approved routes for every model in the sequence")
        admission = RouterAdmission(
            operation_id=self.operation_id, request_digest=self.request_digest, selection_digest=selection_digest,
            idempotency_digest=self.idempotency_digest, endpoint=self.endpoint, model_id=self.model,
            user_id=binding.user_id, company_id=binding.company_id, project_id=binding.project_id,
            principal_id=binding.principal_id, connection_revision=binding.connection_revision,
            model_selection=binding.model_selection,
            free_provider=binding.free_provider, free_quota=binding.free_quota,
            cost_origin=binding.cost_origin, maximum_usd=binding.maximum_usd,
            maximum_token_rub=binding.maximum_token_rub, daily_limit_rub=binding.daily_limit_rub,
        )
        if self.chain and (attempt := self.chain.models.index(self.model)):
            admission.parent_id = self.chain.request_id
            admission.model_attempt = attempt
            admission.previous_scope = admission.scope_digest(attempt - 1)
        return admission


class RouterControl:
    def __init__(self, billing: BillingService, egress: RouterEgress, *, max_rate_age: timedelta) -> None:
        self.billing: BillingService = billing
        self.egress: RouterEgress = egress
        self.max_rate_age: timedelta = max_rate_age

    async def admit[T](
        self, company_id: str, path: NetworkPath, authorize: Callable[[Company], tuple[RouterAdmission, T]],
        *, previous: NetworkPath | None = None,
        lock_principal: Callable[[], Awaitable[None]] | None = None,
        before_commit: Callable[[RouterOperation, T], Awaitable[None]] | None = None,
    ) -> tuple[RouterOperation, T]:
        self.egress.validate(path, None, failed=False)
        return await self.billing.admit_router_operation(
            company_id, authorize, max_age=self.max_rate_age, network_path=model_json_object(path),
            replacing=model_json_object(previous) if previous is not None else None,
            lock_principal=lock_principal, before_commit=before_commit,
        )

    async def finish(self, delivery: RouterDelivery) -> RouterOperation:
        receipt = delivery.receipt
        operation_id = str(receipt.operation_id)
        company_id = await RouterOperation.receipt_company_id(operation_id)
        observations: list[tuple[NetworkPath, int | None, bool]] = []

        def validate_path(binding: JsonObject) -> None:
            path = NetworkPath.model_validate(binding)
            failed = receipt.proxy_connect_failed is True
            changed = bool(path.failed_proxy or path.failed_direct)
            failed_primary = None
            if receipt.proxy_attempt == "not_sent":
                # The claim can have committed before its response was lost. Only the first socket was opened.
                if changed:
                    path.proxy = path.failed_proxy
                if (not changed and not path.can_replace) or failed != (path.proxy is not None):
                    raise RouterConflictError(operation_id, changed=True)
            elif receipt.proxy_attempt == "replacement":
                if changed:
                    if path.failed_proxy:
                        failed_primary = path.model_copy(update={"proxy": path.failed_proxy})
                elif not path.can_replace and (path.alternate_proxy or path.alternate_direct):
                    # Inference binds both routes up front.
                    if path.proxy is not None:
                        failed_primary = path.model_copy()
                    path.proxy = path.alternate_proxy
                else:
                    raise RouterConflictError(operation_id, changed=True)
            elif changed:
                raise RouterConflictError(operation_id, changed=True)
            self.egress.validate(path, receipt.proxy_connect_us, failed=failed)
            if failed_primary is not None:
                observations.append((failed_primary, None, True))
            observations.append((path, receipt.proxy_connect_us, failed))

        settled, fresh = await self.billing.settle_router_operation(
            company_id, receipt, validate_path=validate_path, wire_digest=delivery.wire_digest,
        )
        if fresh:
            for sample, micros, failed in observations:
                await self.egress.observe(sample, micros, failed=failed)
        return settled
