def main() raises:
    var xs = List[Int](length=2, fill=1)
    var s = Span(unsafe_ptr=xs.unsafe_ptr(), length=2)
    print(len(s), xs.unsafe_ptr().unsafe_bitcast[UInt8]()[unsafe_offset=0])
    with open("/dev/null", "r") as f:
        _ = f.seek(0)
