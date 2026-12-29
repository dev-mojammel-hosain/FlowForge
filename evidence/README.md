# Evidence

One directory per batch: `evidence/Bnn/`.

Each directory holds:

- `verification.json` — written by `npm run verify -- Bnn` only after every
  registered check passes for the current run token. It records the batch, the
  run token, the commands, exit codes, test counts and declared assertions.
- `summary.md` — the short handoff: scope, changed paths, commands with results,
  sanitized manual evidence, known limitations and the next handoff.

Rules:

- Sanitized reports are tracked in Git.
- Raw recordings, screenshots with customer data, private media, `.env` files,
  model weights, caches and test databases stay out of Git. `.gitignore` blocks
  `evidence/**/raw/`, `evidence/**/private/` and media extensions.
- Manual observations need a recorded, sanitized artifact, and a human must sign
  for anything that depends on human judgement. A script never signs for a
  person and no check is stubbed or weakened.
- Fixtures used to prove the verification protocol live in the OS temp
  directory, never in this folder.
