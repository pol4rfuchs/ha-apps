import os
import time

from conftest import WEB_DIR, install_flask_stub, load_module

install_flask_stub()
app_module = load_module("app", WEB_DIR / "app.py")


def test_query_and_reply_lines_are_not_forwarded():
    assert app_module.forward_log_line("[1766000000] unbound[1:0] info: 192.0.2.7 example.com. A IN") is None
    assert app_module.forward_log_line(
        "[1766000000] unbound[1:0] info: 192.0.2.7 example.com. A IN NOERROR 0.000000 0 40") is None
    assert app_module.forward_log_line("   ") is None


def test_other_lines_are_forwarded_with_readable_time():
    out = app_module.forward_log_line("[1766000000] unbound[1:0] notice: init module 0: validator")
    assert out.endswith(" unbound[1:0] notice: init module 0: validator")
    assert "[1766000000]" not in out
    stamp = out.split(" ", 1)[0]
    # 2025-12-17T19:33:20+00:00 style: date, time and an offset with a colon.
    assert len(stamp) == 25 and stamp[10] == "T" and stamp[22] == ":" and stamp[19] in "+-"


def test_servfail_line_is_not_a_query_line():
    line = "[1766000000] unbound[1:0] info: SERVFAIL 192.0.2.7 example.com. A IN"
    assert app_module.forward_log_line(line) is not None


def test_line_without_timestamp_is_kept():
    assert app_module.forward_log_line("unbound-checkconf: no errors\n") == "unbound-checkconf: no errors"


def test_timezone_offset_is_part_of_the_time(monkeypatch):
    monkeypatch.setenv("TZ", "Europe/Berlin")
    time.tzset()
    try:
        out = app_module.forward_log_line("[1766000000] unbound[1:0] notice: x")
        assert out.split(" ", 1)[0] == "2025-12-17T20:33:20+01:00"
    finally:
        monkeypatch.undo()
        time.tzset()


def test_read_new_lines_only_complete_lines_and_truncation(tmp_path):
    path = tmp_path / "q.log"
    path.write_bytes(b"a\nb\npartial")
    lines, pos = app_module.read_new_log_lines(str(path), 0)
    assert lines == ["a", "b"] and pos == 4
    # The partial line is delivered once its newline arrives.
    with open(path, "ab") as f:
        f.write(b" done\nnext\n")
    lines, pos = app_module.read_new_log_lines(str(path), pos)
    assert lines == ["partial done", "next"] and pos == os.path.getsize(path)
    # Nothing new: nothing read.
    assert app_module.read_new_log_lines(str(path), pos) == ([], pos)
    # Truncated in place (rotation or "clear"): start again at the top.
    path.write_bytes(b"x\n")
    assert app_module.read_new_log_lines(str(path), pos) == (["x"], 2)


def test_query_log_parser_still_reads_unix_time_lines():
    text = ("[1766000000] unbound[1:0] info: 192.0.2.7 example.com. A IN\n"
            "[1766000001] unbound[1:0] notice: something else\n")
    entries = app_module.parse_query_log(text)
    assert [(e["timestamp"], e["domain"], e["type"]) for e in entries] == [(1766000000, "example.com", "A")]


def test_query_and_reply_lines_are_not_forwarded_in_any_time_format():
    body = "unbound[279:0] info: 192.0.2.7 example.com. A IN"
    for prefix in ("[1766000000]", "2026-12-18T16:06:24.032+00:00", "Dec 18 16:06:24", "2026-12-18T16:06:24Z"):
        assert app_module.forward_log_line(f"{prefix} {body}") is None, prefix
        assert app_module.forward_log_line(f"{prefix} {body} NOERROR 0.000000 0 40") is None, prefix
    # Other messages are still passed on, also with an ISO time in front.
    iso = "2026-12-18T16:06:24.032+00:00 unbound[279:0] notice: init module 0: validator"
    assert app_module.forward_log_line(iso) == iso
    assert app_module.forward_log_line(
        "2026-12-18T16:06:24.032+00:00 unbound[279:0] info: SERVFAIL 192.0.2.7 example.com. A IN") is not None


def test_everything_is_read_in_blocks_up_to_the_end(tmp_path):
    path = tmp_path / "q.log"
    keep = "[1766000000] unbound[1:0] notice: message %05d"
    query = "[1766000000] unbound[1:0] info: 192.0.2.7 example.com. A IN"
    lines = []
    for i in range(30000):
        lines.append(query if i % 2 else keep % i)
    lines.append("2026-12-18T16:06:24.032+00:00 unbound[1:0] error: last line")
    path.write_text("\n".join(lines) + "\n")
    assert path.stat().st_size > 1024 * 1024
    out = []
    # Default block size (1 MiB): the file is larger, so a single read is not enough.
    pos = app_module.forward_new_lines(str(path), 0, out.append)
    assert pos == path.stat().st_size
    assert len(out) == 15000 + 1
    assert out[-1].endswith("error: last line")
    # Small blocks give the same result; a line is never cut in two.
    out2 = []
    app_module.forward_new_lines(str(path), 0, out2.append, chunk_bytes=4096)
    assert out2 == out
    # Nothing new: nothing emitted, position unchanged.
    out3 = []
    assert app_module.forward_new_lines(str(path), pos, out3.append) == pos and out3 == []
