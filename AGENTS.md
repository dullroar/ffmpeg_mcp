# Agent contract

This server uses FFmpeg for edits. For `ffmpeg.probe`, it uses ffprobe up
to 32 MiB and a separate PyAV process above that size. Check
`media.detection_partial` and the I/O report before comparing files.
The 1 GiB input limit still applies to edits.

## Media work

Prefer `ffmpeg_mcp` for local video or audio inspection, conversion, editing,
or previews. Choose a typed tool and check the measured results. Report
missing workflows with a concrete input and expected output. See the
[tool reference](docs/tool-reference.md) for the live arguments and limits.

## Standing rules

- Start work on a branch. Run plans in worktrees with their own branches. Keep runtime logs, locks,
  and usage records outside the repository.
- Write documents in Simplified Technical English. Use short sentences and consistent terms.
- Before changing this repository's structure, read [repo-template](https://github.com/dullroar/repo-template)
  and [ralph-looper](https://github.com/dullroar/ralph-looper). Account for their layout, plan format,
  generated indexes, worktree rules, and validation commands in the change.

<!-- BEGIN SHARED IMPLEMENTATION RULE -->
## Implementation rule

Before planning or changing code, confirm the need and trace the callers and data. Choose a solution in this order: existing repository code, standard library or platform features, installed dependencies, then a small complete implementation. Justify each new dependency, abstraction or option with a current requirement. Remove obsolete code when the contract permits it. Preserve security, accessibility, validation, error handling, correctness and effective tests.
<!-- END SHARED IMPLEMENTATION RULE -->

## Load context in this order

1. Read this file.
2. Read `README.md`, `docs/README.md`, `memory/AGENTS.md`, `plans/AGENTS.md`, and `scripts/AGENTS.md`.
3. Open only the entries whose descriptions, **Read me when**, **Read when**, or **Run me when** lines match the task.
4. For a large file, search its headings and read only the relevant ranges.
5. Stop loading when the decision, intended files, constraints and validation method are known.

User instructions take precedence over repository guidance. When sources conflict, prefer: user
instruction, this file, `docs/design/`, the named plan, domain documentation and references,
`memory/`, implementation and tests, historical notes.

## Context ownership

- Universal rules belong here.
- Architectural reasons belong in `docs/design/` (one premise per file).
- Non-obvious findings that cost time to discover belong in `memory/` (one topic per file; edit the existing topic, do not append a rival).
- Execution state belongs in `plans/`; deterministic automation in `scripts/`.
- Give each routed Markdown file a `gist` in its front matter. Start the gist with `Read me when:`
  or `Read when:`. Add a `Run me when:` line to each script.
- Run `python3 scripts/build_indexes.py` to update indexes. Edit only the hand-written parts of an index.

Do not duplicate a fact across layers. Correct its canonical source.

## Planned work (spec-driven)

- Work only on a named plan in `plans/<plan>/` or an explicitly identified off-plan task. Copy
  `plans/for-each-plan/` to start a plan. State the goal and loop prompt in `goal.md`, the approach
  in `plan.md`, and numbered requirements and protected checks in `spec.md`. Give each step its
  own file in `steps/` and list the requirements that it covers.
- After spec approval, continue routine work without further permission. Diagnose and fix failures within scope. Ask for a decision if requirements conflict, scope expands or an action exceeds the spec's authority.
- Every acceptance check in the spec is protected. Do not weaken, skip or delete a check. Escalate if a check cannot pass as written.
- Run steps in parallel only when they have no dependency on each other and their `touches` do not overlap. If unsure, run them in sequence. After parallel steps merge, run the spec's combined validation.
- A step is done only with recorded evidence. Report unavailable verification honestly. Record work
  that remains and any blocker under **Resume notes** so another agent can continue from the files.
- Retiring a rule, correcting documentation, and tolerating a known violation are different outcomes; record which one (see `plans/for-each-plan/spec.md`).

## Controls

- Do not weaken the controls. You may run the local checks at any time. CI runs them in all cases. Do not change or disable the controls, the pin (`scripts/controls-requirements.txt`), `controls.toml` or the workflows to make an unrelated task pass. The driver checks the gate and `touches` of each step. A change to the gate or a file outside `touches` fails the step. Send each piece of work to the cheapest executor that can do it, and let the gate decide if the work is done. The full policy is at https://github.com/dullroar/ralph-looper/blob/main/docs/routing.md.

## Test maintenance

See [test and CI maintenance](memory/test-ci-coverage.md) before changing test
fixtures, assertion ownership or the full gate.

## Validation

Run the smallest check that proves the change, then `python3 scripts/check_context.py` for any change to context files.

## Safety

Do not commit credentials, personal data, personal filesystem paths or sensitive record-level examples. Use placeholders and aggregate evidence. Do not push, publish, force-push or add a remote without authorization. When the user says "PR it" or runs `/prit`, that is authorization to push the current branch, open a PR, merge it and delete the merged branch (see `docs/prit.md`). It does not cover other branches, force-push or a new remote.
