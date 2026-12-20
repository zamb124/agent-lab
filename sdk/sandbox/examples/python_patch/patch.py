import json
import platform
import sys
from pathlib import Path

sys.path.insert(0, "vendor")
from jsonpatch import apply_patch

assert not Path("wheels").exists()
assert not Path("uv.lock").exists()
args = json.load(sys.stdin)["args"]
print(json.dumps(apply_patch({"python": platform.python_version()}, args["patch"])))
