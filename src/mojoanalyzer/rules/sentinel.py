from __future__ import annotations

from collections.abc import Iterable, Iterator

from ..core import FileCtx, Finding, Rule, stmt_nodes
from ..expr import Attr, BinOp, Call, Name, Node, Num, Sub, Unary, unparse, walk
from ..parser import Stmt

ORDER = ("<", "<=")
FLIP = (">", ">=")
COMPARE = ("<", "<=", ">", ">=", "==", "!=")


def _key(n: Node | None) -> str | None:
    if not isinstance(n, Sub):
        return None
    o = n.obj
    return o.attr if isinstance(o, Attr) else o.id if isinstance(o, Name) else None


def _is_minus_one(n: Node | None) -> bool:
    if isinstance(n, Call) and len(n.args) == 1:
        n = n.args[0]
    return isinstance(n, Unary) and n.op == "-" and isinstance(n.operand, Num) and n.operand.text in ("1", "1.0")


def _low_literal(n: Node | None) -> bool:
    if isinstance(n, Call) and len(n.args) == 1:
        n = n.args[0]
    return _is_minus_one(n) or (isinstance(n, Num) and n.text in ("0", "0.0"))


def _compares(fn: Stmt) -> Iterator[tuple[Stmt, BinOp]]:
    for s in fn.walk():
        for n in stmt_nodes(s):
            for x in walk(n):
                if isinstance(x, BinOp) and x.op in COMPARE:
                    yield s, x


class SentinelAsValue(Rule):
    """An array holds -1 as "missing" (the file stores or tests -1), but this function only checks an upper bound:
    -1 passes `x <= limit` and is then used as a real rate, price or size. Test the lower bound as well."""

    id = "MA216"
    name = "sentinel-as-value"
    severity = "high"
    confidence = "medium"
    why = (
        "a borrow rate of -1 (not borrowable) passed `apr <= limit` and paid the short "
        "100% a year; a backtest gained 4 Sharpe"
    )
    bad = "apr[j] = -1.0\n...\nif apr[j] <= limit:\n    pnl -= w[j] * apr[j]"
    good = "if apr[j] >= 0.0 and apr[j] <= limit:\n    pnl -= w[j] * apr[j]"

    def check(self, ctx: FileCtx) -> Iterable[Finding]:
        fns = [s for s in ctx.defs() if s.fn]
        marked: set[str] = set()
        for s in ctx.mod.walk():
            a = s.assign
            if a and _is_minus_one(a[1]):
                marked |= {k for t in a[0] if (k := _key(t))}
        for fn in fns:
            for _, c in _compares(fn):
                if c.op in ("==", "!="):
                    marked |= {
                        k for x, y in ((c.left, c.right), (c.right, c.left)) if _is_minus_one(y) and (k := _key(x))
                    }
        if not marked:
            return
        for fn in fns:
            alias = {
                s.decl[0][0]: k
                for s in fn.walk()
                if s.decl and len(s.decl[0]) == 1 and (k := _key(s.decl[2])) in marked
            }

            def key(n: Node | None, alias: dict[str, str] = alias) -> str | None:
                k = alias.get(n.id) if isinstance(n, Name) else _key(n)
                return k if k in marked else None

            cmps = list(_compares(fn))
            guarded = {
                k
                for _, c in cmps
                for x, y in ((c.left, c.right), (c.right, c.left))
                if _low_literal(y) and (k := key(x))
            }
            for s, c in cmps:
                x = c.left if c.op in ORDER else c.right if c.op in FLIP else None
                k = key(x)
                if x is None or k is None or k in guarded or s.kind not in ("if", "elif"):
                    continue
                if any(
                    isinstance(b, BinOp) and b.op == "*" and key(q) == k
                    for t in s.walk()
                    for n in stmt_nodes(t)
                    for b in walk(n)
                    if isinstance(b, BinOp)
                    for q in (b.left, b.right)
                ):
                    t = unparse(x)
                    yield self.finding(
                        ctx,
                        c,
                        f"`{t}` can be -1 (missing) and passes this upper-bound test",
                        f"also require `{t} >= 0`",
                    )
