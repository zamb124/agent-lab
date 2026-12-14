import json
import os
import sys
from pathlib import Path

request = json.load(sys.stdin)
major, _, _ = map(int, request["args"]["version"].split("."))
print(json.dumps({
    "ok": major == 2,
    "state": request["state"],
    "boot": Path("/proc/sys/kernel/random/boot_id").read_text().strip(),
    "routes": len(Path("/proc/net/route").read_text().splitlines()) - 1,
    "source": Path("main.py").exists(),
    "writable": os.access(__file__, os.W_OK),
}))
