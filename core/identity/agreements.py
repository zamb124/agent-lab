"""Shared legal evidence. Only a signed-in human session may bind an account."""

from __future__ import annotations

import asyncio
import re
from functools import lru_cache
from pathlib import Path
from typing import Literal

from core.config.models import PlatformBrandConfig
from core.context import require_context
from core.errors.boundary import PlatformAccessDeniedError, PlatformConflictError
from core.identity.legal_access import current_release, published_edition
from core.models import StrictBaseModel
from core.models.agreement_models import Confirmation, Party
from core.models.i18n_models import Language
from core.models.identity_models import (
    AuthProvider,
    AuthSession,
    LegalRecord,
    PendingProposal,
    User,
    is_platform_user_id,
)
from core.models.identity_models.legal_record import OFFER_LIFETIME, document_digest
from core.platform_brand.resolver import require_brand_resolver, resolve_brand, resolve_brand_domain
from core.types import JsonObject, JsonValue, parse_json_object, require_json_object
from core.utils.time import Instant, format_instant
from core.utils.tokens import TokenType, get_token_service


class Offer(StrictBaseModel):
    offer_id: str
    digest: str
    expires_at: Instant
    text: str
    action: str
    adult_label: str
    authority_label: str


def legal_session(user: User) -> str:
    ctx = require_context()
    token = get_token_service().validate_token(ctx.auth_token) if ctx.auth_token else None
    if (ctx.channel == "ws" or token is None or token.token_type != TokenType.SESSION or token.user_id != user.user_id
            or not is_platform_user_id(user.user_id) or ctx.user.user_id != user.user_id):
        raise PlatformAccessDeniedError("Interactive session required")
    return document_digest(str(ctx.auth_token))


@lru_cache(maxsize=8)
def _namespace(language: Language, name: str) -> JsonObject:
    source = Path(__file__).resolve().parents[1] / "i18n" / "translations" / language.value / f"{name}.json"
    return parse_json_object(source.read_text(encoding="utf-8"))


def _text(value: JsonValue, variables: JsonObject) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError("Missing legal text")

    def render(match: re.Match[str]) -> str:
        replacement = variables[match.group(1)]
        if not isinstance(replacement, (str, int)) or not str(replacement).strip():
            raise ValueError("Missing legal parameter")
        return str(replacement)

    return re.sub(r"\{\{?([A-Za-z0-9_]+)\}\}?", render, value)


def agreement_text(language: Language, key: str, values: JsonObject) -> str:
    labels = require_json_object(_namespace(language, "platform")["agreement"])
    return _text(labels[key], values)


def document_copy(brand: PlatformBrandConfig, language: Language, name: str) -> str:
    source = _namespace(language, name)
    variables: JsonObject = brand.legal.model_dump(mode="json")
    variables["platformName"] = brand.platform_name
    lines = [_text(source["title"], variables),
             _text(source["updated"], variables) + " " + _text(source["updated_at"], variables)]
    sections = (key for key in source if re.fullmatch(r"section_[0-9]+", key))
    for key in sorted(sections, key=lambda name: int(name[8:])):
        section = require_json_object(source[key])
        lines.extend(("", _text(section["title"], variables)))
        paragraphs = (field for field in section if re.fullmatch(r"p[0-9]+", field))
        for paragraph in sorted(paragraphs, key=lambda name: int(name[1:])):
            lines.append(_text(section[paragraph], variables))
        items = section.get("list", [])
        if not isinstance(items, list):
            raise ValueError("Invalid legal list")
        lines.extend("• " + _text(line, variables) for line in items)
    return "\n".join(lines)


def _presentation(brand: PlatformBrandConfig, language: Language, party: Party | None) -> JsonObject:
    values: JsonObject = {"min_age": brand.legal.min_age}
    docs = [document_copy(brand, language, "terms")]
    if party is not None:
        role = party.authority if party.kind == "company" else party.kind
        declaration = agreement_text(language, "declare_" + role, {})
        if party.registered_name:
            customer = agreement_text(language, "customer", {"name": party.registered_name, "inn": party.inn})
            declaration = customer + " " + declaration
        docs.insert(0, declaration)
        docs.append(agreement_text(language, "free", values))
        if party.kind != "personal":
            docs.append(agreement_text(language, "processing", values))
    return {
        "text": "\n\n".join(docs), "locale": language.value,
        "action": agreement_text(language, "join" if party is None else "accept", values),
        "adult_label": agreement_text(language, "age", values),
        "authority_label": agreement_text(language, "authority", values) if party and party.kind == "company" else "",
        "operator_inn": brand.legal.inn,
    }


async def prepare_offer(
    user: User, *, scope: JsonObject, party: Party | None, subject_id: str, language: Language,
) -> Offer:
    """Bind the rendered proposal to one user and workspace or invitation."""
    session = legal_session(user)
    host = require_context().host
    domain = resolve_brand_domain(host)
    brand = resolve_brand(host)
    digest = await published_edition(host)
    server = require_brand_resolver().server
    release = server.legal_releases.get(domain)
    shown = await asyncio.to_thread(_presentation, brand, language, party)
    payload: JsonObject = {
        "presentation": shown, "scope": scope, "session": session, "origin": host,
        "brand": brand.platform_name, "environment": server.env,
        "party": party.model_dump(mode="json") if party else None,
        "edition": digest,
        "contracts": release.contracts if release and current_release(release, digest, payments=False) else None,
    }
    record = await PendingProposal.present(
        actor_id=user.user_id, subject_id=subject_id, purpose="offered",
        host=domain, data=payload,
    )
    expires = record.recorded_at + OFFER_LIFETIME
    return Offer(
        offer_id=record.record_id, digest=record.digest,
        expires_at=expires,
        text=str(shown["text"]), action=str(shown["action"]), adult_label=str(shown["adult_label"]),
        authority_label=str(shown["authority_label"]),
    )


async def validate_offer(
    user: User, confirmation: Confirmation, *, scope: JsonObject, joining: bool,
) -> LegalRecord:
    """Caller holds a shared transaction until acceptance is durably recorded."""
    session = legal_session(user)
    ctx = require_context()
    record = await PendingProposal.lock_original(confirmation.offer_id)
    if (not record or record.purpose != "offered" or record.actor_id != user.user_id
            or record.digest != confirmation.digest or record.host != resolve_brand_domain(ctx.host)):
        raise PlatformAccessDeniedError("Offer does not belong to this session")
    data = record.verified_data()
    if data["origin"] != ctx.host or data["scope"] != scope or data["session"] != session:
        raise PlatformAccessDeniedError("Offer context changed")
    server = require_brand_resolver().server
    if data.get("environment") != server.env:
        raise PlatformAccessDeniedError("Offer environment changed")
    if not await LegalRecord.get(f"accepted:{record.record_id}"):
        digest = await published_edition(ctx.host)
        presented = data.get("edition")
        if presented != digest:
            release = server.legal_releases.get(record.host)
            if (not release or not current_release(release, digest, payments=False)
                    or not isinstance(presented, str) or not data.get("contracts")
                    or release.outstanding_offers.get(presented) != data["contracts"]):
                raise PlatformConflictError("Terms changed. Request the agreement again.", error_code="offer_changed")
    presentation = require_json_object(data["presentation"])
    if presentation["locale"] != ctx.language.value:
        raise PlatformConflictError("Language changed. Request the agreement again.")
    party = None if data["party"] is None else Party.model_validate(data["party"])
    if joining != (party is None) or not confirmation.confirms(party):
        raise PlatformAccessDeniedError("Explicit age, agreement and authority confirmation required")
    return record


async def accept_offer(
    record: LegalRecord, confirmation: Confirmation, *, purpose: Literal["accepted", "joined"],
    received_at: Instant,
) -> LegalRecord:
    existing = await LegalRecord.get(f"accepted:{record.record_id}")
    if existing is not None:
        _ = existing.verify_original(record)
        return existing
    if received_at < record.recorded_at or received_at >= record.recorded_at + OFFER_LIFETIME:
        raise PlatformConflictError("Offer expired", error_code="offer_changed")
    await PendingProposal.archive(record)
    ctx = require_context()
    session = await AuthSession.get(ctx.session_id) if ctx.session_id else None
    provider = AuthProvider(session.provider).value if session and session.user_id == record.actor_id else None
    return await LegalRecord.append(
        record_id=f"accepted:{record.record_id}", actor_id=record.actor_id, subject_id=record.subject_id,
        purpose=purpose, host=record.host, data={
            "confirmation": confirmation.model_dump(mode="json"), "received_at": format_instant(received_at),
            "channel": ctx.channel, "trace_id": ctx.trace_id, "provider": provider,
            "session": legal_session(ctx.user),
        },
    )


async def personal_archive(user: User, *, limit: int, offset: int) -> list[JsonObject]:
    _ = legal_session(user)
    records = await LegalRecord.receipts_by_recorded_at_desc(
        user.user_id, resolve_brand_domain(require_context().host), limit=limit, offset=offset,
    )
    return [await export_receipt(record) for record in records]


async def export_receipt(record: LegalRecord) -> JsonObject:
    original = await record.original()
    return {
        "record": record.body, "sha256": record.digest,
        "original": original.body, "original_sha256": original.digest,
    }
