"""Model downloads resume where a dropped connection left them (models._download),
against a real HTTP server on 127.0.0.1 that cuts connections and honours Range."""

import hashlib
import http.server
import threading

import pytest

from subtle import models

BLOB = bytes(range(256)) * 4096  # 1 MiB


class Server(http.server.ThreadingHTTPServer):
    """Serves BLOB. `cut_after`: the first responses stop after this many bytes, then
    close; `ranges`: whether a Range request gets a 206 with the rest."""

    def __init__(self, cut_after=None, cuts=1, ranges=True):
        self.cut_after, self.cuts, self.ranges = cut_after, cuts, ranges
        self.requests: list[str | None] = []  # each request's Range header
        super().__init__(("127.0.0.1", 0), Handler)


class Handler(http.server.BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_GET(self):
        srv: Server = self.server
        asked = self.headers.get("Range")
        srv.requests.append(asked)
        start = int(asked.split("=")[1].rstrip("-")) if asked and srv.ranges else 0
        body = BLOB[start:]
        self.send_response(206 if start else 200)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        if srv.cut_after is not None and srv.cuts > 0:
            srv.cuts -= 1
            self.wfile.write(body[:srv.cut_after])
            self.wfile.flush()
            self.close_connection = True
            return
        self.wfile.write(body)


@pytest.fixture
def serve(monkeypatch, tmp_path):
    monkeypatch.setattr(models, "data_dir", lambda: tmp_path)
    monkeypatch.setattr(models, "RETRY_S", 0.01)
    started = []

    def run(**kw):
        srv = Server(**kw)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        started.append(srv)
        spec = models.Spec("blob", "Blob", "final", "", "", "blob.gguf", hashlib.sha256(BLOB).hexdigest(),
                           len(BLOB), source=f"http://127.0.0.1:{srv.server_address[1]}/blob.gguf")
        return srv, spec

    yield run
    for srv in started:
        srv.shutdown()


def test_a_dropped_connection_is_resumed_from_where_it_stopped(serve):
    srv, spec = serve(cut_after=300_000, cuts=2)
    seen = []
    path = models.ensure(spec, lambda done, total: seen.append((done, total)))
    assert path.read_bytes() == BLOB and not path.with_suffix(".part").exists()
    assert srv.requests == [None, "bytes=300000-", "bytes=600000-"]
    assert all(total == len(BLOB) for _, total in seen)  # the total counts what was there before
    assert seen[-1] == (len(BLOB), len(BLOB))


def test_a_server_ignoring_range_starts_over(serve):
    srv, spec = serve(cut_after=300_000, ranges=False)
    path = models.ensure(spec)
    assert path.read_bytes() == BLOB
    assert srv.requests == [None, "bytes=300000-"]  # asked for the rest, got all of it: written anew


def test_a_part_left_by_an_earlier_run_is_continued(serve, tmp_path):
    srv, spec = serve()
    part = models.part(spec)
    part.parent.mkdir(parents=True)
    part.write_bytes(BLOB[:123_456])
    assert models.ensure(spec).read_bytes() == BLOB
    assert srv.requests == ["bytes=123456-"]


def test_a_piece_of_another_version_is_not_continued(serve, tmp_path):
    srv, spec = serve()
    folder = tmp_path / "models"
    folder.mkdir(parents=True)
    (folder / "blob.part").write_bytes(BLOB[:5000])  # as earlier Subtles named it
    (folder / "blob.0123456789abcdef.part").write_bytes(BLOB[:7000])  # another revision's
    assert models.ensure(spec).read_bytes() == BLOB and srv.requests == [None]
    assert sorted(f.name for f in folder.iterdir()) == ["blob.gguf"]


def test_a_whole_part_is_checked_without_asking_again(serve, tmp_path):
    srv, spec = serve()
    part = models.part(spec)
    part.parent.mkdir(parents=True)
    part.write_bytes(BLOB)
    assert models.ensure(spec).read_bytes() == BLOB and srv.requests == []


def test_a_corrupt_download_is_thrown_away(serve, tmp_path):
    srv, spec = serve()
    part = models.part(spec)
    part.parent.mkdir(parents=True)
    part.write_bytes(b"x" * 1000)  # not the start of this file: the checksum fails at the end
    with pytest.raises(RuntimeError, match="SHA-256"):
        models.ensure(spec)
    assert not part.exists() and not models.path(spec).exists()


def test_giving_up_keeps_the_part_for_next_time(serve, monkeypatch, tmp_path):
    srv, spec = serve(cut_after=100_000, cuts=99)
    monkeypatch.setattr(models, "ATTEMPTS", 2)
    with pytest.raises(RuntimeError, match="keeps failing"):
        models.ensure(spec)
    assert models.part(spec).stat().st_size == 200_000


def test_a_missing_file_is_not_asked_for_again(serve, monkeypatch):
    def gone(handler):
        handler.server.requests.append(handler.headers.get("Range"))
        handler.send_error(404)

    monkeypatch.setattr(Handler, "do_GET", gone)
    srv, spec = serve()
    with pytest.raises(RuntimeError, match="refuses"):
        models.ensure(spec)
    assert srv.requests == [None]  # once: no retry brings a 404 back
