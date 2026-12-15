#!/usr/bin/env bash
# Run me when: I want to build the image and run the Docker checks for ffmpeg-mcp.
set -euo pipefail

repo_root=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)
run_dir=$(mktemp -d "${TMPDIR:-/tmp}/ffmpeg-mcp-test.XXXXXXXX")
run_name=${run_dir##*/}
image="ffmpeg-mcp-test:${run_name##*.}"

cleanup() {
    docker image rm "$image" >/dev/null 2>&1 || true
    rmdir -- "$run_dir"
}
trap cleanup EXIT

docker build --tag "$image" "$repo_root"
# The runner report goes to its own file and prints after the suite. Logs of
# the tests then cannot mix with the report rows. Discovery, verbosity and the
# exit status are the same as for `python -m unittest discover -s tests -v`.
container_script=$(cat <<'SH'
report=/tmp/unittest-report.txt
rc=0
python -c '
import unittest

class Runner(unittest.TextTestRunner):
    def __init__(self, **kwargs):
        kwargs["stream"] = open("/tmp/unittest-report.txt", "w", buffering=1)
        super().__init__(**kwargs)

unittest.main(module=None, testRunner=Runner,
              argv=["python -m unittest", "discover", "-s", "tests", "-v"])
' || rc=$?
test ! -f "$report" || cat "$report" >&2
test "$rc" -eq 0 || exit "$rc"
python scripts/check_context.py /app
SH
)
docker run --rm --name "$run_name" --network none "$image" sh -ec "$container_script"
