"""Regression checks for the side app's desktop-only HTTP and worker adapter."""

from contextlib import contextmanager
from copy import deepcopy
from hashlib import sha256
from http.client import HTTPConnection
from pathlib import Path
from queue import Empty, Queue
import json
import os
import subprocess
import sys
import threading
import time
from types import SimpleNamespace
import unittest
from unittest import mock
import uuid

ROOT = Path(__file__).resolve().parents[1]
ENGINE = ROOT.parent
sys.path.insert(0, str(ENGINE))
sys.path.insert(0, str(ROOT))

from desktop_runtime import bootstrap, command_tools
from PIL import Image
from video_tools import server as renderer


MISSING = object()


def scratch(label):
    output = Path(os.environ.get("VT_RUNTIME_TEST_WORK", ENGINE / ".local/runtime-tests")).resolve()
    folder = output / f"{label}-{uuid.uuid4().hex[:8]}"
    folder.mkdir(parents=True)
    return folder


def fixture(folder):
    Image.new("RGB", (96, 64), (30, 80, 95)).save(folder / "Tide.png")
    manifest = {
        "version": 1,
        "canvas": {"width": 96, "height": 64, "fps": 24, "fit": "contain"},
        "clips": [{"path": "Tide.png", "duration": 1.5, "transition": {"type": "cut"}}],
        "texts": [
            {"text": "Blue harbor", "start": .25, "end": 1.25, "size": 10, "color": "#ffffff"},
        ],
    }
    source = folder / "project.json"
    source.write_text(json.dumps(manifest), encoding="utf-8")
    return source


class LocalAPI:
    def __init__(self, hello):
        self.port = hello["port"]
        self.token = hello["token"]
        self.host = f"127.0.0.1:{self.port}"

    def exchange(self, route, data=MISSING, *, host=None, origin=None, token=MISSING):
        connection = HTTPConnection("127.0.0.1", self.port, timeout=4)
        headers = {"Host": host or self.host, "Origin": origin or f"http://{self.host}"}
        session_token = self.token if token is MISSING else token
        if session_token is not None:
            headers["X-VT-Token"] = session_token
        method = "GET" if data is MISSING else "POST"
        body = None if data is MISSING else json.dumps(data).encode("utf-8")
        if body is not None:
            headers["Content-Type"] = "application/json"
        try:
            connection.request(method, route, body, headers)
            reply = connection.getresponse()
            return reply.status, json.loads(reply.read())
        finally:
            connection.close()

    def result(self, route, data=MISSING, *, status=200, **headers):
        actual, body = self.exchange(route, data, **headers)
        if actual != status:
            raise AssertionError(f"{route} returned {actual}, expected {status}: {body}")
        return body

    def wait_status(self, route, wanted):
        deadline = time.monotonic() + 4
        while time.monotonic() < deadline:
            response = self.result(route)
            if response["status"] == wanted:
                return response
            time.sleep(.025)
        raise AssertionError(f"{route} did not reach {wanted}")


@contextmanager
def full_process(folder, project=None):
    command = [
        sys.executable, "-B", "-X", "utf8", str(ROOT / "desktop_runtime/bootstrap.py"),
        "--engine", str(ENGINE), "--web", str(ROOT / "desktop_web"),
        "--work", str(folder / "work"), "--data", str(folder / "data"), "--isolated",
    ]
    if project:
        command.extend(["--project", str(project)])
    log_path = folder / "stderr.log"
    with log_path.open("wb") as error_log:
        child = subprocess.Popen(command, stdout=subprocess.PIPE, stderr=error_log,
                                 stdin=subprocess.DEVNULL, text=True, encoding="utf-8",
                                 creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0), cwd=ROOT)
    messages = Queue()
    threading.Thread(target=lambda: messages.put(child.stdout.readline()), daemon=True).start()
    api = None
    try:
        try:
            line = messages.get(timeout=12)
        except Empty:
            raise AssertionError("Desktop backend did not publish its local startup receipt") from None
        if not line:
            raise AssertionError("Desktop backend stopped during startup. Inspect its isolated stderr.log.")
        api = LocalAPI(json.loads(line))
        yield api, child
    finally:
        try:
            if child.poll() is None and api is not None:
                assert api.result("/api/shutdown", {}) == {"closed": True}
            code = child.wait(timeout=10)
        finally:
            if child.poll() is None:
                child.terminate()
                child.wait(timeout=4)
            child.stdout.close()
        if code != 0:
            raise AssertionError(f"Desktop backend did not stop cleanly ({code})")


class DesktopSocketTests(unittest.TestCase):
    def test_added_endpoints_reject_bad_host_origin_and_session_token(self):
        requests = [
            ("/api/desktop/tools", MISSING),
            ("/api/desktop/motion", MISSING),
            ("/api/desktop/tool-job?id=unknown", MISSING),
            ("/api/desktop/tool-job", {"command": "doctor", "values": {}}),
            ("/api/desktop/tool-cancel", {"id": "unknown"}),
            ("/api/desktop/motion", {}),
            ("/api/desktop/caption-style", {}),
        ]
        with full_process(scratch("authorization")) as (api, _):
            for route, data in requests:
                for headers in (
                    {"host": "other.invalid"},
                    {"origin": "http://other.invalid"},
                    {"token": None},
                    {"token": "wrong-session"},
                ):
                    with self.subTest(route=route, headers=headers):
                        self.assertEqual(api.result(route, data, status=403, **headers),
                                         {"error": "Invalid session"})
            self.assertTrue(api.result("/api/desktop/tools")["groups"])
            self.assertTrue(api.result("/api/desktop/motion")["recipes"])

    def test_malformed_typed_job_requests_never_reserve_the_worker(self):
        malformed = [
            [],
            {"command": "gui", "values": {}},
            {"command": "doctor", "values": []},
            {"command": "doctor", "values": {"print_json": False}},
            {"command": "convert", "values": {"inputs": "filename.mp4"}},
            {"command": "convert", "values": {"inputs": ["filename.mp4"], "overwrite": 1}},
            {"command": "review-media", "values": {"input": "in.mp4", "output": "review", "range": [["1"]]}},
        ]
        folder = scratch("invalid-jobs")
        with full_process(folder) as (api, _):
            for body in malformed:
                with self.subTest(body=body):
                    self.assertTrue(api.result("/api/desktop/tool-job", body, status=400)["error"])
            self.assertFalse((folder / "work/tool-commands").exists())
            key = api.result("/api/desktop/tool-job", {"command": "doctor", "values": {}})["id"]
            self.assertEqual(api.wait_status("/api/desktop/tool-job?id=" + key, "complete")["report"]["exit_code"], 0)

    def test_invalid_motion_and_partial_caption_batch_do_not_change_live_project(self):
        folder = scratch("project-validation")
        source = fixture(folder)
        before_hash = sha256(source.read_bytes()).digest()
        with full_process(folder, source) as (api, _):
            expected = api.result("/api/load", {"path": str(source)})["project"]
            snapshot = deepcopy(expected)
            motion = {"collection": "clips", "index": 0, "name": "camera-zoom-in", "project": snapshot}
            self.assertTrue(api.result("/api/desktop/motion", {**motion, "options": {"zoom": 99}}, status=400)["error"])
            self.assertTrue(api.result("/api/desktop/motion", {**motion, "index": True}, status=400)["error"])
            valid = api.result("/api/desktop/motion", motion)["layer"]
            self.assertEqual(valid["keyframes"][-1]["zoom"], 1.25)
            captions = {"project": snapshot, "name": "storybook-reading"}
            self.assertTrue(api.result("/api/desktop/caption-style", {**captions, "indices": [0, 3]}, status=400)["error"])
            valid_style = api.result("/api/desktop/caption-style", {**captions, "indices": [0]})
            self.assertEqual(valid_style["styles"][0]["font_face"], "reading-serif")
            self.assertEqual(api.result("/api/load", {"path": str(source)})["project"], expected)
            self.assertEqual(snapshot, expected)
            self.assertEqual(sha256(source.read_bytes()).digest(), before_hash)

    def test_normal_shutdown_closes_backend_and_loopback_listener(self):
        with full_process(scratch("shutdown")) as (api, process):
            self.assertIsNone(process.poll())
            self.assertEqual(api.result("/api/shutdown", {}), {"closed": True})
            self.assertEqual(process.wait(timeout=8), 0)
            with self.assertRaises((ConnectionError, OSError)):
                api.exchange("/api/desktop/tools")


class DesktopWorkerTests(unittest.TestCase):
    def make_queue(self):
        folder = scratch("unit-queue")
        state = SimpleNamespace(lock=threading.RLock(), jobs={})
        original = SimpleNamespace(HIDDEN=0, terminate_owned=mock.Mock())
        linked = SimpleNamespace(ROOT=ENGINE, engine=original)
        output = folder / "output"
        output.mkdir()
        return bootstrap.ToolJobs(state, linked, command_tools, folder / "work", output)

    def queue_without_worker(self, lane):
        workers = SimpleNamespace(Thread=mock.Mock(), Event=threading.Event)
        with mock.patch.object(bootstrap, "threading", workers):
            result = lane.start({"command": "doctor", "values": {}})
        args = workers.Thread.call_args.kwargs["args"]
        return result["id"], args

    def test_cancel_queued_job_without_starting_child(self):
        lane = self.make_queue()
        key, args = self.queue_without_worker(lane)
        self.assertEqual(lane.status(key)["status"], "queued")
        lane.cancel(key)
        with mock.patch.object(bootstrap.subprocess, "Popen") as spawn:
            lane.run(*args)
        spawn.assert_not_called()
        self.assertEqual(lane.status(key)["status"], "cancelled")
        self.assertFalse(lane.busy())
        lane.close()
        with self.assertRaisesRegex(ValueError, "closing"):
            lane.start({"command": "doctor", "values": {}})

    def test_failed_dispatch_releases_the_single_worker_lane(self):
        lane = self.make_queue()
        workers = SimpleNamespace(Thread=mock.Mock(), Event=threading.Event)
        workers.Thread.return_value.start.side_effect = RuntimeError("Injected thread dispatch failure")
        with mock.patch.object(bootstrap, "threading", workers):
            with self.assertRaisesRegex(RuntimeError, "Injected thread dispatch failure"):
                lane.start({"command": "doctor", "values": {}})
        self.assertFalse(lane.busy())
        followup, _ = self.queue_without_worker(lane)
        self.assertEqual(lane.status(followup)["status"], "queued")

    def test_worker_failure_followed_by_cleanup_error_preserves_terminal_status(self):
        lane = self.make_queue()
        key, args = self.queue_without_worker(lane)
        failed_child = mock.Mock()
        failed_child.poll.side_effect = [OSError("Worker poll failed"), None]
        lane.renderer.engine.terminate_owned.side_effect = OSError("Owned process cleanup failed")
        with mock.patch.object(bootstrap.subprocess, "Popen", return_value=failed_child):
            lane.run(*args)
        status = lane.status(key)
        self.assertEqual(status["status"], "failed")
        self.assertIn("Worker poll failed", status["error"])
        self.assertIn("Owned process cleanup failed", status["error"])
        lane.renderer.engine.terminate_owned.assert_called_once_with(failed_child)
        self.assertFalse(lane.busy())
        self.queue_without_worker(lane)
        self.assertTrue(lane.busy())


class SharedLaneTests(unittest.TestCase):
    """Use production routes and inject only waiting workers to avoid timing-dependent encodes."""

    def test_tool_and_editor_exclude_each_other_on_the_same_loopback_server(self):
        folder = scratch("shared-lane")
        readiness = Queue()
        release_editor = threading.Event()
        threads = []

        def hold_tool(lane, key, _args):
            lane.update(key, status="running")
            signaled = lane.items[key]["event"].wait(8)
            lane.update(key, status="cancelled" if signaled else "failed")

        def hold_editor(state, data):
            fail_dispatch = data.get("fixture_dispatch_failure") is True
            key = "editor-dispatch-failure" if fail_dispatch else "held-editor"
            event = threading.Event()
            with state.lock:
                state.jobs[key] = {"id": key, "status": "queued" if fail_dispatch else "running", "cancel": event}
            if fail_dispatch:
                raise RuntimeError("Injected editor dispatch failure")

            def finish():
                complete = release_editor.wait(8)
                with state.lock:
                    state.jobs[key]["status"] = "complete" if complete else "failed"

            thread = threading.Thread(target=finish, daemon=True)
            threads.append(thread)
            thread.start()
            return {"id": key}

        argv = [
            "bootstrap.py", "--engine", str(ENGINE), "--web", str(ROOT / "desktop_web"),
            "--work", str(folder / "work"), "--data", str(folder / "data"), "--isolated",
        ]

        def boot():
            try:
                bootstrap.main()
            except Exception as error:
                readiness.put(error)

        def emit(line, **_kwargs):
            readiness.put(json.loads(line))

        with mock.patch.object(sys, "argv", argv), mock.patch.object(sys, "path", list(sys.path)), \
             mock.patch.dict(sys.modules, {"command_tools": command_tools}), mock.patch.dict(os.environ), \
             mock.patch.object(bootstrap, "print", emit, create=True), \
             mock.patch.object(bootstrap.ToolJobs, "run", hold_tool), mock.patch.object(renderer.State, "job", hold_editor):
            server_thread = threading.Thread(target=boot, daemon=True)
            server_thread.start()
            api = None
            try:
                hello = readiness.get(timeout=7)
                if isinstance(hello, Exception):
                    raise hello
                api = LocalAPI(hello)
                request = {"command": "doctor", "values": {}}
                tool = api.result("/api/desktop/tool-job", request)["id"]
                api.wait_status("/api/desktop/tool-job?id=" + tool, "running")
                self.assertIn("A tool is running", api.result("/api/start", {"kind": "render"}, status=400)["error"])
                self.assertIn("running", api.result("/api/desktop/tool-job", request, status=400)["error"])
                self.assertEqual(api.result("/api/desktop/tool-cancel", {"id": tool}), {"status": "cancelling"})
                api.wait_status("/api/desktop/tool-job?id=" + tool, "cancelled")
                edit = api.result("/api/start", {"kind": "render"})["id"]
                self.assertIn("running", api.result("/api/desktop/tool-job", request, status=400)["error"])
                release_editor.set()
                api.wait_status("/api/job?id=" + edit, "complete")
                dispatch = api.result("/api/start", {"kind": "render", "fixture_dispatch_failure": True}, status=400)
                self.assertIn("Injected editor dispatch failure", dispatch["error"])
                self.assertTrue(api.result("/api/job?id=editor-dispatch-failure", status=400)["error"])
                self.assertEqual(api.result("/api/job?id=" + edit)["status"], "complete")
                followup = api.result("/api/desktop/tool-job", request)["id"]
                api.result("/api/desktop/tool-cancel", {"id": followup})
                api.wait_status("/api/desktop/tool-job?id=" + followup, "cancelled")
            finally:
                release_editor.set()
                if api is not None:
                    self.assertEqual(api.result("/api/shutdown", {}), {"closed": True})
                server_thread.join(timeout=9)
                self.assertFalse(server_thread.is_alive())
                for thread in threads:
                    thread.join(timeout=1)
                    self.assertFalse(thread.is_alive())
                self.assertTrue(readiness.empty(), "The local server raised during teardown")
