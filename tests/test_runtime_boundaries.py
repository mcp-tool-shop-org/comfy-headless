"""Integration checks at the event, network, process, and UI boundaries."""

import asyncio
import json
import os
import signal
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest
import websockets

from comfy_headless import http_client, retry, workflows
from comfy_headless.exceptions import ComfyUIConnectionError
from comfy_headless.websocket_client import ComfyWSClient


@pytest.fixture
def endpoint():
    hits = []

    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def do_GET(self):
            self.rfile.read(int(self.headers.get("Content-Length", "0")))
            hits.append(self.path)
            if self.path == "/redirect":
                self.send_response(302)
                self.send_header("Location", "/other")
            else:
                self.send_response(200)
            self.send_header("Content-Type", "application/json")
            body = b"{}"
            if self.path == "/system_stats":
                body = json.dumps(
                    {"devices": [{"vram_total": 8 << 30, "vram_free": 4 << 30}]}
                ).encode()
            if self.path == "/history":
                body = b'{"job-1": {}}'
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        do_POST = do_GET

    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        worker = threading.Thread(target=server.serve_forever, daemon=True)
        worker.start()
        try:
            yield f"http://127.0.0.1:{server.server_port}", hits
        finally:
            server.shutdown()
            worker.join()


@pytest.mark.asyncio
async def test_drop_reconnect_and_complete():
    visits = []
    ready = asyncio.Event()

    async def send(socket):
        visits.append(socket)
        await ready.wait()
        if len(visits) == 1:
            await socket.close()
        else:
            await socket.send("[]")
            await socket.send(json.dumps({"data": {"prompt_id": 10}}))
            await socket.send(
                json.dumps({"type": "executing", "data": {"node": None, "prompt_id": "one"}})
            )
            await socket.wait_closed()

    async with websockets.serve(send, "127.0.0.1", 0) as server:
        port = server.sockets[0].getsockname()[1]
        async with ComfyWSClient(f"http://127.0.0.1:{port}", reconnect_delay=0.01) as ws:
            assert ws.connected and await ws.connect()
            ready.set()
            progress = await ws.wait_for_completion("one", timeout=3)
            assert progress.status == "completed"
            assert len(visits) == 2
            assert (await ws.wait_for_completion("other", timeout=0.01)).status == "timeout"
        assert not ws.connected
    await asyncio.sleep(0.05)


@pytest.mark.asyncio
async def test_disconnect_finishes_wait():
    async def stop(socket):
        await socket.wait_closed()

    async with websockets.serve(stop, "127.0.0.1", 0) as server:
        port = server.sockets[0].getsockname()[1]
        ws = ComfyWSClient(f"http://127.0.0.1:{port}")
        await ws.connect()
        pending = asyncio.create_task(ws.wait_for_completion("one", timeout=4))
        await asyncio.sleep(0)
        await ws.disconnect()
        assert (await asyncio.wait_for(pending, 1)).status == "error"
    await asyncio.sleep(0.05)


@pytest.mark.asyncio
async def test_queue_and_async_shutdown(endpoint):
    url, hits = endpoint
    with pytest.raises(ComfyUIConnectionError, match="prompt_id"):
        await ComfyWSClient(url).queue_prompt({})
    assert await ComfyWSClient(url).get_history("one") == {}
    client = http_client.get_async_http_client(url)
    pool = client.client
    assert (await client.get("/redirect")).status_code == 302
    task = http_client.close_all_clients()
    assert task is not None
    await task
    assert pool.is_closed
    assert hits == ["/prompt", "/history/one", "/redirect"]
    await asyncio.sleep(0.05)


def test_sync_shutdown(endpoint):
    url, hits = endpoint
    pool = http_client.get_async_http_client(url).client
    with http_client.HttpClient(url) as client:
        assert client.get("/redirect").status_code == 302
    http_client.close_all_clients()
    assert pool.is_closed and hits == ["/redirect"]


def test_deadlines_and_callbacks():
    limiter = retry.RateLimiter(1, per_seconds=1)
    assert limiter.acquire()
    start = time.monotonic()
    assert not limiter.acquire(blocking=True, timeout=0.015)
    assert time.monotonic() - start < 0.5
    event = threading.Event()

    @retry.with_timeout(0.02)
    def wait():
        event.wait(1)

    start = time.monotonic()
    try:
        with pytest.raises(retry.OperationTimeoutError):
            wait()
        assert time.monotonic() - start < 0.5
    finally:
        event.set()

    calls = []

    @retry.retry_with_backoff(
        max_attempts=3,
        backoff_base=0.001,
        jitter=False,
        on_retry=lambda n, e: calls.append((n, str(e))),
    )
    def transient():
        if len(calls) < 2:
            raise ValueError("retry")
        return "ok"

    assert transient() == "ok"
    assert calls == [(1, "retry"), (2, "retry")]


def test_cleanup_in_isolated_process(tmp_path):
    code = """
import signal
from comfy_headless import cleanup
p = cleanup.get_temp_dir() / 'new.tmp'
p.write_text("recent")
cleanup.register_shutdown_handlers()
signal.getsignal(signal.SIGTERM)(signal.SIGTERM, None)
"""
    result = subprocess.run(
        [sys.executable, "-c", code],
        timeout=12,
        env={**os.environ, "TMPDIR": str(tmp_path), "TEMP": str(tmp_path), "TMP": str(tmp_path)},
    )
    assert result.returncode == 128 + signal.SIGTERM
    assert not (tmp_path / "comfy_headless" / "new.tmp").exists()


@pytest.mark.parametrize(
    ("factory", "name", "field", "value"),
    [
        (workflows.create_inpaint_template, "touch_up", "steps", 15),
        (workflows.create_upscale_template, "2x", "width", 2048),
    ],
)
def test_compile(factory, name, field, value):
    compiled = workflows.WorkflowCompiler().compile(factory(), {}, preset=name, skip_cache=True)
    assert compiled.parameters[field] == value


def test_ui_launch_policy(monkeypatch):
    from comfy_headless.ui_controls import launch_options

    monkeypatch.delenv("COMFY_HEADLESS_UI_USER", raising=False)
    monkeypatch.delenv("COMFY_HEADLESS_UI_PASSWORD", raising=False)
    assert launch_options("127.0.0.1", False)["auth"] is None
    for host, share in [("0.0.0.0", False), ("localhost", True)]:
        with pytest.raises(ValueError):
            launch_options(host, share)
    monkeypatch.setenv("COMFY_HEADLESS_UI_USER", "operator")
    monkeypatch.setenv("COMFY_HEADLESS_UI_PASSWORD", "test-only")
    assert launch_options("0.0.0.0", True)["auth"][0] == "operator"


@pytest.mark.asyncio
async def test_real_gradio_contract(endpoint, monkeypatch):
    from comfy_headless import test_runner_ui, ui
    from comfy_headless.ui_controls import presentation

    url, hits = endpoint
    monkeypatch.setattr(ui.client, "base_url", url)
    main = ui.create_ui()
    runner = test_runner_ui.TestRunner().create_interface()
    for app in (main, runner):
        props = [c["props"] for c in app.config["components"]]
        assert any(str(p.get("value", "")).strip().startswith("# ") for p in props)
        assert any("live-status" in (p.get("elem_classes") or []) for p in props)
        assert all(
            c["props"].get("label") for c in app.config["components"] if c["type"] == "dataframe"
        )
    callbacks = {f.fn.__name__: f.fn for f in main.fns.values() if f.fn}
    assert "apply_url_change" not in callbacks
    callbacks["test_connection_detailed"]()
    assert "/system_stats" in hits
    callbacks["cancel_current_action"]()
    assert "/interrupt" in hits
    import gradio as gr
    import pandas as pd

    event = gr.SelectData(None, {"index": [0, 0], "value": "job-1"})
    data = pd.DataFrame([["job-1"]])
    for name in ("on_checkpoint_select", "on_workflow_select", "on_history_select"):
        assert callbacks[name](event, data) == "job-1"
    assert callbacks["filter_models"]("", "Checkpoints")[1:] == ([], [])
    options = presentation()
    assert "aria-live" in options["js"]
    assert ":focus-visible" in options["css"] and "forced-colors" in options["css"]


def test_template_selection_and_optimization():
    library = workflows.get_library()
    for intent, style, expected in (
        ("portrait", [], "txt2img_standard"),
        ("other", ["quality"], "txt2img_hires"),
        ("other", [], "txt2img_standard"),
    ):
        assert library.get_for_intent(intent, style).id == expected
    assert workflows.WorkflowOptimizer().optimize({}, 1) == ({}, [])


def test_offline_adapters(endpoint):
    from comfy_headless.client import ComfyClient
    from comfy_headless.intelligence import PromptIntelligence

    url, _ = endpoint
    with ComfyClient(url) as client:
        assert client.get_vram_gb() == 8
        assert client.get_free_vram_gb() == 4
    with PromptIntelligence(ollama_url=url) as model:
        assert model._ollama_request_with_retry("/api/generate", {}) == {}
