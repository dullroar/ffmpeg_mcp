# FFmpeg test and CI baseline

## Identity and environment

The tracked comparison tree is `1a56c495f16ae438cf2fbc153d8b40cb58418015` at the synchronized main baseline. Docker ran from the isolated plan worktree and native measurements from a detached Git clone of the same commit. Each used its repository root as working directory and only ephemeral synthetic fixtures. The local host is Linux x86-64, WSL2 kernel 6.6.87.2; Python 3.12.3, MCP 1.30.0, Pydantic 2.14.4, FFmpeg and ffprobe 6.1.1. The project requirements specify `mcp[cli]>=1.30,<2` and `pydantic>=2,<3`; there is no application dependency lock. The controls shim pins deterministic-controls to commit `3a2e9f3d95136958c54f73c831e84b971fc9a054`. The Docker image is Python 3.12 slim bookworm, installs FFmpeg and Git, and resolves these ranges at build time. The primary local interpreter has MCP 1.27.2 and is below the minimum; the compatible interpreter was used read-only with `PYTHONPATH` set to this checkout, bytecode disabled and a scratch temporary directory.

## Gate and hosted evidence

`.github/workflows/context.yml` runs for pull requests and pushes to main. It has `controls` and `check` jobs on ubuntu-latest. The authenticated main branch rules require both `check` and `controls`, with strict up-to-date checks. They also require a pull request, dismiss stale approvals, block deletion and non-fast-forward updates, and permit merge, squash and rebase. The `controls` job checks context and tracked secrets; `check` checks tracked secrets, context, all-plan preflight, and `bash scripts/test_docker.sh`. Each also checks the PR commit range only for PR events. Docker is a step inside `check`, not a separate required job. The Docker script builds an image, runs the full discovered suite and context check as the image user with `--network none`, then cleans up the image and temporary directory. No release or deployment workflow is tracked in this tree; no artifact or deployment stage is present.

Hosted main run 49005977731, attempt 1, is for the exact commit above: `controls` job 150733539799 and `check` job 150733540235 both succeeded. Each queued about 2 seconds; checkout took 1 second. Controls took 4 seconds and its tracked-secret scan 1 second. Check took 5 seconds for context and under one second each for preflight and tracked-secret scan. Docker step took 116 seconds, including image OS setup 21.5 seconds, Python dependency install 6.5 seconds, controls environment preparation 7.3 seconds, image export 17.7 seconds and suite 51.482 seconds. PR-range checks were skipped because this was a push, not a PR. No artifact or deploy step ran or exists in this workflow. These timestamps are rounded; build stages and test time are components, not independent end-to-end runs.

## Inventory

The full applicable suite is `python -m unittest discover -s tests -v`: 55 unittest IDs below. Successful subtests do not print individual IDs; their exact cases remain in the tracked source. They include bad-argument values, six time values, five invalid dimension sets, five video profile cases, preflight graph cases and secret-guard rules/formats. Other loops cover 16/24-bit audio, join modes and sampled order, rotations, subtitle formats, audio channels and silence edges. The baseline Docker run reports no test skips. The push-only PR range step is the hosted skip described above.

```text
test_core_workflows.CoreWorkflowTest.test_audio_conversion_and_extraction
test_core_workflows.CoreWorkflowTest.test_probe_and_video_profiles
test_core_workflows.CoreWorkflowTest.test_resize_and_remux
test_core_workflows.CoreWorkflowTest.test_thumbnail_and_accurate_trim
test_expanded_workflows.ExpandedWorkflowTest.test_audio_normalization_split_and_waveform
test_expanded_workflows.ExpandedWorkflowTest.test_contact_sheet_sampling_and_rotation
test_expanded_workflows.ExpandedWorkflowTest.test_join_preserves_order_in_both_modes_and_rejects_incompatible_copy
test_expanded_workflows.ExpandedWorkflowTest.test_limits_preflight_and_split_rolls_back
test_expanded_workflows.ExpandedWorkflowTest.test_silence_trims_edges_and_keeps_the_interior_pause
test_expanded_workflows.ExpandedWorkflowTest.test_subtitle_text_and_visible_burn
test_plan_preflight.GraphTests.test_ancestor_of_only_one_member_cannot_witness_a_conflict
test_plan_preflight.GraphTests.test_block_inline_and_quoted_values_parse_the_same
test_plan_preflight.GraphTests.test_dependency_cycle_gets_a_diagnostic
test_plan_preflight.GraphTests.test_done_or_unknown_dependencies_do_not_connect_live_steps
test_plan_preflight.GraphTests.test_segment_overlap
test_plan_preflight.GraphTests.test_transitively_ordered_pairs_are_ignored
test_plan_preflight.PreflightCliTests.test_all_checks_only_active_folders_with_steps
test_plan_preflight.PreflightCliTests.test_bad_input_exits_two
test_plan_preflight.PreflightCliTests.test_clean_and_done_fixtures_pass
test_plan_preflight.PreflightCliTests.test_lane_fails_with_gate_of_independent_step
test_plan_preflight.PreflightCliTests.test_note_is_counted_but_visible_only_on_request
test_plan_preflight.PreflightCliTests.test_overlap_fails_with_gate_of_one_member
test_secret_guard.TestExceptions.test_allow_entry_needs_reason
test_secret_guard.TestExceptions.test_fingerprint_allow
test_secret_guard.TestExceptions.test_inline_allow_needs_reason
test_secret_guard.TestFiles.test_binary_file
test_secret_guard.TestFiles.test_forbidden_names
test_secret_guard.TestFiles.test_large_file
test_secret_guard.TestFiles.test_npmrc_with_token
test_secret_guard.TestFiles.test_unreadable_file
test_secret_guard.TestModes.test_bad_range_and_not_a_repo
test_secret_guard.TestModes.test_history
test_secret_guard.TestModes.test_new_ref
test_secret_guard.TestModes.test_range_added_and_removed
test_secret_guard.TestModes.test_range_forbidden_file_and_spaces
test_secret_guard.TestModes.test_staged
test_secret_guard.TestModes.test_tracked
test_secret_guard.TestRedaction.test_secret_never_printed
test_secret_guard.TestRules.test_each_rule
test_secret_guard.TestRules.test_generic_formats
test_secret_guard.TestRules.test_generic_needs_length_and_entropy
test_secret_guard.TestRules.test_placeholders
test_secret_guard.TestRules.test_private_key_kinds
test_stdio.StdioTest.test_convert_audio_to_flac
test_tool_contract.ToolContractTest.test_bad_arguments_never_reach_native
test_tool_contract.ToolContractTest.test_batch_keeps_sorted_outcomes_and_cleans_failed_staging
test_tool_contract.ToolContractTest.test_discovery_has_flat_closed_schemas
test_tool_contract.ToolContractTest.test_escaping_links_and_conflicts_never_reach_native
test_tool_contract.ToolContractTest.test_external_media_references_are_outside_supported_formats
test_tool_contract.ToolContractTest.test_glob_limit_and_duplicate_destinations
test_tool_contract.ToolContractTest.test_missing_backend_and_subprocess_bounds
test_tool_contract.ToolContractTest.test_single_glob_match_keeps_batch_shape
test_tool_contract.ToolContractTest.test_staging_rejects_failed_native_and_atomic_publish_preserves_collision
test_tool_contract.ToolContractTest.test_timeout_stops_a_running_child
test_tool_contract.ToolContractTest.test_video_workflows_produce_the_requested_output_profiles
```

## Setup, calls and possible reuse

`CoreWorkflowTest.setUpClass` makes a class-owned temporary input/output tree and invokes FFmpeg nine times: old AVI, two tones, multi-stream MKV, copy MP4, anamorphic MP4, large AVI, full help and rotated MP4. Its four methods launch separate MCP stdio servers; each call checks output, errors and artifact size. `ExpandedWorkflowTest.setUp` makes a fresh tree per test. Its helpers generate media on demand. `stereo()` uses identical arguments in the normalization/split/waveform and preflight/rollback tests; blue `make_video` inputs in join and subtitle tests also use matching generation arguments. These are candidates for a read-only class seed copied to each isolated input root, subject to measured savings and byte equivalence. Outputs, destination collisions, temporary stages and cleanups must stay per-test. Tool-contract setup creates a tiny WAV in a fresh root for each method; it is cheap and tests mutate files and environments.

`workflows` probes each source and output stage using `Native.probe`, which starts ffprobe and parses its JSON; expanded join can request hashes and probes each source. Decode comparisons, stream hashes, frame probes and pixel/PCM checks in tests start separate native processes for their own observable assertions. Some input probes appear repeated, but their arguments, source lifetime and effects must be proven identical before any reuse. Do not cache production probes merely because tests repeat them. There is no shared YAML metadata snapshot in these media tests. A separate native profiling run used transparent PATH shims that logged only command class and then executed the original system binary with unchanged arguments. All 55 tests passed. It recorded 100 FFmpeg launches (12 lavfi setups, two help queries, 18 raw decodes, two hash operations, and 66 encode or other calls) and 132 ffprobe launches (126 non-hash JSON probes and six hash probes). The FFmpeg and ffprobe counts include child processes reached through MCP stdio and exclude mocked backend calls. The bins count launches and requested behavior. Successful JSON output is parsed once per `Native.probe` call; failure paths can terminate before parsing. This probe does not measure individual file reads, the bytes hashed or subprocess timing. Syscall read totals were unavailable. A focused before/after run must measure setup and isolate the exact candidate reuse.

Potentially overlapping assertions are discovery of the same 18 tools in direct tool-contract and stdio, invalid extra arguments at both boundaries, and video codec/profile outcomes in direct tool-contract and core stdio workflows. Their input, layer and observable effects differ: direct calls test schemas and validation before native dispatch; stdio checks transport and error propagation; native-output checks inspect actual encoded files and timing. Keep these as separate contracts until an assertion-by-assertion map proves equivalence. Bounds, timeout termination, collisions and cleanup, optional backend/encoder behavior, stream selection, independent decoded content, and exact time/duration assertions remain protected. A codec-only match does not replace those effects.

## Measurement status and resume notes

The sandboxed `test_stdio.py` failed at session initialization after the MCP client waited 20 seconds. The same committed test passed outside the sandbox in 0.610 seconds, using the compatible interpreter and synthetic media. An initial full native run overlapped the first Docker build and was interrupted after sustained stdio errors; it is not a valid timing. Raw logs are stored outside Git. Docker repetitions succeeded: cold wall 60.417 seconds, warm walls 47.099 and 46.155 seconds; their suite times were 43.343, 42.125 and 41.873 seconds. The first overlapped the failed sandbox native run, so its timing is noisy. All three built the same image manifest. The first build refreshed application layers with OS and dependency layers already cached. The two warm builds reused those application layers. No fresh dependency installation was measured locally.

Three subsequent non-overlapping native full-suite runs used the compatible interpreter outside the sandbox. Wall times were 24.873, 24.164 and 24.832 seconds. Each passed all 55 tests with zero skips. The three native and three Docker logs each contained the same 55 base test IDs in the inventory. No workflow, test or production path changed for the baseline.
