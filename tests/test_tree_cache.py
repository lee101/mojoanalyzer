from __future__ import annotations

from mojoanalyzer.parser import Stmt, parse

SRC = "def f(n: Int):\n    for i in range(n):\n        while n:\n            print(i)\n"


def test_a_bodyless_copy_does_not_change_the_original() -> None:
    loop = next(s for s in parse(SRC).walk() if s.kind == "for")
    copy = Stmt(loop.kind, loop.toks, loop.line, loop.col)
    copy._cache = loop._cache
    assert list(copy.walk()) == []
    assert copy.func() is None
    assert copy.enclosing_loops() == []
    assert [s.kind for s in loop.walk()] == ["while", "expr"]
    inner = list(loop.walk())[-1]
    assert [s.kind for s in inner.enclosing_loops()] == ["while", "for"]
    assert (fn := loop.func()) is not None and fn.kind == "def"
    assert list(loop.walk()) == list(loop.walk())
