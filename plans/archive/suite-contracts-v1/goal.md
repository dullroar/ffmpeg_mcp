# FFmpeg suite contracts

## Ralph loop prompt

> Work on `suite-contracts-v1` in the assigned branch and worktree.
> Read `AGENTS.md`, [the plan](plan.md), [the requirements](spec.md)
> and your assigned step. Check callers before edits. Change only its
> listed paths and its evidence. Run the unchanged gate and commit.
> Record the command, result, date, revision and skips. Leave unfinished
> work in Resume notes. Record any external blocker and the next check.
> Use only synthetic inputs. Keep paths and private results out of Git.

## Goal

Let clients discover video frames and profiles on `ffmpeg`.
Keep native calls compatible. Verify one exact file for the next server.

## Done when

Both focused gates and the target full level succeed. Run without a
parent checkout. Verify the installed server without its plan folder.

## Out of scope

No peer edits, registry changes, new permissions, publication or removal
of originals. The parent owns live cross-server checks.
