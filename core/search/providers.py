"""Platform search accounts. The internal index has no external balance."""

from typing import Literal

COMPANY_SEARCH_METADATA_KEY = "search_providers"

type ExternalSearchProvider = Literal["tinyfish", "linkup", "serper", "tavily"]

SEARCH_ACCOUNTS: dict[ExternalSearchProvider, str] = {
    "tinyfish": "TinyFish",
    "linkup": "Linkup",
    "serper": "Serper",
    "tavily": "Tavily",
}
