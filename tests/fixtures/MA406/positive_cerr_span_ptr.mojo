def main() raises:
    var xs = List[Int](length=2, fill=1)
    var s = Span(ptr=xs.unsafe_ptr(), length=2)
    print(len(s))
    with open("/dev/null", "r") as f:
        _ = f.seek(UInt64(0))
