@AGENTS.md

## Claude Code
- For any feature, follow the /new-feature skill.
- Delegate review to `code-reviewer` before saying a task is done, if it changes code, tests, config
  or CI, or docs that report results or numbers. Skip it for other docs-only edits.
- Use plan mode for anything touching more than 3 files.
- At session start: read docs/PROGRESS.md and the current branch's spec before doing anything.
- Before ending a session or when I say "wrap up": update docs/PROGRESS.md (done / next / open
  questions) and commit.
- Write development difficulties, confusions, open questions and final decisions (with the
  rationale) to docs/DEVELOPMENT-LOG.md.
