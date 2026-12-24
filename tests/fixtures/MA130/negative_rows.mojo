from max.gpu import block_dim, block_idx, thread_idx
from std.memory import Pointer

comptime L = 512


def interleaved(px: Pointer[Float32, MutAnyOrigin]) -> Float32:
    var base = Int(block_idx.x) * 256 * L
    var t = Int(thread_idx.x)
    var acc: Float32 = 0
    for i in range(L):
        acc += px[unsafe_offset=base + i * 256 + t]
    return acc


def short_row(px: Pointer[Float32, MutAnyOrigin]) -> Float32:
    var t = Int(thread_idx.x)
    var acc: Float32 = 0
    for i in range(16):
        acc += px[unsafe_offset=t * 16 + i]
    return acc


def shared_row(px: Pointer[Float32, MutAnyOrigin]) -> Float32:
    var acc: Float32 = 0
    for i in range(L):
        acc += px[unsafe_offset=i]
    return acc + Float32(Int(thread_idx.x) * Int(block_dim.x))


def main():
    pass
