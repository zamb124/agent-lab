"""Preserve call attribution, never raw arguments, when rebuilding the Router map."""

import ast

from scripts.testing.router_inventory import collect


def test_signed_requests_public_context_and_partial_calls() -> None:
    source = """
from core.ai.inference import invoke as execute
from core.identity.embed_sessions import issue_public_embed_session as issue
from functools import partial as bind

class Demo:
    async def open(self):
        session = await issue(visitor)
        async def submit():
            await runtime.client_from_call_config(cfg).stream(messages, flow_turn=turn)
            await client.edit(ImageGenSpec(prompt="private"), turn=turn)
            await execute("embeddings", text)
            return bind(execute, "balance", {"model": "private"}, purpose="balance")
        return submit()
"""
    sites = list(collect("example.py", ast.parse(source)))
    assert [s.caller for s in sites] == ["Demo.open", *(["Demo.open.submit"] * 5)]
    assert [(s.stage, s.operation, s.context) for s in sites] == [
        ("session", "issue_public_embed_session", "public_embed"),
        ("request", "stream", "flow_turn"),
        ("selection", "client_from_call_config", ""),
        ("request", "edit", "turn"),
        ("intent", "embeddings", "execute"),
        ("intent", "balance", "balance"),
    ]
    assert "private" not in repr(sites)


def test_no_false_chat_for_http_or_foreign_invoke() -> None:
    source = """
import core.ai.inference as gateway
http.stream("GET", url)
other.invoke("balance")
gateway.invoke(method, body, purpose="unrecognized")
llm.chat(prompt, flow_turn=None)
"""
    assert [(s.operation, s.context) for s in collect("example.py", ast.parse(source))] == [
        ("dynamic", "dynamic"), ("chat", "missing"),
    ]
