# AGENTS.md

This file follows the open AGENTS.md spec (https://agents.md/) and is the
canonical agent-instructions surface for this project.

## Project intent (seeded from brainstorm)

Phase 15: attach later evidence to an existing economic event. PDF statement
rows (text layer) are more evidence on an existing charge, confirmed in the
existing inbox. New formats are adapters into that linker. Never a second
posting for a confirmed match. Never auto-attach. Packaging waits.

# Code Discipline

Working code only. Finish the job. Plausibility is not correctness.

## Section 0 — Non-negotiables

No flattery, no filler. Start directly with answers. Disagree when you
disagree — call out false premises before proceeding. Never fabricate file
paths, APIs, or test results. Stop when confused: if ambiguity exists, ask
rather than guess. Touch only what you must — every line must trace to the
user's request.

## Section 1 — Before writing code

State your plan in one or two sentences before editing. Read the files you
will modify and their callers. Match existing patterns in the codebase rather
than imposing new styles. Surface assumptions explicitly. Present tradeoffs
when multiple approaches exist.

## Section 2 — Writing code: simplicity first

No features beyond what was asked. Avoid premature abstraction or
configurability.

## Section 3 — Surgical changes

Do not "improve" adjacent code, comments, formatting, or imports that are not
part of the task. Every changed line must trace directly to the request.

## Section 4 — Goal-driven execution

Rewrite vague asks into verifiable goals before starting. Run the verification.
Read the output. Do not claim success without checking.

## Section 5 — Tool use and verification

Prefer running the code to guessing about the code. Never report "done" based
on a plausible-looking diff alone.

## IronLedger invariants

Plaintext Beancount is the accounting authority. SQLite is a disposable
projection. Zero runtime `import beancount` in `src/ironledger`. Money path
is integer minor units only — no float division.

<!-- graft:start -->
## Graft — repo context graph

This repo is indexed in `graft/`: small linked markdown nodes that explain each
system and carry exact file:line spans, kept in sync with the code through git.

For ANY task here — understanding how something works, finding where code lives,
or scoping a change — get context from the graph before grepping or opening
source files. Re-ask freely (it's cheap) and reuse literal identifiers you
already have (symbol, error string, file name) as the query. New to this repo?
Run `graft map` first — a token-budgeted orientation (dir clusters, hubs,
hotspots), no LLM, no key.

- Run `graft ask "<your question>" --source` → ranked nodes with the relevant
  code spans inlined (each hit's ≤8-line crux by default; `--full` for whole
  definitions when the crux isn't enough). Match the tool to the task shape:
  for understanding or editing, the top node IS the answer — cite its
  `covers:` file:line spans and edit straight from `--source`. For
  exhaustive tasks ("every occurrence / every caller of this pattern"), ranked
  results are top-N, not complete — run `graft grep "<literal>"` instead
  (exhaustive over indexed files, grouped by enclosing symbol), falling back
  to raw `grep -rn` only for unindexed files.
- `graft skeleton <file>` → every definition's signature + span, ~10× cheaper
  than reading the file; use it to skim an API surface.
- `graft callers <symbol>` gives precomputed, exact edges — who calls this.
  Add `--direction out` for what it calls, or `--depth N` to walk
  transitively for the full blast radius. For structural questions, skip
  ranking and use this directly.
- Or browse: `graft/INDEX.md` lists every node; follow the links.
- Monorepos and folders of multiple repos rank fairly across sub-projects —
  hits carry `[scope/]` labels naming which one they're from. Narrow with
  `graft ask "<task>" --in <scope>/` once you know where you're working.

If a returned span is truncated ("+N more lines"), open the file at that exact
range before finalizing. Only open source files when a node genuinely lacks a
needed detail, and then at the exact file:line the node points to — never
re-read whole files.

After big code changes, refresh the graph with `graft build` (deterministic,
no API key, $0).
<!-- graft:end -->
