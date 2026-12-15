# Audit record

base-commit: 9f7b1c2f55a3b2aee9fd2b85587039c3134b0784
python-version: 3.12.3
suite-command: bash scripts/test_docker.sh
id-format: unittest-verbose
runs: 3
ci-command: context.yml: python3 scripts/check_context.py
ci-command: context.yml: python3 scripts/secret_guard.py --tracked
ci-command: context.yml: python3 scripts/secret_guard.py --range "$BASE_SHA..$HEAD_SHA"
ci-command: context.yml: python3 scripts/plan_preflight.py --all
ci-command: context.yml: bash scripts/test_docker.sh
run-1-seconds: 53.6
run-1-exit: 0
run-1-ids: none
run-1-id-hash: none
run-2-seconds: 44.8
run-2-exit: 0
run-2-ids: none
run-2-id-hash: none
run-3-seconds: 44.9
run-3-exit: 0
run-3-ids: none
run-3-id-hash: none
report-split: yes
report-split-action: the Declare step writes the runner report to its own stream, with the same discovery and exit status
collect-refused: inventory does not match the suite summary: tests parsed 45, summary 55
collect-refused: inventory does not match the suite summary: tests parsed 45, summary 55
collect-refused: inventory does not match the suite summary: tests parsed 45, summary 55
median-seconds: 44.9
ids-equal: unknown
result: fail (ids not read)

## Notes

- Tests that hosted CI does not run: none. The workflow `context.yml` runs `bash scripts/test_docker.sh`, which runs `python -m unittest discover -s tests -v` in the image.
- Commands that could not run on the host: none. A direct `docker info` and `docker version` call was denied by the agent allowlist. The suite command ran through Docker without error in all three runs.
- Host-side command without Docker: not measured. `scripts/test_docker.sh` shows that the suite is `python -m unittest discover -s tests -v`. The tests may need `ffmpeg` and `ffprobe` on the host. `f02-declare` must check this before it adds a `regression` level.
- The tool reports `report-split: yes`. `f02-declare` fixes the report and runs the audit again.
