def rolling(x: List[Float64], n: Int) -> List[Float64]:
    var out = List[Float64](length=len(x), fill=0)
    for t in range(n, len(x)):
        var s = 0.0
        for q in range(t - n + 1, t + 1):
            s += x[q]
        out[t] = s
    return out^


def total(x: List[Float64], i: Int, n: Int) -> Float64:
    var s = 0.0
    for q in range(max(i - n + 1, 0), i + 1):
        var v = x[q]
        if v > 0:
            s += v
    return s


def recent(x: List[Float64], i: Int, n: Int) -> Float64:
    var s = 0.0
    for q in range(i - n, i):
        s += x[q]
    return s


def main():
    var x = List[Float64](length=100, fill=1)
    var a = 0.0
    for i in range(100):
        a += total(x, i, 24)
    for k in range(10):
        var at = k * 6 + 40
        a += recent(x, at, 24)
    print(a, len(rolling(x, 24)))
