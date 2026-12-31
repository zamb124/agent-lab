"""One customer declaration and confirmation contract for admission and evidence verification."""

from __future__ import annotations

from typing import Literal

from pydantic import Field, StrictBool, model_validator

from core.models.base import StrictBaseModel

ContractParty = Literal["personal", "self_employed", "entrepreneur", "company"]
_AUTHORITY = Literal["self", "director", "proxy"]


class Party(StrictBaseModel):
    kind: ContractParty
    authority: _AUTHORITY
    inn: str = Field(max_length=12, pattern=r"^[0-9]*$")
    registered_name: str = Field(default="", max_length=180)

    @property
    def business(self) -> bool:
        return self.kind in ("company", "entrepreneur")

    @model_validator(mode="after")
    def check_capacity(self) -> Party:
        name = self.registered_name
        if name != name.strip() or not name.isprintable():
            raise ValueError("Invalid customer name")
        if self.kind == "company":
            valid = self.authority in ("director", "proxy") and len(self.inn) == 10 and len(name) >= 2
        elif self.kind == "entrepreneur":
            valid = self.authority == "self" and len(self.inn) == 12 and len(name) >= 2
        else:
            valid = self.authority == "self" and not self.inn and not name
        if not valid:
            raise ValueError("Invalid party, authority or tax ID")
        return self


class Confirmation(StrictBaseModel):
    offer_id: str = Field(pattern=r"^[0-9a-f]{32}$")
    digest: str = Field(pattern=r"^[0-9a-f]{64}$")
    adult: StrictBool
    accepted: StrictBool
    authorized: StrictBool

    def confirms(self, party: Party | None) -> bool:
        return self.adult and self.accepted and self.authorized == (party is not None and party.kind == "company")
