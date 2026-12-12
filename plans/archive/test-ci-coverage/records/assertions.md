# Assertion review

No test, assertion, or requirement is removed. The full inventory and gate ownership are in [baseline.md](baseline.md). The comparison used the four existing expanded workflow test IDs below, with their assertions unchanged. All run in local native unittest and in the network-disabled Docker suite, which is part of hosted `check`.

| Existing test and assertion group | Input and boundary | Retained owner and evidence |
| --- | --- | --- |
| `ExpandedWorkflowTest.test_join_preserves_order_in_both_modes_and_rejects_incompatible_copy`: input order, decoded color, geometry, duration, frame rate, codecs and conflicts | Synthetic clips; MCP stdio and native decode | Same test. Both comparison variants passed all four focused tests three times. |
| `ExpandedWorkflowTest.test_subtitle_text_and_visible_burn`: extracted subtitle text, selected stream, visible burn and invalid inputs | Synthetic clip and captions; MCP stdio and native decode | Same test; same focused evidence. |
| `ExpandedWorkflowTest.test_audio_normalization_split_and_waveform`: channel, PCM, waveform, range and limits | Synthetic stereo and other audio; MCP stdio and native decode | Same test; same focused evidence. |
| `ExpandedWorkflowTest.test_limits_preflight_and_split_rolls_back`: validation before dispatch, output bounds, cleanup and collision | Synthetic stereo; direct tool boundary and native output | Same test; same focused evidence. |

The direct tool discovery, argument validation, and profile checks overlap with stdio and core workflow checks in topic, but they observe different boundaries or effects. Keep both sides. Native timing, selection, decoded bytes, path and overwrite behavior, backend bounds, and stdio remain independent evidence. There is no assertion substitution and no removed-work mutation test to perform. R2 retains each existing assertion and the gate inventory in the baseline.

| Other retained test and assertion group | Input and boundary | Retained owner and consuming gates |
| --- | --- | --- |
| `ToolContractTest.test_discovery_has_flat_closed_schemas` and `StdioTest.test_convert_audio_to_flac`: tool names and schema or transport discovery | Direct MCP tool API versus a new stdio server | Each same-named test retains its own boundary. Local unittest and Docker/hosted `check`. |
| `ToolContractTest.test_bad_arguments_never_reach_native` and `StdioTest.test_convert_audio_to_flac`: invalid output format | Tiny WAV; direct mocked dispatch versus stdio error and no output | Both remain. Local unittest and Docker/hosted `check`. |
| `ToolContractTest.test_video_workflows_produce_the_requested_output_profiles` and `CoreWorkflowTest.test_probe_and_video_profiles`: video codecs | Different synthetic video inputs; direct call versus stdio and independent frame count | Both remain, including frame-count and native media assertions. Local unittest and Docker/hosted `check`. |
| `ToolContractTest.test_missing_backend_and_subprocess_bounds`, `test_timeout_stops_a_running_child`, and `test_staging_rejects_failed_native_and_atomic_publish_preserves_collision` | Missing backend, output and capture limits, actual child timeout, failed staging and race | Same tests retain negative and cleanup evidence. Local unittest and Docker/hosted `check`. |
| `CoreWorkflowTest.test_audio_conversion_and_extraction`, `test_resize_and_remux`, and `test_thumbnail_and_accurate_trim` | Native decoded PCM equality, stream hashes, pixel checks and time bounds | Same tests retain independent content and timing evidence. Local unittest and Docker/hosted `check`. |
| `ExpandedWorkflowTest.test_join_preserves_order_in_both_modes_and_rejects_incompatible_copy` | Multiple sources and copy-mode stream hash probes; decoded order and incompatible inputs | Same test retains the probe and outcome evidence. Local unittest and Docker/hosted `check`. |
