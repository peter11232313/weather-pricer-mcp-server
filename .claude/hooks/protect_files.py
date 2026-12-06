"""Claude Code hook: block edits to .env files."""

import json
import sys

data = json.load(sys.stdin)
path = data.get("tool_input", {}).get("file_path", "")
name = path.replace("\\", "/").lower().rsplit("/", 1)[-1]  # Windows paths use backslashes

if name == ".env" or name.startswith(".env."):
    print(f"Blocked: {path} is protected", file=sys.stderr)
    sys.exit(2)
sys.exit(0)
