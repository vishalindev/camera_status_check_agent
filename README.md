## RTSP Camera Status Check

This script checks RTSP feeds using CSV input with these headers:

- `CameraID`
- `CameraIP`
- `ServiceTypeURL`
- `Username`
- `Password`

It tries each camera 5 times (default):

- `HEALTHY`: all attempts connected
- `DOWN`: all attempts failed
- `UNSTABLE`: mixed success/failure

After checks, it prints a report and can send it to a Microsoft Teams webhook.

## Usage

```bash
python3 rtsp_health_check.py --csv cameras.csv --webhook-url "https://..."
```

Optional flags:

- `--attempts 5`
- `--ffprobe-timeout 10`

Exit code:

- `0` when no camera is DOWN
- `2` when one or more cameras are DOWN
- `1` for input/runtime errors

## CSV Example

```csv
CameraID,CameraIP,ServiceTypeURL,Username,Password
CAM-001,192.168.1.10,/Streaming/Channels/101,admin,admin123
CAM-002,192.168.1.11,rtsp://192.168.1.11:554/live/ch00_0,viewer,pass
```
