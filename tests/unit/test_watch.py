"""Tests for watch.py's --serve-only gating, flag surface, and threaded server."""

import http.server
import socket
import sys
import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager

import pytest

sys.path.insert(0, ".")
import watch


@contextmanager
def _exit_after_one_poll(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """Make watch_loop raise KeyboardInterrupt on its first poll iteration."""

    def sleep_once(_seconds: float) -> None:
        raise KeyboardInterrupt

    # Route through monkeypatch so the stub is type-compatible with
    # time.sleep's signature and restored even when the body raises.
    monkeypatch.setattr(time, "sleep", sleep_once)
    yield


def _patch_watcher(monkeypatch: pytest.MonkeyPatch) -> dict[str, list[int]]:
    calls: dict[str, list[int]] = {"build": [], "deploy": []}

    def fake_build() -> bool:
        calls["build"].append(1)
        return True

    def fake_deploy() -> bool:
        calls["deploy"].append(1)
        return True

    monkeypatch.setattr(watch, "build", fake_build)
    monkeypatch.setattr(watch, "deploy", fake_deploy)
    # build_and_deploy stays real so its build-then-deploy wiring is what is
    # exercised; only the terminal subprocess calls are stubbed.
    return calls


class TestServeOnlyLoop:
    def test_serve_only_never_touches_deploy(self, monkeypatch: pytest.MonkeyPatch) -> None:
        calls = _patch_watcher(monkeypatch)

        with _exit_after_one_poll(monkeypatch):
            watch.watch_loop(serve_only=True)

        assert calls["build"] == [1]
        assert calls["deploy"] == []

    def test_default_loop_deploys_as_before(self, monkeypatch: pytest.MonkeyPatch) -> None:
        calls = _patch_watcher(monkeypatch)

        with _exit_after_one_poll(monkeypatch):
            watch.watch_loop()

        assert calls["build"] == [1]
        assert calls["deploy"] == [1]

    def test_a_change_inside_the_debounce_window_is_built_once_the_window_passes(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """A change that arrived within MIN_INTERVAL of a build was noted and
        then dropped: the snapshot moved on with no rebuild, and the page
        served the old state until some other file changed."""
        calls = _patch_watcher(monkeypatch)
        snapshots = iter([{}, {"a.json": 1.0}, {"a.json": 1.0}, {"a.json": 1.0}])
        # The initial build, the change one second after it, and the next poll
        # three seconds later.
        clock = iter([100.0, 101.0, 104.0, 110.0])
        polls: list[int] = []

        def sleep_until_the_third_poll(_seconds: float) -> None:
            polls.append(1)
            if len(polls) > 2:
                raise KeyboardInterrupt

        monkeypatch.setattr(watch, "get_snapshot", lambda: next(snapshots))
        monkeypatch.setattr(time, "time", lambda: next(clock))
        monkeypatch.setattr(time, "sleep", sleep_until_the_third_poll)

        # The third poll's sleep is the interrupt the loop stops on.
        watch.watch_loop(serve_only=True)

        assert calls["build"] == [1, 1]  # the initial build, and the deferred change


class TestFlagSurface:
    def test_help_lists_serve_only_without_starting_the_server(
        self, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
    ) -> None:
        started: list[int] = []

        def boom(*_a: object, **_k: object) -> object:
            started.append(1)
            raise AssertionError("--help must not start the server")

        monkeypatch.setattr(watch, "make_server", boom)
        monkeypatch.setattr(sys, "argv", ["watch.py", "--help"])

        watch.main()

        out = capsys.readouterr()
        assert "--serve-only" in out.out
        assert started == []

    def test_main_splits_flags(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """--serve-only reaches watch_loop; default path keeps deploy semantics."""
        seen: list[bool] = []
        served: list[int] = []
        calls = _patch_watcher(monkeypatch)

        def fake_watch_loop(serve_only: bool = False) -> None:
            seen.append(serve_only)
            raise KeyboardInterrupt

        class _StandIn:
            """The server thread starts before the loop does, so serving is
            asked for on every run; it needs to do nothing and say so."""

            def __init__(self, *_a: object, **_k: object) -> None:
                pass

            def serve_forever(self) -> None:
                served.append(1)

        monkeypatch.setattr(watch, "make_server", lambda _port: _StandIn())
        monkeypatch.setattr(watch, "watch_loop", fake_watch_loop)

        for argv, expect in ((["watch.py", "--serve-only"], True), (["watch.py"], False)):
            monkeypatch.setattr(sys, "argv", argv)
            with pytest.raises(KeyboardInterrupt):
                watch.main()
            assert seen[-1] is expect

        assert calls["deploy"] == []  # no deploy in a single --build-free iteration
        assert served == [1, 1]  # asked to serve once per run of main

    def test_build_flag_builds_without_deploying_or_serving(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """`--build` is documented as a one-shot build only. It used to call
        build_and_deploy(), so regenerating the site also published it."""
        calls = _patch_watcher(monkeypatch)

        def must_not_run(*_a: object, **_k: object) -> None:
            raise AssertionError("--build must not start the server or the watcher")

        monkeypatch.setattr(watch, "make_server", must_not_run)
        monkeypatch.setattr(watch, "watch_loop", must_not_run)
        monkeypatch.setattr(sys, "argv", ["watch.py", "--build"])

        with pytest.raises(SystemExit) as stopped:
            watch.main()

        assert stopped.value.code == 0
        assert calls == {"build": [1], "deploy": []}

    def test_build_flag_exits_non_zero_when_the_build_fails(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """A one-shot build that failed exited 0, so whatever ran it went on
        to its next step as if the page had been rebuilt."""
        monkeypatch.setattr(watch, "build", lambda: False)
        monkeypatch.setattr(sys, "argv", ["watch.py", "--build"])

        with pytest.raises(SystemExit) as stopped:
            watch.main()

        assert stopped.value.code == 1


class TestFlagParsingHelpers:
    def test_parse_port_still_supports_both_forms(self) -> None:
        assert watch.parse_port(["--port", "9000"]) == 9000
        assert watch.parse_port(["--port=9001"]) == 9001
        assert watch.parse_port(["--serve-only"]) == 8765


class TestThreadedServe:
    """A wedged client must not block other requests (the 2026-10-31 incident)."""

    def test_make_server_is_threading_with_daemon_threads(self) -> None:
        server = watch.make_server(0)
        try:
            assert isinstance(server, http.server.ThreadingHTTPServer)
            assert server.daemon_threads is True
            assert server.RequestHandlerClass is watch.SiteHandler
        finally:
            server.server_close()

    def test_wedged_request_does_not_block_later_requests(self) -> None:
        """One half-open connection must not stop the next request from being served."""
        server = watch.make_server(0)
        port = server.server_address[1]
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            # Wedge the server: open a connection and send an incomplete HTTP
            # request, never closing it. A single-threaded HTTPServer stalls
            # here and every later request times out (curl 000 for minutes).
            wedged = socket.create_connection(("127.0.0.1", port), timeout=5)
            wedged.sendall(b"GET / HTTP/1.1\r\nHost: localhost\r\n")

            # While the wedge is still open, an independent full request must
            # be served promptly.
            client = socket.create_connection(("127.0.0.1", port), timeout=5)
            client.settimeout(5)
            client.sendall(b"GET /index.html HTTP/1.1\r\nHost: localhost\r\nConnection: close\r\n\r\n")
            response = b""
            while b"\r\n" not in response:
                chunk = client.recv(4096)
                assert chunk, "no response while another connection was open"
                response += chunk
            client.close()
            assert response[:12] in (b"HTTP/1.0 200", b"HTTP/1.1 200", b"HTTP/1.0 30", b"HTTP/1.1 30")
        finally:
            wedged.close()
            server.shutdown()  # serve_forever must stop cleanly
            server.server_close()
            thread.join(timeout=5)
        assert not thread.is_alive()

    def test_shutdown_is_clean_even_with_backend_handlers_running(self) -> None:
        """daemon_threads=True: shutdown exits without joining live handlers."""
        server = watch.make_server(0)
        port = server.server_address[1]
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()

        # Fire one request-blob handler then immediately request shutdown;
        # the in-flight handler thread is a daemon and must not block exit.
        client = socket.create_connection(("127.0.0.1", port), timeout=5)
        client.settimeout(5)
        client.sendall(b"GET /index.html HTTP/1.1\r\nHost: localhost\r\n\r\n")
        client.recv(1)  # handler has been picked up and started
        client.close()

        server.shutdown()
        server.server_close()
        thread.join(timeout=5)
        assert not thread.is_alive()
