# Audit record

base-commit: 26279870127270dc05aeab010b716c34cb665558
python-version: 3.12.3
suite-command: bash scripts/test_docker.sh
id-format: unittest-verbose
runs: 3
ci-command: context.yml: python3 scripts/check_context.py
ci-command: context.yml: python3 scripts/secret_guard.py --tracked
ci-command: context.yml: python3 scripts/secret_guard.py --range "$BASE_SHA..$HEAD_SHA"
ci-command: context.yml: python3 scripts/secret_guard.py --tracked
ci-command: context.yml: python3 scripts/secret_guard.py --range "$BASE_SHA..$HEAD_SHA"
ci-command: context.yml: python3 scripts/check_context.py
ci-command: context.yml: python3 scripts/plan_preflight.py --all
ci-command: context.yml: bash scripts/test_docker.sh
run-1-seconds: 54.9
run-1-exit: 0
run-1-ids: 64
run-1-id-hash: 9c1f2b46df26352b
run-2-seconds: 43.3
run-2-exit: 0
run-2-ids: 64
run-2-id-hash: 9c1f2b46df26352b
run-3-seconds: 43.5
run-3-exit: 0
run-3-ids: 64
run-3-id-hash: 9c1f2b46df26352b
report-split: no
median-seconds: 43.5
ids-equal: yes
result: pass

## Notes

- Tests that hosted CI does not run: none. The workflow `context.yml` runs `bash scripts/test_docker.sh`, which runs `python -m unittest discover -s tests -v` in the image.
- Commands that could not run on the host: none. A direct `docker info` and `docker version` call was denied by the agent allowlist. The suite command ran through Docker without error in all three runs.
- Host-side command without Docker: none declared. A host has `ffmpeg` and `ffprobe`, but the MCP library on the host comes from the venv of another repository and is not pinned for this one. `python3 -m unittest discover -s tests` was not measured as a level for that reason.
- This record replaces the first audit (55 IDs, `report-split: yes`). The Declare step wrote the runner report to its own file in `scripts/test_docker.sh`. The new parity test adds 9 IDs (3 of them skip in the image, which omits `test-levels.toml`). The first audit has 55 IDs, so the new list is 55 plus 9.
