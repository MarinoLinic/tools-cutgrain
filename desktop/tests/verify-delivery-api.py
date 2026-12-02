"""Exercise the delivery-review command through Video Tools' desktop job API."""

from hashlib import sha256
from pathlib import Path
import json
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from test_desktop_runtime import ENGINE, full_process

sys.path.insert(0, str(ENGINE / "tests"))
from test_delivery_review import DeliveryReviewTests


def completed_job(api, values, expected_state):
    request = {"command": "review-delivery", "values": values}
    key = api.result("/api/desktop/tool-job", request)["id"]
    deadline = time.monotonic() + 16
    while time.monotonic() < deadline:
        job = api.result("/api/desktop/tool-job?id=" + key)
        if job["status"] in {"complete", "failed", "cancelled"}:
            assert job["status"] == expected_state, job
            return job["report"]
        time.sleep(.075)
    raise AssertionError("Desktop delivery review did not return a terminal result")


def main():
    scratch = Path(sys.argv[1]).resolve()
    scratch.mkdir(parents=True, exist_ok=False)
    plan_path, plan = DeliveryReviewTests().fixture(scratch)
    movie = scratch / "movie.mp4"
    report_path = scratch / "Delivery report.json"
    values = {"plan": str(plan_path), "encoded": str(movie), "output": str(report_path)}
    with full_process(scratch) as (api, _child):
        groups = api.result("/api/desktop/tools")["groups"]
        commands = [command for group in groups for command in group["commands"]]
        assert {"verify", "recover"} <= {command["id"] for command in commands}
        review = next(command for command in commands if command["id"] == "review-delivery")
        assert review["label"] == "Verify a narrated delivery"
        assert {field["id"]: field["required"] for field in review["fields"]} == {
            "plan": True, "encoded": True, "output": False,
        }
        passed = completed_job(api, values, "complete")
        assert passed["exit_code"] == 0
        row, = passed["results"]
        assert row["status"] == "passed"
        assert row["decoded_frames"] == 30
        assert row["fps"] == 10
        assert row["width"] == 160 and row["height"] == 96
        voice = [window for window in row["windows"] if window["kind"] == "voice"]
        assert len(voice) == 2
        assert all(window["correlation"] > .98 and abs(window["offset_ms"]) < 1 for window in voice)
        listen, = (window for window in row["windows"] if window["kind"] == "listen")
        assert listen["voice_rms"] == 0
        assert listen["encoded_rms"] > .01
        original = report_path.read_bytes()
        assert json.loads(original) == {key: value for key, value in row.items() if key != "files"}
        repeated = completed_job(api, values, "failed")
        assert repeated["exit_code"] != 0
        assert "already exists" in repeated["results"][0]["error"]
        assert report_path.read_bytes() == original
        unsupported = api.result("/api/desktop/tool-job", {
            "command": "review-delivery", "values": {**values, "overwrite": True},
        }, status=400)
        assert "overwrite" in unsupported["error"]
        assert report_path.read_bytes() == original

        plan["total_frames"] = 31
        plan["windows"][0]["reference_start"] = .23
        plan["windows"][1]["start"] = .7
        plan["windows"][1]["end"] = 1.5
        mismatched_plan = scratch / "Mismatched plan.json"
        mismatched_plan.write_text(json.dumps(plan), encoding="utf-8")
        failed = completed_job(api, {
            **values, "plan": str(mismatched_plan), "output": str(scratch / "Mismatched delivery.json"),
        }, "failed")
        assert failed["exit_code"] == 1
        mismatch, = failed["results"]
        assert mismatch["status"] == "violations"
        assert "Expected 31 decoded frames, found 30" in mismatch["findings"]
        assert abs(mismatch["windows"][0]["offset_ms"]) > 20
        assert "Narration is present in the listening gap" in mismatch["windows"][1]["findings"]
        assert report_path.read_bytes() == original
    receipt = {
        "desktop_commands": len(commands),
        "decoded_frames": row["decoded_frames"],
        "fps": row["fps"],
        "voice_windows": [
            {"correlation": window["correlation"], "offset_ms": window["offset_ms"]} for window in voice
        ],
        "listening_gap_voice_rms": listen["voice_rms"],
        "listening_gap_encoded_rms": listen["encoded_rms"],
        "protected_report_sha256": sha256(original).hexdigest(),
        "existing_output_preserved": True,
        "overwrite_flag_rejected": True,
        "mismatch_measured_offset_ms": mismatch["windows"][0]["offset_ms"],
        "mismatch_detected_missing_frame_and_narration_in_gap": True,
        "clean_backend_exit": True,
    }
    (scratch / "native-delivery-api.json").write_text(json.dumps(receipt, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(receipt))


if __name__ == "__main__":
    main()
