from __future__ import annotations

from collections.abc import Iterable, Iterator

from ..core import FileCtx, Finding, Rule, is_gpu_kernel, range_args, stmt_nodes
from ..expr import BinOp, Call, Name, Node, Sub, unparse, walk
from ..parser import Stmt

LINE = 8
PURE = {"abs", "min", "max", "sqrt", "log", "exp", "isfinite", "isnan", "Float64", "Float32", "Int"}


def _has(n: Node, name: str) -> bool:
    return any(isinstance(x, Name) and x.id == name for x in walk(n))


def _terms(n: Node) -> Iterator[Node]:
    if isinstance(n, BinOp) and n.op in ("+", "-"):
        yield from _terms(n.left)
        yield from _terms(n.right)
    else:
        yield n


def _stride(index: Node, inner: str, outer: str) -> Node | None:
    """The row length K when the index is exactly `(inner ...) * K + outer`, else None. Any further term could reach a
    neighbouring column, where the order of the loops matters."""
    terms = list(_terms(index))
    if len(terms) != 2 or not isinstance(index, BinOp) or index.op != "+":
        return None
    prod, unit = terms if isinstance(terms[1], Name) else terms[::-1]
    if not isinstance(unit, Name) or unit.id != outer or not isinstance(prod, BinOp) or prod.op != "*":
        return None
    row = prod.right if _has(prod.left, inner) else prod.left
    return row if _has(prod, inner) and not _has(prod, outer) and not _has(row, inner) else None


class ColumnWalk(Rule):
    """One column of a row-major buffer is processed at a time with running totals kept in scalars, so every
    step of the inner loop lands on another cache line. Making the row loop the outer one, with one total per
    column in an array, reads memory in order and gives the same bits, because each column still sees its rows
    in the same order. Loops with calls, early exits, deeper loops or any other index pattern are skipped, as
    are rows of 8 or fewer values."""

    id = "MA156"
    name = "column-walk-running-total"
    severity = "medium"
    confidence = "medium"
    bad = (
        "for j in range(n):\n    var s = 0.0\n    for i in range(rows):\n"
        "        s += x[i * n + j]\n        y[i * n + j] = s"
    )
    good = "for i in range(rows):\n    for j in range(n):\n        s[j] += x[i * n + j]\n        y[i * n + j] = s[j]"
    why = "13,626 rows on a Xeon E5-2697 v4: 3x faster at 693 columns, 8-12x at 64-256, 1.5x at 16"

    def check(self, ctx: FileCtx) -> Iterable[Finding]:
        for o in ctx.mod.walk():
            if o.kind != "for" or o.comptime or not o.loop or len(o.loop[0]) != 1:
                continue
            inner = [s for s in o.body if s.kind == "for"]
            if len(inner) != 1 or any(s.kind != "var" and s is not inner[0] for s in o.body):
                continue
            i = inner[0]
            state = {v for s in o.body if s.kind == "var" and s.decl for v in s.decl[0]}
            if not state or i.comptime or not i.loop or len(i.loop[0]) != 1 or is_gpu_kernel(o.func()):
                continue
            a, b = o.loop[0][0], i.loop[0][0]
            outer_args, inner_args = range_args(o.loop[1]), range_args(i.loop[1])
            if not outer_args or not inner_args or any(_has(x, a) for x in inner_args):
                continue
            row = self._row(ctx, i, a, b)
            if row is None or not self._carries(i, state):
                continue
            names = ", ".join(sorted(state))
            yield self.finding(
                ctx, o, f"walks column `{a}` of a row-major buffer (stride `{unparse(row)}`) with running {names}",
                f"loop over `{b}` outside and `{a}` inside, with {names} as arrays of one value per `{a}` (same bits)",
            )  # fmt: skip

    @staticmethod
    def _row(ctx: FileCtx, i: Stmt, a: str, b: str) -> Node | None:
        row: Node | None = None
        seen = 0
        for s in i.walk():
            if s.kind not in ("var", "assign", "augassign", "if", "elif", "else"):
                return None
            target = s.assign[0][0] if s.kind == "assign" and s.assign else s.aug[0] if s.aug else None
            if s.kind == "assign" and s.assign and len(s.assign[0]) != 1:
                return None
            for e in stmt_nodes(s):
                for x in walk(e):
                    if isinstance(x, Call) and not (isinstance(x.func, Name) and x.func.id in PURE):
                        return None
                    if not isinstance(x, Sub):
                        continue
                    at = [*x.index, *(v for _, v in x.kw)]
                    if len(at) != 1:
                        return None
                    if not _has(at[0], a) or not _has(at[0], b):
                        if x is target and (_has(at[0], b) or not _has(at[0], a)):
                            return None
                        continue
                    k = _stride(at[0], b, a)
                    if k is None or (row is not None and unparse(k) != unparse(row)):
                        return None
                    row = k
                    seen += 1
        size = ctx.comptime_int(row, i.func()) if row is not None else None
        return row if seen and (size is None or size > LINE) else None

    @staticmethod
    def _carries(i: Stmt, state: set[str]) -> bool:
        return any(
            s.kind == "augassign" and s.aug and isinstance(s.aug[0], Name) and s.aug[0].id in state for s in i.walk()
        )
