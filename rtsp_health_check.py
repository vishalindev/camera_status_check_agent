#!/usr/bin/env python3
"""RTSP camera health checker with Microsoft Teams webhook reporting.

Input CSV columns:
- CameraID
- CameraIP
- ServiceTypeURL
- Username
- Password

Behavior:
- Tries each camera 5 times.
- PASS/healthy when all 5 attempts succeed.
- DOWN when all 5 attempts fail.
- UNSTABLE for mixed results.
- Sends summary to a Teams incoming webhook.
"""

from __future__ import annotations

import argparse
import csv
import json
import subprocess
import sys
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from typing import Iterable


DEFAULT_ATTEMPTS = 5


@dataclass
class CameraRow:
    camera_id: str
    camera_ip: str
    service_type_url: str
    username: str
    password: str


@dataclass
class CameraResult:
    camera_id: str
    attempts: int
    success_count: int
    fail_count: int
    status: str
    rtsp_url: str



def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Check RTSP camera health and send Teams report")
    parser.add_argument("--csv", required=True, help="Path to CSV with camera connection details")
    parser.add_argument(
        "--webhook-url",
        default="",
        help="Microsoft Teams incoming webhook URL (or set TEAMS_WEBHOOK_URL env manually)",
    )
    parser.add_argument("--attempts", type=int, default=DEFAULT_ATTEMPTS, help="Connection attempts per camera")
    parser.add_argument(
        "--ffprobe-timeout",
        type=int,
        default=10,
        help="Timeout in seconds for each ffprobe attempt",
    )
    return parser.parse_args()



def read_cameras(csv_path: str) -> list[CameraRow]:
    required = {"CameraID", "CameraIP", "ServiceTypeURL", "Username", "Password"}
    cameras: list[CameraRow] = []

    with open(csv_path, newline="", encoding="utf-8") as fp:
        reader = csv.DictReader(fp)
        if reader.fieldnames is None:
            raise ValueError("CSV is missing header row")
        missing = required - set(reader.fieldnames)
        if missing:
            raise ValueError(f"CSV missing required columns: {', '.join(sorted(missing))}")

        for row in reader:
            cameras.append(
                CameraRow(
                    camera_id=(row.get("CameraID") or "").strip(),
                    camera_ip=(row.get("CameraIP") or "").strip(),
                    service_type_url=(row.get("ServiceTypeURL") or "").strip(),
                    username=(row.get("Username") or "").strip(),
                    password=(row.get("Password") or "").strip(),
                )
            )

    return cameras



def build_rtsp_url(camera: CameraRow) -> str:
    service = camera.service_type_url.strip()
    username = urllib.parse.quote(camera.username, safe="")
    password = urllib.parse.quote(camera.password, safe="")
    auth = ""
    if camera.username or camera.password:
        auth = f"{username}:{password}@"

    if service.startswith("rtsp://"):
        parsed = urllib.parse.urlsplit(service)
        host = parsed.hostname or camera.camera_ip
        if not host:
            raise ValueError(f"Missing host/IP for CameraID={camera.camera_id}")
        port = f":{parsed.port}" if parsed.port else ""
        userinfo = auth if auth else (f"{parsed.username}:{parsed.password}@" if parsed.username else "")
        path = parsed.path or ""
        query = f"?{parsed.query}" if parsed.query else ""
        fragment = f"#{parsed.fragment}" if parsed.fragment else ""
        return f"rtsp://{userinfo}{host}{port}{path}{query}{fragment}"

    if not camera.camera_ip:
        raise ValueError(f"Missing CameraIP for CameraID={camera.camera_id}")

    if service and not service.startswith("/"):
        service = f"/{service}"

    return f"rtsp://{auth}{camera.camera_ip}{service}"



def check_rtsp(rtsp_url: str, timeout_s: int) -> bool:
    cmd = [
        "ffprobe",
        "-v",
        "error",
        "-rtsp_transport",
        "tcp",
        "-stimeout",
        str(timeout_s * 1_000_000),
        "-select_streams",
        "v:0",
        "-show_entries",
        "stream=codec_name",
        "-of",
        "csv=p=0",
        rtsp_url,
    ]
    try:
        result = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout_s + 2)
    except (subprocess.TimeoutExpired, FileNotFoundError):
        return False

    return result.returncode == 0 and bool(result.stdout.strip())



def evaluate_camera(camera: CameraRow, attempts: int, timeout_s: int) -> CameraResult:
    rtsp_url = build_rtsp_url(camera)
    success = 0

    for _ in range(attempts):
        if check_rtsp(rtsp_url, timeout_s):
            success += 1

    if success == attempts:
        status = "HEALTHY"
    elif success == 0:
        status = "DOWN"
    else:
        status = "UNSTABLE"

    return CameraResult(
        camera_id=camera.camera_id,
        attempts=attempts,
        success_count=success,
        fail_count=attempts - success,
        status=status,
        rtsp_url=rtsp_url,
    )



def build_report(results: Iterable[CameraResult]) -> tuple[str, list[str]]:
    results = list(results)
    down_ids = [r.camera_id for r in results if r.status == "DOWN"]
    healthy_count = sum(1 for r in results if r.status == "HEALTHY")
    unstable_count = sum(1 for r in results if r.status == "UNSTABLE")

    lines = [
        "RTSP Camera Health Report",
        f"Total cameras: {len(results)}",
        f"Healthy: {healthy_count}",
        f"Unstable: {unstable_count}",
        f"Down: {len(down_ids)}",
        "",
        "Per-camera results:",
    ]
    for r in results:
        lines.append(
            f"- CameraID={r.camera_id} | Status={r.status} | Success={r.success_count}/{r.attempts}"
        )

    lines.extend(["", f"Non-working camera IDs (all attempts failed): {', '.join(down_ids) if down_ids else 'None'}"])
    return "\n".join(lines), down_ids



def send_to_teams(webhook_url: str, message: str) -> None:
    if not webhook_url:
        print("No Teams webhook URL provided. Skipping webhook send.", file=sys.stderr)
        return

    payload = {"text": message}
    data = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(
        webhook_url,
        data=data,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=15) as response:
            response.read()
    except urllib.error.URLError as exc:
        print(f"Failed to send Teams webhook: {exc}", file=sys.stderr)



def main() -> int:
    args = parse_args()

    try:
        cameras = read_cameras(args.csv)
    except Exception as exc:  # noqa: BLE001
        print(f"Failed to read cameras CSV: {exc}", file=sys.stderr)
        return 1

    if not cameras:
        print("No cameras found in CSV", file=sys.stderr)
        return 1

    results: list[CameraResult] = []
    for camera in cameras:
        try:
            result = evaluate_camera(camera, attempts=args.attempts, timeout_s=args.ffprobe_timeout)
        except Exception as exc:  # noqa: BLE001
            print(f"Camera {camera.camera_id}: evaluation error: {exc}", file=sys.stderr)
            result = CameraResult(
                camera_id=camera.camera_id,
                attempts=args.attempts,
                success_count=0,
                fail_count=args.attempts,
                status="DOWN",
                rtsp_url="",
            )
        results.append(result)

    report, down_ids = build_report(results)
    print(report)
    send_to_teams(args.webhook_url, report)

    return 0 if not down_ids else 2


if __name__ == "__main__":
    raise SystemExit(main())
