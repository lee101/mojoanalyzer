def short_window(x: List[Float64]) -> Float64:
    var a = 0.0
    for t in range(4, len(x)):
        for q in range(t - 4, t):
            a += x[q]
    return a


def kernel(x: List[Float64], w: List[Float64], n: Int) -> List[Float64]:
    var out = List[Float64](length=len(x), fill=0)
    for t in range(n, len(x)):
        var best = 0.0
        for q in range(t - n, t):
            best = max(best, x[q])
        out[t] = best
    return out^


def once(x: List[Float64], i: Int, n: Int) -> Float64:
    var s = 0.0
    for q in range(i - n, i):
        s += x[q]
    return s


def tail_mean(x: List[Float64], row: Int, L: Int, n: Int) -> Float64:
    var s = 0.0
    for q in range(L - n, L):
        s += x[row * L + q]
    return s / Float64(n)


def six(x: List[Float64], i: Int, n: Int) -> Float64:
    var s = 0.0
    for q in range(i - n, i):
        s += x[q]
    return s


def main():
    var x = List[Float64](length=100, fill=1)
    print(short_window(x), len(kernel(x, x, 24)), once(x, 99, 24))
    var a = 0.0
    for k in range(10):
        var at = k + 40
        a += six(x, at, 6)
    for r in range(4):
        a += tail_mean(x, r, 25, 20)
    print(a)
