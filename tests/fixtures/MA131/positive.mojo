from max.gpu import block_dim, block_idx, thread_idx
from std.memory import Pointer

comptime COLS = 8


def column(p: Pointer[Float32, MutAnyOrigin]) -> Float32:
    var lane = Int(block_idx.x * block_dim.x + thread_idx.x)
    return p[unsafe_offset=lane * COLS]


def gaps(p: Pointer[Float32, MutAnyOrigin]) -> SIMD[DType.float32, 2]:
    var offset = Int(thread_idx.x) * 8
    var data = p.unsafe_load[width=2](offset)
    return data


def main():
    pass
