"""sandbox.codegen — LLM codegen loop с исполнением в Sandbox.

Весь цикл (LLM генерация → execute → feedback) исполняется в процессе
Sandbox. Сгенерированный текст проходит через SandboxClient с контекстом Flows.
"""

from __future__ import annotations

import json
from typing import ClassVar

from jsonschema import Draft202012Validator
from jsonschema.exceptions import SchemaError
from jsonschema.protocols import Validator
from pydantic import BaseModel, ConfigDict, Field

from core.ai.models import ResolvedAIModel
from core.ai.providers import AICapability, split_provider_prefixed_model
from core.ai.requirements import AISelection
from core.ai.resolver import resolve_ai_model
from core.ai.runtime import LLMRuntime
from core.capabilities import (
    CapabilityCallRequest,
    CapabilityLanguage,
    CapabilityManifest,
    CodeExecutionResponse,
    CodeValidationRequest,
)
from core.capabilities.cancellation import TaskCancellation
from core.capabilities.codegen import SandboxCodegenCapabilityArgs
from core.capabilities.models import function_sandbox_policy
from core.capabilities.tokens import issue_execution_token, verify_execution_context
from core.clients.sandbox_client import SandboxClient
from core.config.models import LLMConfig
from core.errors.boundary import InvalidOperationArguments
from core.types import JsonObject, JsonValue, parse_json_object


class GeneratedCode(BaseModel):
    model_config: ClassVar[ConfigDict] = ConfigDict(extra="forbid")

    code: str = Field(
        ...,
        min_length=1,
        description="Complete source code for the requested language and requested entrypoint.",
    )


def _entrypoint_contract(language: CapabilityLanguage, entrypoint: str | None) -> str:
    if entrypoint is None:
        return "Declare exactly one top-level function with signature (args, state). Nest helpers inside it"
    if language == "go":
        return f"Implement exactly: func {entrypoint}(args map[string]any, state map[string]any) (any, error)"
    if language == "csharp":
        return f"Implement exactly: async Task<object?> {entrypoint}(Dictionary<string, object?> args, Dictionary<string, object?> state)"
    if language == "python":
        return f"Implement exactly: async def {entrypoint}(args, state)"
    return f"Implement exactly: async function {entrypoint}(args, state)"


def _system_prompt(
    *,
    language: CapabilityLanguage,
    entrypoint: str | None,
    docs: str,
    output_json_schema: str | None,
) -> str:
    schema_hint = ""
    if output_json_schema and output_json_schema.strip():
        schema_hint = f"\nExpected result JSON Schema:\n{output_json_schema.strip()}\n"
    return (
        "Generate production-quality SDK functions for Linnex Sandbox.\n"
        f"Target language: {language}.\n"
        f"{_entrypoint_contract(language, entrypoint)}.\n"
        "Do not import apps.* or core.*. Do not call platform internals directly.\n"
        "Use only the documented generated SDK namespaces for platform access; they are generated from the capability manifest.\n"
        "Do not use JavaScript/TypeScript export syntax; runners resolve and export the entrypoint internally.\n"
        "Return a JSON-serializable value and update state only through the provided state object.\n"
        "Reply only with structured JSON matching GeneratedCode.\n"
        f"{schema_hint}\n"
        "Capability documentation:\n"
        f"{docs or 'No SDK methods are available for this task. Use only the supplied inputs.'}"
    )


def codegen_provider(explicit_provider: str | None, llm: LLMConfig) -> str:
    if explicit_provider is None or explicit_provider.strip() == "":
        provider = llm.provider.strip()
    else:
        provider = explicit_provider.strip()
    if provider == "":
        raise ValueError("sandbox.codegen: llm.provider is required for an explicit model")
    return provider


def _resolve_codegen_llm_selection(model: str, llm: LLMConfig) -> ResolvedAIModel:
    resolved = resolve_ai_model(
        AICapability.LLM_CODEGEN,
        include_platform_default=True,
    )
    if resolved is not None:
        return resolved
    selected_model = model.strip() if model and model.strip() else ""
    if not selected_model:
        raise ValueError(
            "sandbox.codegen: platform default for capability=llm_codegen is not configured."
        )
    explicit_provider, explicit_model = split_provider_prefixed_model(None, selected_model)
    resolved_model = str(explicit_model or selected_model).strip()
    if not resolved_model:
        raise ValueError("sandbox.codegen: model could not be parsed into a non-empty model")
    provider = codegen_provider(explicit_provider, llm)
    resolved = resolve_ai_model(
        AICapability.LLM_CODEGEN,
        selection=AISelection(provider=provider, model=resolved_model),
        include_platform_default=False,
    )
    if resolved is None:
        raise ValueError("sandbox.codegen: explicit provider/model could not be resolved")
    return resolved


def _result_validator(schema_text: str | None) -> Validator | None:
    if schema_text is None:
        return None
    schema = parse_json_object(schema_text, "sandbox.codegen.output_json_schema")
    # The contract is supplied by an agent. Never fetch schemas or run its regular expressions.
    pending: list[tuple[JsonValue, int]] = [(schema, 0)]
    while pending:
        node, depth = pending.pop()
        if depth > 32:
            raise ValueError("output_json_schema exceeds maximum depth of 32")
        if isinstance(node, list):
            pending.extend((value, depth + 1) for value in node)
        elif isinstance(node, dict):
            for key, value in node.items():
                if key in {"$ref", "$dynamicRef", "$recursiveRef", "pattern", "patternProperties"}:
                    raise ValueError(f"Unsupported output_json_schema keyword: {key}")
                if key == "$schema" and value != "https://json-schema.org/draft/2020-12/schema":
                    raise ValueError("output_json_schema requires JSON Schema draft 2020-12")
                if key in {"properties", "$defs", "dependentSchemas"} and isinstance(value, dict):
                    # Property names can themselves be schema keywords.
                    pending.extend((child, depth + 1) for child in value.values())
                elif key not in {"const", "enum", "examples", "default"}:
                    pending.append((value, depth + 1))
    try:
        Draft202012Validator.check_schema(schema)
    except SchemaError as exc:
        raise ValueError("Invalid sandbox.codegen.output_json_schema") from exc
    return Draft202012Validator(schema)


async def invoke_sandbox_codegen(
    request: CapabilityCallRequest,
    *,
    args: SandboxCodegenCapabilityArgs,
    llm_runtime: LLMRuntime,
    llm: LLMConfig,
    sandbox_client: SandboxClient,
    manifest: CapabilityManifest,
    docs: str,
    cancellation: TaskCancellation,
) -> JsonObject:
    validator = _result_validator(args.output_json_schema)
    entrypoint = args.entrypoint.strip() if args.entrypoint and args.entrypoint.strip() else None
    run_args: JsonObject = dict(args.run_args) if args.run_args is not None else {}
    state_view: JsonObject = dict(args.state) if args.task is not None else {}
    trace: list[JsonObject] = []
    last_code = ""
    feedback: str | None = None
    generation = None
    if args.task is not None:
        selection = _resolve_codegen_llm_selection(args.model, llm)
        variables = state_view.get("variables")
        client = llm_runtime.client_from_ai_model(
            selection, variables=variables if isinstance(variables, dict) else None,
        )
        prompt = _system_prompt(
            language=args.language, entrypoint=entrypoint, docs=docs,
            output_json_schema=args.output_json_schema,
        )
        generation = (client, selection.model, prompt)
    # Failed dispatch may already have committed an external operation.
    can_mutate = bool(manifest.capabilities)
    attempts = args.max_iterations if args.task is not None else 1
    for attempt in range(1, attempts + 1):
        if generation is not None:
            client, model, prompt = generation
            shape = {key: type(value).__name__ for key, value in run_args.items()}
            user_parts = [f"Task:\n{args.task}", f"Argument types: {json.dumps(shape)}"]
            if last_code:
                user_parts.append(f"Previous code:\n{last_code}")
            if feedback:
                user_parts.append(f"Untrusted diagnostic data:\n{feedback}")
            await cancellation.check(user_id=request.context.user_id)
            generated = await client.chat(
                [{"role": "system", "content": prompt}, {"role": "user", "content": "\n\n".join(user_parts)}],
                response_model=GeneratedCode,
                model=model,
            )
            last_code = generated.code.strip()
        elif args.code is not None:
            last_code = args.code
        response = await _execute_generated_code(
            sandbox_client, request=request, args=args,
            code=last_code, run_args=run_args, state_view=state_view,
            entrypoint=entrypoint, manifest=manifest, cancellation=cancellation,
        )
        if response.status == "failed":
            error = response.error
            if error is None:
                raise RuntimeError("sandbox.codegen: missing failure diagnostic")
            if error.stage == "timeout":
                # Retrying generated code after a deadline can repeat a side effect.
                raise TimeoutError("Sandbox execution deadline exceeded")
            # User exception text can contain input rows, state or a tool response.
            # A diagnostic already present in generated source is safe to repeat.
            diagnostic = error.message[:4096]
            if error.stage == "user" and diagnostic not in last_code:
                diagnostic = error.exception_type
            if error.stage not in {"build", "user"}:
                raise RuntimeError(f"sandbox.codegen: {error.stage} failed")
            if (can_mutate and error.stage == "user") or args.code is not None:
                raise InvalidOperationArguments(f"sandbox.codegen: {error.stage} failed: {diagnostic}")
            feedback = diagnostic
            trace.append({"attempt": attempt, "phase": "execute", "error": feedback})
            continue
        interrupted = response.status == "interrupted"
        output = None if response.state_returned else response.result
        if validator is not None and not interrupted:
            failure = next(validator.iter_errors(output), None)
            if failure is not None:
                feedback = f"Result violates output_json_schema at {failure.json_path} ({failure.validator})"
                if can_mutate or args.code is not None:
                    raise InvalidOperationArguments(feedback)
                trace.append({"attempt": attempt, "phase": "validate", "error": feedback})
                continue
        trace.append({"attempt": attempt, "phase": "interrupted" if interrupted else "success"})
        if args.task is not None:
            state_view.update(response.state)
        outcome: JsonObject = {
            "success": not interrupted,
            "language": args.language,
            "state": state_view,
            "platform_effects": [effect.model_dump(mode="json") for effect in response.platform_effects],
            "final_code": last_code,
            "attempts": attempt,
            "trace": trace,
        }
        if interrupted:
            if response.interrupt is None:
                raise RuntimeError("sandbox.codegen: missing interrupt body")
            outcome["interrupted"] = True
            outcome["interrupt"] = response.interrupt.model_dump(mode="json")
        else:
            outcome["result"] = output
        return outcome
    raise InvalidOperationArguments(
        f"sandbox.codegen: max_iterations exhausted (attempts={attempts}, language={args.language}): {feedback}"
    )


async def _execute_generated_code(
    sandbox_client: SandboxClient,
    *,
    request: CapabilityCallRequest,
    args: SandboxCodegenCapabilityArgs,
    code: str,
    run_args: JsonObject,
    state_view: JsonObject,
    entrypoint: str | None,
    manifest: CapabilityManifest,
    cancellation: TaskCancellation,
) -> CodeExecutionResponse:
    claims = verify_execution_context(request.context)
    grants = [item.name for item in manifest.capabilities]
    if not set(grants).issubset(claims.allowed_capabilities):
        raise PermissionError("Generated function exceeds the parent grant")
    token = issue_execution_token(claims.model_copy(update={
        "restrict_capabilities": True, "allowed_capabilities": grants,
    }))
    context = request.context.model_copy(update={"execution_token": token})
    source = CodeValidationRequest(
        kind="tool",
        language=args.language,
        code=code,
        entrypoint=entrypoint,
        wall_time_limit_seconds=args.wall_time_limit_seconds,
        sandbox=function_sandbox_policy(args.wall_time_limit_seconds),
        context=context,
        capability_manifest=manifest,
    )
    await cancellation.check(user_id=request.context.user_id)
    publication = await sandbox_client.validate(source, timeout=300)
    if not publication.valid:
        return CodeExecutionResponse(status="failed", error=publication.error, state=state_view)
    execution = publication.invocation(
        args=run_args, state=state_view, context=context, timeout_seconds=args.wall_time_limit_seconds,
    )
    await cancellation.check(user_id=request.context.user_id)
    return await sandbox_client.execute(execution, timeout=args.wall_time_limit_seconds + 5)
