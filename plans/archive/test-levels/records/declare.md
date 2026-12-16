---
gist: "Read me when: you need the proof that test-levels.toml was declared, validated and checked at the full level in this repository."
---

# Declare record

runner-commit: 4f353ef18f656c9edae0e703148a8f85d02a75aa
validator: ok
full-level: passed
ids-equal-to-audit: yes
verdict: fresh
regression: none

## Notes

- Checked head: `3ad107ea40d5`, tree `21bf7aac50b0`. The full check ran 4 commands in 51.4 s. The suite command took 51.0 s.
- `<runner>/lib/levels.py validate test-levels.toml` printed `levels: ok test-levels.toml`.
- `<runner>/lib/checkpoint.py check . test-levels <scratch>/rt/test-levels 3ad107e --level full` ended with `CHECK PASSED`.
- `<runner>/lib/suite_ids.py compare` of the audit IDs and the check IDs printed `equal: 64 IDs before, 64 IDs after`.
- `<runner>/lib/evidence.py status . test-levels <scratch>/rt/test-levels` printed `verdict fresh`.
- Regression level: none. The tests need `ffmpeg` and the pinned MCP library. A host without the image has neither as a pinned part of this repository. The full suite takes about 45 s, so a second level gives little.
- Report split: `scripts/test_docker.sh` now writes the runner report to its own file in the container and prints it after the suite. Discovery, verbosity, exit status and the outer command are the same.
- The new parity test is found by test discovery. The image omits `test-levels.toml`, so its three declaration checks skip there. They run on the host with `python3 tests/test_levels_parity.py`. The audit was run again after the test was added, so its 64 IDs include the test.
- Skipped: hosted CI on the exact head (not run here). Next check: the pull request run of `context.yml`.
