"""The gate sees nested reads and recipes regardless of declaration order."""

import ast

from scripts.gates.backend.dependency_injection import DiBoundaryVisitor


def test_di_reads_and_recipe_arguments_in_one_pass() -> None:
    source = """
registry.recipe(early)
def early(di: AppDi):
    return di.client.name

@recipe
async def direct(*, di: AppDi):
    return await di.service.fetch()

def late(di: AppDi, /):
    return di.store

recipe(late)
def regular(di: AppDi):
    return other.ignored, di.value
"""
    visitor = DiBoundaryVisitor("apps/example/di.py", frozenset({"AppDi"}))
    visitor.visit(ast.parse(source))
    assert visitor.reads == {"client", "service", "store", "value"}
    assert not visitor.violations
    assert sorted(item.detail.split(":")[0] for item in visitor.recipe_violations()) == [
        "@recipe direct(di)", "@recipe early(di)", "@recipe late(di)",
    ]
