from max.gpu import block_dim, block_idx, thread_idx
from std.memory import Pointer

comptime L = 512


def row_energy(px: Pointer[Float32, MutAnyOrigin]) -> Float32:
    var r = Int(block_idx.x * block_dim.x + thread_idx.x)
    var acc: Float32 = 0
    for i in range(L):
        var v = px[unsafe_offset=r * L + i]
        acc += v * v
    return acc


def row_mean(px: Pointer[Float32, MutAnyOrigin], n: Int) -> Float32:
    var x = px + Int(thread_idx.x) * n
    var acc: Float32 = 0
    for i in range(n):
        acc += x[unsafe_offset=i]
    return acc


def main():
    pass
