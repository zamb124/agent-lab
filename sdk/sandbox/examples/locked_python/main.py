import json
import sys
from pathlib import Path

sys.path.insert(0, "vendor/boltons-25.0.0-py3-none-any.whl")
from boltons.strutils import slugify

request = json.load(sys.stdin)
print(json.dumps({
    "slug": slugify(request["args"]["text"]),
    "boot": Path("/proc/sys/kernel/random/boot_id").read_text().strip(),
}))
