# Memory index

<!-- IMMUTABLE HEADER: do not edit the text above the BEGIN marker. -->

This folder holds memories for agents. Humans read `docs/` instead.

- Record findings that cost time to reproduce. Give each topic one file.
- Each file starts with front matter: `gist: "Read me when: <situation>"`.
- Record a short finding. Keep raw logs outside the repository.
- State the date, the observation, and the conditions. Note when the finding can become obsolete.
- Edit the existing file for a topic. Do not add a second file for the same topic.
- **Do not put PII, secrets, keys, tokens, passwords, personal paths or private host names in a memory**, because Git tracks memory files and they can become public.
- Write in Simplified Technical English (ASD-STE100).
- This file is generated. Run `python3 scripts/build_indexes.py` after any change. Do not edit the list below by hand.

Read the list. Open only the files whose gist matches your task.

<!-- BEGIN GENERATED INDEX -->

* [test-ci-coverage.md](./test-ci-coverage.md)
  Read me when: you change test fixtures, assertion ownership or the full test gate.

<!-- END GENERATED INDEX -->
