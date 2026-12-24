def load(mut apr: List[Float64], can: List[Bool]):
    for j in range(len(can)):
        if not can[j]:
            apr[j] = -1.0


def carry(w: List[Float64], apr: List[Float64], limit: Float64) -> Float64:
    var pnl = 0.0
    for j in range(len(w)):
        if apr[j] >= 0.0 and apr[j] <= limit:
            pnl -= w[j] * apr[j]
    return pnl


def early_out(w: List[Float64], apr: List[Float64], limit: Float64) -> Float64:
    var pnl = 0.0
    for j in range(len(w)):
        var a = apr[j]
        if a < 0:
            continue
        if a <= limit:
            pnl -= w[j] * a
    return pnl


def never_missing(w: List[Float64], ret: List[Float64], limit: Float64) -> Float64:
    var pnl = 0.0
    for j in range(len(w)):
        if ret[j] <= limit:
            pnl += w[j] * ret[j]
    return pnl


def main():
    pass
