---
gist: "Read me when: you need to shorten the ffmpeg_mcp test gate and preserve coverage."
---

# FFmpeg typed tool, native and stdio tests

Reduce repeated parsing, fixture construction and equivalent assertions where the measurements support it. Preserve the existing full test and release paths. The [goal](goal.md) specifies what must pass.

## Baseline at 9db251f8e84d03359196443328b5969e624f5e26

Default branch `main`. These entries come from the tracked tree. Confirm branch protection, exact checks, timings and the complete local inventory in step 01.

- [.github/workflows/context.yml](../../../.github/workflows/context.yml) runs on pull_request, push with jobs controls, check. Entry points include `python3 scripts/check_context.py`, `python3 scripts/secret_guard.py --tracked`, `python3 scripts/secret_guard.py --range "$BASE_SHA..$HEAD_SHA"`, `python3 scripts/plan_preflight.py --all`, `bash scripts/test_docker.sh`.

Measure repeated asset metadata reads, native probing and fixture extraction in `tests/test_core_workflows.py`, `tests/test_expanded_workflows.py` and `tests/test_tool_contract.py`. Share read-only input descriptions when arguments and bytes match, and give each conversion a fresh output directory. Compare duplicate wrapper assertions against their corresponding tool contracts.

Keep actual native-command behavior, optional encoder availability, time and duration checks, path and overwrite contracts, and `tests/test_stdio.py` as separate evidence. Keep the network-disabled Docker suite against the installed backend.

## Steps

| Step | Evidence | Depends on |
| --- | --- | --- |
| [01-baseline](steps/01-baseline.md) | Test inventory, timing and candidate duplicate list | None |
| [02-reuse](steps/02-reuse.md) | Assertion map, parser counts and fixture isolation | 01-baseline |
| [03-guidance](steps/03-guidance.md) | Maintenance instructions and review decisions | 02-reuse |
| [04-verify](steps/04-verify.md) | Coverage, workflow parity and full gate results | 03-guidance |

## References

- [Ralph runner efficiency](https://github.com/dullroar/ralph-looper/pull/29) and [template efficiency](https://github.com/dullroar/repo-template/pull/13) show fixture reuse, full discovery and verification on the exact candidate.
- [LOS performance](https://github.com/dullroar/reg-driven-los-poc/pull/12) describes the baseline, assertion map and common gate. `compliance_poc` local commit `94da1e6b6530eb492391865dff952a411560dfc6` is the source prototype for counting parses, protecting mutations and refreshing changed input.
- [Ralph review workflow](https://github.com/dullroar/ralph-looper/pull/28) and [template guidance](https://github.com/dullroar/repo-template/pull/12) describe the implementation order, fresh review, decisions and shortcut log.
