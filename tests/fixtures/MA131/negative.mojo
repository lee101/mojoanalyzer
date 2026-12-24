from max.gpu import global_idx, thread_idx
from std.memory import Pointer


def full_blocks(p: Pointer[Float32, MutAnyOrigin]) -> SIMD[DType.float32, 8]:
    var offset = Int(thread_idx.x) * 16
    var data = p.unsafe_load[width=8](offset)
    return data


def whole_struct(p: Pointer[Float32, MutAnyOrigin]) -> Float32:
    var i = Int(global_idx.x)
    return p[unsafe_offset=3 * i] + p[unsafe_offset=3 * i + 1] * p[unsafe_offset=3 * i + 2]


def main():
    pass
