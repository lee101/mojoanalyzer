def running(x: List[Float64], rows: Int, n: Int) -> List[Float64]:
    var out = List[Float64](length=rows * n, fill=0)
    for j in range(n):
        var s = 0.0
        var c = 0
        for i in range(rows):
            var v = x[i * n + j]
            if v > 0:
                s += v
                c += 1
            if i >= 9 and x[(i - 9) * n + j] > 0:
                s -= x[(i - 9) * n + j]
                c -= 1
            out[i * n + j] = s / Float64(max(c, 1))
    return out^


def main():
    var x = List[Float64](length=640, fill=1)
    print(len(running(x, 20, 32)))
