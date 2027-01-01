"""Действия wiki для Sandbox и Flows."""

from __future__ import annotations

from typing import Annotated, Self

from pydantic import Field, model_validator
from pydantic.json_schema import SkipJsonSchema

from core.capabilities.domain import AccessTarget, CapabilityDomain
from core.clients.wiki_client import WikiClient
from core.clients.wiki_models import (
    WikiBacklinksArgs,
    WikiCommentIdArgs,
    WikiCompanyVisibleArgs,
    WikiCreateCommentArgs,
    WikiCreatePageArgs,
    WikiEmptyArgs,
    WikiImportMarkdownArgs,
    WikiListRevisionsArgs,
    WikiMarkdown,
    WikiMarkdownResponse,
    WikiMoveNamespaceArgs,
    WikiMovePageArgs,
    WikiPageAccess,
    WikiPageIdArgs,
    WikiParseMarkdownArgs,
    WikiRemoveMemberArgs,
    WikiResolveCommentArgs,
    WikiRevisionIdArgs,
    WikiRotatePublicLinkArgs,
    WikiSearchArgs,
    WikiSearchResults,
    WikiSetMemberArgs,
    WikiTree,
    WikiTreeArgs,
    WikiUpdateMarkdownArgs,
    WikiUpdatePropertiesArgs,
)
from core.types import JsonObject
from core.utils.time import Instant, format_instant

_ReviewBody = Annotated[WikiMarkdown, Field(min_length=1, max_length=100_000, pattern=r"\S")]


class WikiRootProposal(WikiCreatePageArgs):
    """New top-level Wiki page visible to the whole company. Omit parent_page_id."""

    title: str = Field(min_length=1, max_length=500)
    markdown: _ReviewBody

    parent_page_id: SkipJsonSchema[str | None] = None

    @model_validator(mode="after")
    def company_root(self) -> Self:
        if self.parent_page_id is not None:
            raise ValueError("Only a top-level page can be proposed")
        return self


class WikiEditProposal(WikiUpdateMarkdownArgs, frozen=True):
    """Replace only the page body. Read wiki.get_markdown first and pass its updated_at as expected_updated_at."""

    wiki_page_id: str = Field(min_length=1, max_length=64, pattern=r"^[a-zA-Z0-9_-]+$")
    expected_updated_at: Instant = Field(description="Exact updated_at from wiki.get_markdown.")
    markdown: _ReviewBody = Field(description="Full replacement Markdown.")
    title: SkipJsonSchema[str | None] = None
    create_revision: SkipJsonSchema[bool] = True

    @model_validator(mode="after")
    def preserve_history(self) -> Self:
        if self.title is not None or not self.create_revision:
            raise ValueError("A reviewed edit cannot rename a page or disable history")
        return self


async def _edit_preview(client: WikiClient, args: WikiUpdateMarkdownArgs) -> JsonObject:
    if args.expected_updated_at is None:
        raise ValueError("Read the current Wiki page before editing")
    access = WikiPageAccess.model_validate(await client.get_page(args.wiki_page_id))
    if not access.can_edit:
        raise PermissionError("Wiki page cannot be edited")
    return {
        "subject": access.page.title,
        "body_field": "markdown",
        "wiki_page_id": access.page.wiki_page_id,
        "expected_updated_at": format_instant(args.expected_updated_at),
    }


async def _approved_edit(
    client: WikiClient, args: WikiUpdateMarkdownArgs, action_id: str
) -> JsonObject:
    page = await client.update_markdown(args, request_id=action_id)
    return {"wiki_page_id": page["wiki_page_id"]}


async def _page_preview(_client: WikiClient, args: WikiCreatePageArgs) -> JsonObject:
    return {"subject": f"{args.icon} {args.title}".strip(), "body_field": "markdown"}


async def _approved_create(
    client: WikiClient, args: WikiCreatePageArgs, action_id: str
) -> JsonObject:
    page = await client.create_page(args, request_id=action_id)
    return {"wiki_page_id": page["wiki_page_id"]}


_WIKI_OUTPUT_SCHEMA: JsonObject = {
    "type": "object",
    "description": "Brief JSON from WikiClient (product-level fields, no HTTP envelope).",
}


WIKI = CapabilityDomain[WikiClient](
    "wiki",
    target=AccessTarget("wiki_page_id", WikiPageIdArgs.resolve_page_id),
    tags=["wiki"],
    output=_WIKI_OUTPUT_SCHEMA,
    standard_groups=True,
)

WIKI.declare(
    "list_tree",
    "List wiki page tree",
    "Lists the wiki page tree for the active namespace (summaries only). Use before create/move to find parent_page_id. Returns items[].",
    WikiTreeArgs,
    WikiClient.list_tree,
    response=WikiTree,
    connected=True,
    public_schema=True,
    effects=("read",),
)
WIKI.declare(
    "list_namespaces",
    "List wiki namespaces",
    "Lists company workspace namespaces available in Wiki switcher. Does not create namespaces. Returns items[{name, is_default}].",
    WikiEmptyArgs,
    lambda client, _: client.list_namespaces(),
    effects=("read",),
)
WIKI.declare(
    "get_page",
    "Get wiki page",
    "Gets wiki page metadata and permissions (no body). For content use wiki_get_markdown. Returns page brief + can_edit/can_admin.",
    WikiPageIdArgs,
    WikiClient.get_page,
    response=WikiPageAccess,
    codegen=True,
    connected=True,
    public_schema=True,
    effects=("read",),
)
WIKI.declare(
    "get_markdown",
    "Get wiki page markdown",
    "Чтение страницы Wiki в Markdown. Pass a page id or a link from this workspace (/wiki/p/{id}) as wiki_page_id. Returns wiki_page_id, title, markdown and updated_at from one page snapshot.",
    WikiPageIdArgs,
    WikiClient.get_markdown,
    response=WikiMarkdownResponse,
    codegen=True,
    native=True,
    connected=True,
    public_schema=True,
    effects=("read",),
)
WIKI.declare(
    "create_page",
    "Create wiki page",
    "Creates a wiki page with markdown body in the active namespace. Optional parent_page_id. Returns wiki_page_id and page brief.",
    WikiCreatePageArgs,
    WikiClient.create_page,
    review_payload=WikiRootProposal,
    describe=_page_preview,
    commit=_approved_create,
    effects=("create",),
    confirmation_floor="preview",
)
WIKI.declare(
    "update_markdown",
    "Update wiki page markdown",
    "Replaces wiki page body via markdown (preferred write path). Optional title; create_revision defaults true.",
    WikiUpdateMarkdownArgs,
    WikiClient.update_markdown,
    review_payload=WikiEditProposal,
    describe=_edit_preview,
    commit=_approved_edit,
    effects=("update",),
    confirmation_floor="preview",
)
WIKI.declare(
    "update_properties",
    "Update wiki page properties",
    "Patches wiki page properties: title, icon, cover_url, is_published, is_template, is_full_width. Does not set company_visible — use wiki_set_company_visible.",
    WikiUpdatePropertiesArgs,
    WikiClient.update_properties,
    effects=("update",),
    confirmation_floor="preview",
)
WIKI.declare(
    "move_page",
    "Move wiki page",
    "Moves a wiki page under a new parent (or to root) and optional sibling position.",
    WikiMovePageArgs,
    WikiClient.move_page,
    effects=("update",),
    confirmation_floor="preview",
)
WIKI.declare(
    "move_to_namespace",
    "Move wiki page to namespace",
    "Moves a wiki page subtree into another company workspace namespace. Requires write on the page; target must be a company workspace.",
    WikiMoveNamespaceArgs,
    WikiClient.move_to_namespace,
    tool="wiki_move_page_namespace",
    effects=("update",),
    confirmation_floor="approval",
)
WIKI.declare(
    "delete_page",
    "Delete wiki page",
    "Soft-deletes a wiki page and its subtree (admin). Recover via wiki_restore_page.",
    WikiPageIdArgs,
    WikiClient.delete_page,
    effects=("delete",),
    confirmation_floor="approval",
)
WIKI.declare(
    "list_deleted",
    "List deleted wiki pages",
    "Lists soft-deleted wiki pages in the active namespace.",
    WikiEmptyArgs,
    lambda client, _: client.list_deleted(),
    effects=("read",),
)
WIKI.declare(
    "restore_page",
    "Restore wiki page",
    "Restores a soft-deleted wiki page.",
    WikiPageIdArgs,
    WikiClient.restore_page,
    effects=("update",),
    confirmation_floor="preview",
)
WIKI.declare(
    "import_markdown",
    "Import markdown into wiki",
    "Imports a markdown file: omit wiki_page_id to create, or pass wiki_page_id to replace. Returns page brief and notices for content that did not map cleanly.",
    WikiImportMarkdownArgs,
    WikiClient.import_markdown,
    effects=("create",),
    confirmation_floor="preview",
)
WIKI.declare(
    "parse_markdown",
    "Parse wiki markdown",
    "Validates markdown without writing a page. Returns notices about dialect gaps; does not return full ProseMirror document.",
    WikiParseMarkdownArgs,
    WikiClient.parse_markdown,
)
WIKI.declare(
    "list_revisions",
    "List wiki revisions",
    "Lists revision summaries for a wiki page (no bodies).",
    WikiListRevisionsArgs,
    WikiClient.list_revisions,
    effects=("read",),
)
WIKI.declare(
    "get_revision",
    "Get wiki revision",
    "Gets one revision including text_markdown (no ProseMirror dump).",
    WikiRevisionIdArgs,
    WikiClient.get_revision,
    effects=("read",),
)
WIKI.declare(
    "restore_revision",
    "Restore wiki revision",
    "Restores a wiki page to a revision. Current content is saved as a new revision first.",
    WikiRevisionIdArgs,
    WikiClient.restore_revision,
    effects=("update",),
    confirmation_floor="preview",
)
WIKI.declare(
    "list_comments",
    "List wiki comments",
    "Lists comments on a wiki page.",
    WikiPageIdArgs,
    WikiClient.list_comments,
    effects=("read",),
)
WIKI.declare(
    "create_comment",
    "Create wiki comment",
    "Creates a comment on a wiki page (view access is enough).",
    WikiCreateCommentArgs,
    WikiClient.create_comment,
    effects=("create",),
    confirmation_floor="preview",
)
WIKI.declare(
    "resolve_comment",
    "Resolve wiki comment",
    "Resolves or unresolves a wiki comment.",
    WikiResolveCommentArgs,
    WikiClient.resolve_comment,
    effects=("update",),
    confirmation_floor="preview",
)
WIKI.declare(
    "delete_comment",
    "Delete wiki comment",
    "Deletes a wiki comment.",
    WikiCommentIdArgs,
    WikiClient.delete_comment,
    effects=("delete",),
    confirmation_floor="approval",
)
WIKI.declare(
    "get_access",
    "Get wiki page access",
    "Gets page access: company_visible, members, inherited_from_page_id, public link flags (no raw public URL).",
    WikiPageIdArgs,
    WikiClient.get_access,
    effects=("read",),
)
WIKI.declare(
    "set_company_visible",
    "Set wiki page company visibility",
    "Switches a page between company-wide and members-only access (admin). Members can only be added while company_visible=false; setting it back to true clears all explicit members.",
    WikiCompanyVisibleArgs,
    WikiClient.set_company_visible,
    effects=("update",),
    confirmation_floor="approval",
)
WIKI.declare(
    "set_member",
    "Set wiki page member",
    "Adds or updates a page member's relation (admin). Requires company_visible=false (see wiki_set_company_visible). Resolve user_id via team-directory first.",
    WikiSetMemberArgs,
    WikiClient.set_member,
    effects=("update",),
    confirmation_floor="approval",
)
WIKI.declare(
    "remove_member",
    "Remove wiki page member",
    "Removes a page member (admin). The page stays members-only until you call wiki_set_company_visible.",
    WikiRemoveMemberArgs,
    WikiClient.remove_member,
    effects=("update",),
    confirmation_floor="approval",
)
WIKI.declare(
    "rotate_public_link",
    "Rotate wiki public link",
    "Enables/rotates or disables the public site link for a page (admin). Raw url is returned only once when enabled=true. Page must be published for public access.",
    WikiRotatePublicLinkArgs,
    WikiClient.rotate_public_link,
    effects=("update",),
    confirmation_floor="approval",
)
WIKI.declare(
    "search",
    "Search wiki pages",
    "Searches wiki pages (auto/semantic/lexical). ACL-aware. Prefer mode=auto. Returns items with snippet and channel.",
    WikiSearchArgs,
    WikiClient.search,
    response=WikiSearchResults,
    connected=True,
    public_schema=True,
    effects=("read",),)
WIKI.declare(
    "list_backlinks",
    "List wiki backlinks",
    "Lists wiki pages that link to a platform entity (wiki_page/networkle_entity/file/work_item/sync_message/url). Cross-namespace, ACL-filtered.",
    WikiBacklinksArgs,
    WikiClient.list_backlinks,
    effects=("read",),
)
