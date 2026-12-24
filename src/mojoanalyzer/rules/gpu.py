from __future__ import annotations

import itertools
import re
from collections.abc import Iterable, Iterator
from dataclasses import dataclass, field

from ..core import FileCtx, Finding, Rule, elem_type, is_gpu_kernel, range_args, range_unit_step, stmt_nodes
from ..expr import Attr, BinOp, Call, Name, Node, Sub, unparse, walk
from ..gpus import Gpu
from ..parser import Stmt


def _ctx_call(s: Stmt) -> tuple[str, str] | None:
    e = s.expr if s.kind == "expr" else None
    if not isinstance(e, Call):
        return None
    f = e.func.obj if isinstance(e.func, Sub) else e.func
    if isinstance(f, Attr):
        return unparse(f.obj), f.attr
    return None


class RedundantSync(Rule):
    """`ctx.synchronize()` immediately followed by another `ctx.enqueue_*` on the same context: the stream is
    in-order and the host does nothing in between, so the sync only adds a host round-trip."""

    id = "MA117"
    name = "redundant-gpu-sync"
    severity = "low"
    bad = "ctx.enqueue_copy(dev, host)\nctx.synchronize()\nctx.enqueue_function[k](dev, grid_dim=g, block_dim=b)"
    good = "ctx.enqueue_copy(dev, host)\nctx.enqueue_function[k](dev, grid_dim=g, block_dim=b)"

    def check(self, ctx: FileCtx) -> Iterable[Finding]:
        for blk in [ctx.mod.body, *(s.body for s in ctx.mod.walk() if s.body)]:
            for a, b in itertools.pairwise(blk):
                ca, cb = _ctx_call(a), _ctx_call(b)
                if ca is None or cb is None or ca[1] != "synchronize" or ca[0] != cb[0]:
                    continue
                if not cb[1].startswith("enqueue_"):
                    continue
                yield self.finding(
                    ctx, a, f"`{ca[0]}.synchronize()` directly before `{ca[0]}.{cb[1]}` on the same stream",
                    "drop it; sync once before the host reads results",
                )  # fmt: skip


LANE = "<lane>"
CASTS = ("Int", "Int32", "Int64", "UInt", "UInt32", "UInt64")
MAX_STRIDE = 1 << 16
SIZES = {"Float16": 2, "BFloat16": 2, "Float32": 4, "Float64": 8, "Bool": 1, "Int": 8, "UInt": 8, "Byte": 1}
NOT_POINTERS = ("SIMD", "InlineArray", "List", "StaticTuple", "Tuple", "Dict", "String", "Span")


@dataclass(slots=True)
class Lin:
    """`const + sum(coef * var)`. A None coefficient is a stride with no known value."""

    const: int = 0
    coef: dict[str, int | None] = field(default_factory=dict)


@dataclass(slots=True)
class Load:
    at: Node
    base: str
    lin: Lin
    width: int
    size: int
    trips: dict[str, tuple[int | None, str]]


def _add(a: Lin, b: Lin, sign: int) -> Lin:
    coef = dict(a.coef)
    for k, v in b.coef.items():
        old = coef.get(k, 0)
        coef[k] = None if v is None or old is None else old + sign * v
    return Lin(a.const + sign * b.const, coef)


def _elem_size(t: str | None) -> int | None:
    e = elem_type(t.replace(" ", "")) if t else None
    if e is None:
        return None
    e = re.sub(r"^(?:Scalar|SIMD)\[DType\.(\w+)(?:,1)?\]$", lambda m: m.group(1).capitalize(), e)
    e = {"Bfloat16": "BFloat16", "Uint8": "Byte"}.get(e, e)
    m = re.match(r"^U?[Ii]nt(8|16|32|64)$", e)
    return int(m.group(1)) // 8 if m else SIZES.get(e)


class _Kernel:
    """Global-memory loads in one kernel, with each index as a linear form in the x lane and the loop variables."""

    def __init__(self, ctx: FileCtx, fn: Stmt) -> None:
        self.ctx, self.fn = ctx, fn
        self.types = ctx.env(fn)
        self.local: set[str] = set()
        self.loads: list[Load] = []
        self._trips: dict[str, tuple[int | None, str]] = {}
        self._block(fn.body, {}, {})

    def _const(self, e: Node) -> int | None:
        if isinstance(e, BinOp) and e.op in ("+", "-", "*", "//"):
            a, b = self._const(e.left), self._const(e.right)
            if a is None or b is None or (e.op == "//" and b == 0):
                return None
            return a + b if e.op == "+" else a - b if e.op == "-" else a * b if e.op == "*" else a // b
        if isinstance(e, Call) and isinstance(e.func, Sub) and unparse(e.func.obj) == "get_defined_int":
            return self._const(e.func.index[1]) if len(e.func.index) == 2 else None
        scope: Stmt | None = self.fn
        while scope is not None:
            if (v := self.ctx.comptime_int(e, scope)) is not None:
                return v
            scope = scope.func()
        top = self.ctx.module_comptime.get(e.id) if isinstance(e, Name) and e.id not in self.types else None
        return self._const(top) if top is not None and not isinstance(top, Name) else None

    def lin(self, e: Node, env: dict[str, Lin | None]) -> Lin | None:
        if isinstance(e, Name) and e.id in env:
            return env[e.id]
        if (v := self._const(e)) is not None:
            return Lin(v)
        if isinstance(e, Attr) and isinstance(e.obj, Name):
            if e.obj.id in ("thread_idx", "global_idx") and e.attr == "x":
                return Lin(0, {LANE: 1})
            return Lin(0, {unparse(e): 1})
        if isinstance(e, Name):
            return Lin(0, {e.id: 1})
        if isinstance(e, Call) and isinstance(e.func, Name) and e.func.id in CASTS and len(e.args) == 1:
            return self.lin(e.args[0], env)
        if isinstance(e, BinOp) and e.op in ("+", "-", "*"):
            a, b = self.lin(e.left, env), self.lin(e.right, env)
            if a is None or b is None:
                return None
            if e.op != "*":
                return _add(a, b, 1 if e.op == "+" else -1)
            if not a.coef:
                a, b = b, a
            if not b.coef:
                k = b.const
                return Lin(a.const * k, {n: None if c is None else c * k for n, c in a.coef.items()})
            if LANE in b.coef:
                a, b = b, a
            if LANE in b.coef or any(self._loop(n) for n in b.coef):
                return None
            if LANE in a.coef or any(self._loop(n) for n in a.coef):
                return Lin(0, dict.fromkeys(a.coef))
        return None if self._moves(e, env) else Lin(0, {unparse(e): 1})

    def _loop(self, name: str) -> bool:
        return name in self._trips

    def _moves(self, e: Node, env: dict[str, Lin | None]) -> bool:
        for n in walk(e):
            if isinstance(n, Name):
                if n.id in ("thread_idx", "global_idx") or self._loop(n.id):
                    return True
                if n.id in env and ((v := env[n.id]) is None or LANE in v.coef or any(map(self._loop, v.coef))):
                    return True
        return False

    def _block(self, body: list[Stmt], env: dict[str, Lin | None], trips: dict[str, tuple[int | None, str]]) -> None:
        for s in body:
            if s.fn:
                continue
            self._trips = trips
            stored = [s.aug[0]] if s.aug else s.assign[0] if s.assign else []
            for rhs in stmt_nodes(s):
                if not any(rhs is t for t in stored):
                    self._collect(rhs, env, trips)
            if s.body:
                inner, deeper = dict(env), dict(trips)
                if s.loop:
                    args = range_args(s.loop[1])
                    for name in s.loop[0]:
                        inner.pop(name, None)
                        deeper.pop(name, None)
                    if args and len(s.loop[0]) == 1 and range_unit_step(s.loop[1]):
                        end = args[0] if len(args) == 1 else args[1]
                        lo = 0 if len(args) == 1 else self._const(args[0])
                        hi = self._const(end)
                        deeper[s.loop[0][0]] = (
                            hi - lo if hi is not None and lo is not None else None,
                            unparse(_uncast(end)) if lo is not None else f"{unparse(args[0])}..{unparse(end)}",
                        )
                    else:
                        inner.update(dict.fromkeys(s.loop[0]))
                changed = {n for x in s.walk() if x is not s for n in _targets(x) if n in env}
                inner.update(dict.fromkeys(changed))
                self._block(s.body, inner, deeper)
                env.update(dict.fromkeys(changed))
                self._trips = trips
            for name in _targets(s):
                env[name] = None
            if s.decl and len(s.decl[0]) == 1 and s.decl[2] is not None:
                value = s.decl[2]
                if any(
                    isinstance(n, Name) and n.id in ("stack_allocation", "unsafe_stack_allocation") for n in walk(value)
                ):
                    self.local.add(s.decl[0][0])
                env[s.decl[0][0]] = self.lin(value, env)

    def _collect(self, rhs: Node | None, env: dict[str, Lin | None], trips: dict[str, tuple[int | None, str]]) -> None:
        for n in walk(rhs):
            width, obj, index = 1, None, None
            if isinstance(n, Sub) and isinstance(n.obj, Name):
                args = n.index or [v for k, v in n.kw if k == "unsafe_offset"]
                if len(args) == 1:
                    obj, index = n.obj, args[0]
            elif isinstance(n, Call) and len(n.args) == 1:
                f = n.func
                if isinstance(f, Sub):
                    if f.index or any(k != "width" for k, _ in f.kw):
                        continue
                    w = self._const(f.kw[0][1]) if f.kw else 1
                    if not w or w < 1:
                        continue
                    width, f = w, f.obj
                if isinstance(f, Attr) and f.attr in ("load", "unsafe_load") and isinstance(f.obj, Name):
                    obj, index = f.obj, n.args[0]
            if obj is None or index is None:
                continue
            lin = self.lin(index, env)
            base = env.get(obj.id, Lin(0, {obj.id: 1}))
            if lin is None or base is None:
                continue
            total = _add(base, lin, 1)
            t = self.ctx.type_of(Name(obj.tok, id=obj.id), self.types)
            roots = {obj.id, *base.coef}
            if roots & self.local or (t or "").replace(" ", "").startswith(NOT_POINTERS):
                continue
            size = next((z for r in roots if (z := _elem_size(self._type(r)))), None)
            self.loads.append(Load(n, _base(total, trips), total, width, size or 4, trips))

    def _type(self, name: str) -> str | None:
        return self.ctx.resolve(self.types.get(name), self.types)


def _uncast(e: Node) -> Node:
    while isinstance(e, Call) and isinstance(e.func, Name) and e.func.id in CASTS and len(e.args) == 1:
        e = e.args[0]
    return e


def _base(lin: Lin, trips: dict[str, tuple[int | None, str]]) -> str:
    return " + ".join(sorted(f"{c}*{n}" for n, c in lin.coef.items() if n != LANE and n not in trips))


def _targets(s: Stmt) -> Iterator[str]:
    if s.decl:
        yield from s.decl[0]
    targets = s.assign[0] if s.assign else [s.aug[0]] if s.aug else []
    for t in targets:
        if isinstance(t, Name):
            yield t.id


def fetches(gpu: Gpu, stride: int, parts: set[tuple[int, int]], size: int) -> tuple[int, int]:
    """(aligned blocks one lane group fetches, fewest blocks that could hold the same bytes)."""
    seen: set[int] = set()
    used: set[int] = set()
    for lane in range(gpu.lanes):
        for off, width in parts:
            at = lane * stride + off
            used.update(range(at, at + width))
            seen.update(range(at * size // gpu.fetch, ((at + width) * size - 1) // gpu.fetch + 1))
    return len(seen), -(-len(used) * size // gpu.fetch)


def _kernels(ctx: FileCtx) -> Iterator[_Kernel]:
    for fn in ctx.mod.walk():
        if fn.fn and is_gpu_kernel(fn):
            yield _Kernel(ctx, fn)


class LaneStride(Rule):
    """Adjacent x lanes load elements with unused gaps, so the lane group fetches at least twice the memory it uses.
    Counts aligned fetch blocks for the `--gpu` profile (nvidia: 32 lanes, 32 bytes) over all loads that share the
    stride: vector loads that fill whole blocks and structs whose fields are all read are not reported."""

    id = "MA131"
    name = "gpu-lane-stride"
    severity = "medium"
    confidence = "medium"
    risk = "api"
    bad = "var v = p[Int(thread_idx.x) * 8]"
    good = "var v = p[Int(thread_idx.x)]"

    def check(self, ctx: FileCtx) -> Iterable[Finding]:
        for k in _kernels(ctx):
            groups: dict[tuple[str, int, int], list[Load]] = {}
            for ld in k.loads:
                stride = ld.lin.coef.get(LANE)
                walked = any(ld.lin.coef.get(v) != 0 for v in ld.trips if v in ld.lin.coef)
                if stride is None or walked or not 1 < abs(stride) <= MAX_STRIDE:
                    continue
                groups.setdefault((ld.base, stride, ld.size), []).append(ld)
            worst: dict[int, tuple[int, int, list[Load]]] = {}
            for (_, stride, size), loads in groups.items():
                got, need = fetches(ctx.gpu, stride, {(x.lin.const, x.width) for x in loads}, size)
                if got >= 2 * need:
                    worst.setdefault(stride, (got, need, []))[2].append(loads[0])
            for stride, (got, need, at) in worst.items():
                more = f", same in {len(at) - 1} more" if len(at) > 1 else ""
                yield self.finding(
                    ctx,
                    at[0].at,
                    f"{ctx.gpu.lanes} lanes {abs(stride)} elements apart fetch {got} {ctx.gpu.fetch}-byte blocks "
                    f"for {need} blocks of data ({ctx.gpu.name}{more})",
                    "store what adjacent lanes read next to each other",
                )


class GpuUncoalesced(Rule):
    """In a GPU kernel loop, `p[lane * N + i]`: each x lane walks its own row, so every load instruction of the lane
    group touches one block per lane instead of a few shared ones. Store the data transposed (`p[i * N + lane]`) so
    adjacent lanes read adjacent elements. Matters when memory, not arithmetic, limits the kernel. Follows pointer
    offsets such as `row = p + lane * N`. Known row lengths set the severity: medium from 1 KB."""

    id = "MA130"
    name = "gpu-uncoalesced"
    severity = "low"
    confidence = "medium"
    risk = "api"
    bad = "var i = block_idx.x * block_dim.x + thread_idx.x\nfor k in range(K):\n    s += X[i * K + k]"
    good = "for k in range(K):\n    s += X[k * N + i]  # X stored transposed"

    def check(self, ctx: FileCtx) -> Iterable[Finding]:
        for k in _kernels(ctx):
            seen: set[str] = set()
            for ld in k.loads:
                stride = ld.lin.coef.get(LANE, 0)
                unit = [v for v in ld.trips if ld.lin.coef.get(v) == 1]
                if stride == 0 or len(unit) != 1 or ld.base in seen or ld.width != 1:
                    continue
                if stride is not None and abs(stride) * ld.size < 2 * ctx.gpu.fetch:
                    continue
                trips, text = ld.trips[unit[0]]
                row = 0 if trips is None else trips * ld.size
                if trips is not None and row < 256:
                    continue
                seen.add(ld.base)
                yield self.finding(
                    ctx,
                    ld.at,
                    f"`{unparse(ld.at)}`: each x lane walks its own row of {text if trips is None else trips} elements "
                    f"({ctx.gpu.row_walk})",
                    f"if memory-bound, transpose to [{unit[0]} * N + lane] so lanes read neighbours",
                    severity="medium" if row >= 1024 else None,
                    confidence="low" if ".." in text else None,
                )
