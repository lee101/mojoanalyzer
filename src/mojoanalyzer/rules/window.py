from __future__ import annotations

from collections.abc import Iterable

from ..core import FileCtx, Finding, Rule, range_args, stmt_nodes
from ..expr import Attr, BinOp, Call, Name, Node, Num, Sub, unparse, walk
from ..parser import Stmt

SHORT = 8


def _names(n: Node | None) -> set[str]:
    return set() if n is None else {x.id for x in walk(n) if isinstance(x, Name)}


def _lower(n: Node) -> Node:
    """`max(t - n, 0)` clamps a window start; look through it."""
    if isinstance(n, Call) and isinstance(n.func, Name) and n.func.id == "max":
        return next((a for a in n.args if isinstance(a, BinOp)), n)
    return n


def _width(lo: Node, hi: Node) -> tuple[str, Node] | None:
    """`(t, n)` for a range that ends at `t` (or `t + 1`) and starts `n` before it."""
    end = hi.left if isinstance(hi, BinOp) and hi.op == "+" and isinstance(hi.right, Num) else hi
    lo = _lower(lo)
    while isinstance(lo, BinOp) and lo.op == "+" and isinstance(lo.right, Num):
        lo = lo.left
    if isinstance(end, Name) and isinstance(lo, BinOp) and lo.op == "-":
        if isinstance(lo.left, Name) and lo.left.id == end.id and end.id not in _names(lo.right):
            return end.id, lo.right
    return None


def _moving(loops: list[Stmt]) -> set[str]:
    """Loop variables plus the locals computed from them inside those loops."""
    out = {v for o in loops if o.loop for v in o.loop[0]}
    for s in loops[-1].walk():
        if s.kind == "var" and s.decl and _names(s.decl[2]) & out:
            out.update(s.decl[0])
    return out


class RollingWindowRecomputed(Rule):
    """A sum over the last `n` elements is recomputed at every step: `n` reads per step where a running sum
    (add the new element, drop the old one) or a prefix-sum array needs one or two. Windows known to be 8 or shorter
    are skipped."""

    id = "MA155"
    name = "rolling-window-recomputed"
    severity = "medium"
    confidence = "medium"
    risk = "fp"
    bad = (
        "for t in range(n, T):\n    var s = 0.0\n    for q in range(t - n + 1, t + 1):\n"
        "        s += x[q]\n    out[t] = s"
    )
    good = "for t in range(T):\n    s += x[t]\n    if t >= n:\n        s -= x[t - n]\n    out[t] = s"
    why = "a 168-hour volume sum inside a per-trade feature took 25% of a training run"

    def check(self, ctx: FileCtx) -> Iterable[Finding]:
        for lp in ctx.mod.walk():
            if lp.kind != "for" or lp.comptime or not lp.loop:
                continue
            args = range_args(lp.loop[1])
            fn = lp.func()
            if not args or len(args) != 2 or fn is None or not fn.fn:
                continue
            hit = _width(args[0], args[1])
            if hit is None:
                continue
            t, n = hit
            size = ctx.comptime_int(n, fn)
            if size is not None and size <= SHORT:
                continue
            if not self._advances(ctx, lp, fn, t, n) or not self._sums(lp, lp.loop[0]):
                continue
            yield self.finding(
                ctx, lp, f"sum over the last `{unparse(n)}` elements is recomputed for every `{t}`",
                "keep a running sum (add the new element, subtract the one leaving) or build prefix sums once",
            )  # fmt: skip

    @staticmethod
    def _advances(ctx: FileCtx, lp: Stmt, fn: Stmt, t: str, n: Node) -> bool:
        if any(o.loop and t in o.loop[0] for o in lp.enclosing_loops()):
            return True
        if fn.fn is None or t not in (ps := [p.name for p in fn.fn.params]):
            return False
        at = ps.index(t)
        for st in ctx.mod.walk():
            loops = st.enclosing_loops()
            if not loops:
                continue
            calls = [x for e in stmt_nodes(st) for x in walk(e) if isinstance(x, Call)]
            for x in calls:
                f = x.func.obj if isinstance(x.func, Sub) else x.func
                if (f.attr if isinstance(f, Attr) else f.id if isinstance(f, Name) else "") != fn.fn.name:
                    continue
                skip = 1 if isinstance(f, Attr) and ps[0] == "self" else 0

                def arg(name: str, k: int, x: Call = x) -> Node | None:
                    return x.args[k] if 0 <= k < len(x.args) else next((v for q, v in x.kw if q == name), None)

                if isinstance(n, Name) and n.id in ps:
                    size = ctx.comptime_int(arg(n.id, ps.index(n.id) - skip), st.func())
                    if size is not None and size <= SHORT:
                        continue
                if _names(arg(t, at - skip)) & _moving(loops):
                    return True
        return False

    @staticmethod
    def _sums(lp: Stmt, idx: list[str]) -> bool:
        adds = 0
        carried = {s.decl[0][0] for s in lp.walk() if s.decl and s.decl[0] and set(idx) & _names(s.decl[2])}
        for s in lp.walk():
            if s is lp or s.kind in ("var", "if"):
                continue
            if s.kind != "augassign" or not s.aug or s.aug[1] != "+=" or not isinstance(s.aug[0], Name):
                return False
            rhs = s.aug[2]
            reads_window = any(isinstance(x, Sub) and set(idx) & _names(x) for x in walk(rhs)) if rhs else False
            if not reads_window and not carried & _names(rhs):
                return False
            adds += 1
        return adds > 0
