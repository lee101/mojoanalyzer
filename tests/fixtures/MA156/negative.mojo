def rows_first(x: List[Float64], rows: Int, n: Int) -> List[Float64]:
    var s = List[Float64](length=n, fill=0)
    for i in range(rows):
        for j in range(n):
            s[j] += x[i * n + j]
    return s^


def in_order(x: List[Float64], rows: Int, n: Int) -> List[Float64]:
    var out = List[Float64](length=rows * n, fill=0)
    for i in range(rows):
        var s = 0.0
        for j in range(n):
            s += x[i * n + j]
            out[i * n + j] = s
    return out^


def narrow(x: List[Float64], rows: Int) -> List[Float64]:
    var out = List[Float64](length=rows * 4, fill=0)
    for j in range(4):
        var s = 0.0
        for i in range(rows):
            s += x[i * 4 + j]
            out[i * 4 + j] = s
    return out^


def early_exit(x: List[Float64], rows: Int, n: Int) -> List[Float64]:
    var out = List[Float64](length=rows * n, fill=0)
    for j in range(n):
        var s = 0.0
        for i in range(rows):
            if s > 5:
                break
            s += x[i * n + j]
            out[i * n + j] = s
    return out^


def dependent(x: List[Float64], n: Int) -> List[Float64]:
    var out = List[Float64](length=n * n, fill=0)
    for j in range(n):
        var s = 0.0
        for i in range(j, n):
            s += x[i * n + j]
            out[i * n + j] = s
    return out^


def neighbour(rows: Int, n: Int) -> List[Float64]:
    var out = List[Float64](length=(rows + 1) * n, fill=1)
    for j in range(n - 1):
        var s = 0.0
        for i in range(rows):
            s += out[i * n + j + 1]
            out[i * n + j] = s
    return out^


def per_row(x: List[Float64], rows: Int, n: Int) -> List[Float64]:
    var last = List[Float64](length=rows, fill=0)
    for j in range(n):
        var s = 0.0
        for i in range(rows):
            s += x[i * n + j]
            last[i] = s
    return last^


def main():
    var x = List[Float64](length=1024, fill=1)
    print(len(rows_first(x, 32, 32)), len(in_order(x, 32, 32)))
    print(len(narrow(x, 32)), len(early_exit(x, 32, 32)))
    print(len(dependent(x, 32)), len(neighbour(31, 32)))
    print(len(per_row(x, 32, 32)))
