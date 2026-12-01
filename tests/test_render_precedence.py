"""Renderer must re-parse to the same AST (GitHub issue #2)."""

from __future__ import annotations

import pytest

import cypherast

_DIALECTS = tuple(cypherast.dialect_names())

# Input already has the grouping the AST must keep.
_GROUPED = [
    "MATCH (n) WHERE n.a = 1 AND (n.b = 2 OR n.c = 3) RETURN n",
    "MATCH (n) WHERE NOT (n.a = 1 OR n.b = 2) RETURN n",
    "MATCH (n) WHERE n.x IN $ids AND ($t IS NULL OR n.t = $t) RETURN n",
    "RETURN (1 + 2) * 3",
    "RETURN 1 + (2 + 3)",
    "RETURN (2 ^ 3) ^ 4",
    "RETURN 2 ^ 3 ^ 4",
    "RETURN (a OR b) XOR c",
    "RETURN a XOR (b OR c)",
    "RETURN -(1 + 2)",
]

# Flat forms whose AST is the left-associative reading. Render stays flat.
_FLAT = [
    "RETURN true AND false OR NOT true",
    "RETURN 1 + 2 * 3",
    "RETURN 1 + 2 + 3",
]


def _roundtrip(q: str, read: str) -> str:
    tree = cypherast.parse_one(q, read=read)
    out = tree.cypher(dialect=read)
    again = cypherast.parse_one(out, read=read)
    assert again == tree, out
    return out


@pytest.mark.parametrize("read", _DIALECTS)
@pytest.mark.parametrize("q", _GROUPED + _FLAT)
def test_render_reparses_equal(q: str, read: str) -> None:
    _roundtrip(q, read)


def test_issue_2_and_or_keeps_parens() -> None:
    out = _roundtrip(
        "MATCH (n) WHERE n.a = 1 AND (n.b = 2 OR n.c = 3) RETURN n",
        "neo4j25",
    )
    assert "AND (n.b = 2 OR n.c = 3)" in out
    assert "AND n.b = 2 OR" not in out


def test_issue_2_not_or_keeps_parens() -> None:
    out = _roundtrip("MATCH (n) WHERE NOT (n.a = 1 OR n.b = 2) RETURN n", "neo4j25")
    assert "NOT (n.a = 1 OR n.b = 2)" in out


def test_issue_2_optional_param_keeps_parens() -> None:
    out = _roundtrip(
        "MATCH (n) WHERE n.x IN $ids AND ($t IS NULL OR n.t = $t) RETURN n",
        "neo4j25",
    )
    assert "AND ($t IS NULL OR n.t = $t)" in out


def test_mul_over_add_keeps_parens() -> None:
    out = _roundtrip("RETURN (1 + 2) * 3", "opencypher")
    assert "(1 + 2) * 3" in out


def test_flat_and_or_stays_unparenthesized() -> None:
    out = _roundtrip("RETURN true AND false OR NOT true", "opencypher")
    assert out == "RETURN true AND false OR NOT true"
