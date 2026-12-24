import json

import pytest

from mojoanalyzer import cli, gpus
from mojoanalyzer.engine import analyze_sources
from mojoanalyzer.gpus import GPUS, detect_gpu, parse_gpu
from mojoanalyzer.rules.gpu import fetches
from mojoanalyzer.server import handle_analyze

LANE = "var x = Int(thread_idx.x)\n"


def hits(code, rule="MA131", gpu="nvidia", head="", arg="Pointer[Float32, MutAnyOrigin]"):
    src = f"{head}def test(p: {arg}, n: Int):\n    " + code.replace("\n", "\n    ") + "\n"
    return [f for f in analyze_sources([("a.mojo", src)], gpu=gpu) if f.rule == rule]


@pytest.mark.parametrize(
    "code",
    [
        LANE + "var tile = x * 8\nvar y = p.unsafe_load(tile)",
        "var y = p.unsafe_load[width=2](4 * Int(global_idx.x))",
        LANE + "var y = p[unsafe_offset=x * 8]",
        LANE + "return p[x * 8]",
        LANE + "var q = p + x * 8\nvar y = q[0]",
        LANE + "var y = p.load(n - x * 8)",
    ],
)
def test_gap_reported(code):
    assert len(hits(code)) == 1


@pytest.mark.parametrize(
    "code",
    [
        LANE + "var y = p.unsafe_load[width=8](x * 8)",
        LANE + "var y = p.unsafe_load[width=8](x * 16)",
        LANE + "var y = p.unsafe_load[width=N](x * 8)",
        LANE + "var t = x * 8\nt = x\nvar y = p.unsafe_load(t)",
        LANE + "var t = x * 8\nif n > 2:\n    t = x\nvar y = p[t]",
        LANE + "var y = p.unsafe_load(Int(block_idx.x) * 64 + x)",
        LANE + "var y = p.unsafe_load(x * 8 % 3)",
        LANE + "var y = p[3 * x] + p[3 * x + 1] * p[3 * x + 2]",
        LANE + "p[x * 8] = 1.0",
        LANE + "var s = stack_allocation[64, Float32]()\nvar y = s[x * 8]",
        LANE + "var s = unsafe_stack_allocation[64, Float32]()\nvar y = s[unsafe_offset=x * 8]",
        LANE + "var v = SIMD[DType.float32, 64](0)\nvar y = v[x * 8]",
        LANE + "var y = p[x * n]",
    ],
)
def test_gap_quiet(code):
    assert not hits(code)


def test_gap_depends_on_the_gpu():
    code = LANE + "var y = p.unsafe_load[width=8](x * 16)"
    assert not hits(code, gpu="nvidia")
    assert "64 lanes" in hits(code, gpu="amd-mi300")[0].message
    assert not hits(code, gpu="64:32")


def test_element_size_counts():
    code = LANE + "var y = p[x * 2]"
    assert hits(code)
    assert hits(LANE + "var y = p[x * 8]", arg="Pointer[UInt8, MutAnyOrigin]")
    assert hits(LANE + "var y = p[x * 2]", arg="Pointer[Scalar[DType.float64], MutAnyOrigin]")


def test_fetches_match_the_sector_model():
    nv = GPUS["nvidia"]
    assert [fetches(nv, s, {(0, 1)}, 4) for s in (1, 2, 4, 8, 16)] == [(4, 4), (8, 4), (16, 4), (32, 4), (32, 4)]
    assert fetches(nv, 3, {(0, 1), (1, 1), (2, 1)}, 4) == (12, 12)


ROW = "for i in range(L):\n    a += p[x * L + i]"


@pytest.mark.parametrize(
    ("head", "want"),
    [
        ("comptime L = 512\n", "medium"),
        ("comptime L = 128\n", "low"),
        ("comptime D = 1024\ncomptime L = D // 2\n", "medium"),
        ('comptime L = get_defined_int["L", 512]()\n', "medium"),
        ("from cfg import L\n", "low"),
    ],
)
def test_row_severity(head, want):
    assert [f.severity for f in hits(LANE + ROW, "MA130", head=head)] == [want]


def test_row_through_pointer_offset_and_closure():
    assert hits(LANE + "var r = p + x * n\nfor i in range(n):\n    a += r[i]", "MA130")
    src = "def launch(p: Pointer[Float32, MutAnyOrigin]):\n    def k() {var p}:\n        var x = Int(thread_idx.x)\n"
    src += "        for i in range(512):\n            a += p[x * 512 + i]\n"
    assert [f.rule for f in analyze_sources([("a.mojo", src)]) if f.rule == "MA130"] == ["MA130"]


@pytest.mark.parametrize(
    "code",
    [
        LANE + "for i in range(512):\n    a += p[i * 256 + x]",
        LANE + "for i in range(16):\n    a += p[x * 16 + i]",
        LANE + "for i in range(512):\n    a += p[i]",
        LANE + "for i in range(0, 512, 4):\n    a += p[x * 512 + i]",
        LANE + "for i in range(512):\n    a += p[x * i]",
    ],
)
def test_row_quiet(code):
    assert not hits(code, "MA130")


def test_row_with_unknown_start_is_low_confidence():
    found = hits(LANE + "for i in range(t, n):\n    a += p[x * n + i]", "MA130")
    assert [f.confidence for f in found] == ["low"]


def test_same_gap_in_two_buffers_is_one_finding():
    found = hits(LANE + "var q = other + 4\nvar y = p[x * 16] + q[x * 16]")
    assert len(found) == 1
    assert "same in 1 more" in found[0].message


def test_parse_gpu():
    assert parse_gpu("nvidia").fetch == 32
    assert (parse_gpu("16:64").lanes, parse_gpu("16:64").fetch) == (16, 64)
    for bad in ("", "voodoo", "0:32", "32:", "9999:32", "-1:32"):
        with pytest.raises(ValueError, match="unknown gpu"):
            parse_gpu(bad)


def test_detect_gpu(monkeypatch):
    monkeypatch.setattr(gpus.shutil, "which", lambda name: "/bin/echo" if name == "rocminfo" else None)
    monkeypatch.setattr(gpus.subprocess, "run", lambda *a, **k: type("R", (), {"stdout": "Name: gfx942"}))
    assert detect_gpu() == "amd-mi300"
    monkeypatch.setattr(gpus.shutil, "which", lambda name: None)
    assert detect_gpu() == "nvidia"


def test_cli_and_server(tmp_path, capsys):
    f = tmp_path / "k.mojo"
    f.write_text(
        "def t(p: Pointer[Float32, MutAnyOrigin]):\n    var y = p.unsafe_load[width=8](Int(thread_idx.x) * 16)\n"
    )
    args = [str(f), "--select", "MA131", "--format", "json"]
    assert cli.main(args) == 0
    assert json.loads(capsys.readouterr().out) == []
    assert cli.main([*args, "--gpu", "amd-mi300"]) == 1
    assert cli.main([*args, "--gpu", "voodoo"]) == 2
    assert handle_analyze({"code": f.read_text(), "select": "MA131"})[1]["count"] == 0
    assert handle_analyze({"code": f.read_text(), "select": "MA131", "gpu": "amd-mi300"})[1]["count"] == 1
    assert handle_analyze({"code": f.read_text(), "gpu": "voodoo"})[0] == 400
