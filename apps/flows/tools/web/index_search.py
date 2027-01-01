"""Platform index and web meta-search tools for flows."""

from __future__ import annotations

from typing import Literal

from pydantic import Field

from apps.flows.src.tools.sandbox_tool import sandbox_tool
from core.models import StrictBaseModel
from core.search.models import SearchMode
from core.search.public import PUBLIC_SEARCH_WALL_TIME_SECONDS


class IndexSearchToolArgs(StrictBaseModel):
    query: str = Field(..., min_length=1, max_length=500, description="Search query text.")
    search_index_ids: list[str] = Field(
        ...,
        min_length=1,
        max_length=5,
        description="Platform search_index slugs to search (1-5).",
    )
    limit: int = Field(default=8, ge=1, le=20, description="Max results returned.")


index_search = sandbox_tool(
    name="index_search",
    description="Hybrid search across platform RAG indexes by search_index_id slug",
    tags=["web"],
    timeout_seconds=PUBLIC_SEARCH_WALL_TIME_SECONDS,
    parameters_model=IndexSearchToolArgs,
    effects=["read"],
)


class RunetSearchToolArgs(StrictBaseModel):
    query: str = Field(..., min_length=1, max_length=500, description="Search query text.")
    limit: int = Field(default=8, ge=1, le=20, description="Max results returned.")


runet_search = sandbox_tool(
    name="runet_search",
    description="Hybrid search in the runet platform index",
    tags=["web"],
    timeout_seconds=PUBLIC_SEARCH_WALL_TIME_SECONDS,
    parameters_model=RunetSearchToolArgs,
    effects=["read"],
)


class WebSearchToolArgs(StrictBaseModel):
    query: str = Field(..., min_length=1, max_length=500, description="Search query text.")
    limit: int = Field(default=10, ge=1, le=25, description="Max results returned.")
    providers: list[str] = Field(
        default_factory=lambda: ["auto"],
        max_length=8,
        description="Provider slugs (index, runet, tinyfish, linkup, serper, tavily); 'auto' lets the server pick.",
    )
    provider_strategy: Literal["first_available", "merge"] = Field(
        "merge",
        description=(
            "first_available — first provider that returns results; "
            "merge — fuse ranked results from all providers."
        ),
    )
    language: str = Field(
        default="ru",
        min_length=2,
        max_length=12,
        description="ISO language code for the query, e.g. ru or en.",
    )
    region: str = Field(
        default="ru",
        min_length=2,
        max_length=12,
        description="Region code for provider localization, e.g. ru.",
    )
    mode: SearchMode = Field(
        "research",
        description="Search mode preset controlling depth/crawling (SearchMode).",
    )


web_search = sandbox_tool(
    name="web_search",
    codegen_capability="tools.web_search",
    description=(
        "Поиск в интернете по запросу. Web search across providers (index/runet, TinyFish, Linkup, "
        "Serper/Google, Tavily). Returns normalized, ranked results with per-provider status. "
        "Use provider_strategy='merge' with providers=['auto'] for broad research coverage."
    ),
    tags=["web"],
    timeout_seconds=PUBLIC_SEARCH_WALL_TIME_SECONDS,
    parameters_model=WebSearchToolArgs,
    effects=["read"],
)
