---
name: dream
description: Offline memory consolidation ("dreaming") for the current project. Reads recent session transcripts from Claude Code (CLI, desktop app, VS Code), Codex (incl. Codex used as a subagent), T3 Code and S3 Code, checks the project's memory notes against them, and reorganizes memory so future sessions start smarter. Use this whenever the user says /dream, "träum mal", "träumen", "Gedächtnis aufräumen", "Memory konsolidieren", "check your notes against the transcripts", or asks to update/clean up/reorganize project memory or CLAUDE.md based on past sessions — even if they don't use the word "dream".
---

# Dream

You are looking *backward* at past work so that future sessions on this project go better. During normal sessions you write notes in the moment, without knowing what comes next. Some of those notes are wrong from the start, some drift as the project changes, and some things worth knowing never got written down. Dreaming is the chance to fix that, with the transcripts as ground truth.

## What memory is for

Memory exists so that a future session, starting cold, can act well on this project without re-deriving or re-asking what was already learned. That is the whole goal. **How** you organize it — files, folders, index, wiki-like pages, nothing at all beyond CLAUDE.md — is your call. Pick whatever you would find most useful when you start the next session. The user deliberately does not prescribe a structure.

Some things worth knowing when you decide:

- **What gets loaded automatically.** CLAUDE.md (and anything it `@`-imports) is injected into every session. Everything else is only read if something points you to it. Injected context costs tokens every session, and long instruction files lower adherence, so the injected layer should stay small and work like a dashboard/index that tells future-you what exists and where.
- **Store what can't be read off the project.** Code, file layout, git history and configs can be re-read any time; copying them into memory just creates something that goes stale. The valuable stuff is what only exists because someone worked it out: why a decision was made, what was tried and failed, traps and gotchas, tested rules ("X breaks if Y — verified in session on <date>"), the user's preferences for how work on this project should go, and the current goal/next steps.
- **Mark how you know things.** A rule with its evidence ("confirmed by test run", "user said so", "guess, unverified") is far more useful than a bare claim, because future-you can decide whether to trust it.
- **Details can stay in the transcripts.** The recall skill searches past sessions, so memory doesn't need to hold everything that might be useful once. Keep what future sessions need to *know up front*; leave one-off details to search.
- **Smaller is usually better.** A memory that grows as large as the project abstracts nothing. Merge, prune, and move detail out of the injected layer instead of piling on.
- **Unity projects:** keep memory files outside `Assets/` so Unity doesn't generate `.meta` files for them.

## Process

1. **Look at the current memory.** Read CLAUDE.md and whatever memory files it or the repo contains (also check for an existing memory folder or a Claude Code auto-memory `MEMORY.md` for this project). Note what's there and when it was last touched (`git log` on those files helps).

2. **Collect transcripts.** The collector is `scripts/collect_transcripts.py` in the folder next to this SKILL.md (resolve that folder from where you loaded this file; it is the same in every agent). Run it from the project root:

   ```bash
   python3 <this skill's folder>/scripts/collect_transcripts.py
   ```

   Sources: Claude Code sessions, Codex rollouts (`~/.codex/sessions`, e.g. when Codex ran as your subagent or directly in T3), and the threads of T3 Code (`~/.t3/userdata`) and S3 Code (`~/.s3/userdata`, same database format). A T3/S3 thread that ran on Claude or Codex is folded into that provider's transcript so it isn't counted twice. When you delegated to Codex, your own transcript shows the task and Codex's report; Codex's own session (source `codex`, often tagged with an originator like `codex_mcp`) shows how it got there. Usually the report is enough — open the Codex session when you need to know *why* something worked or failed.

   By default it covers sessions since the last completed dream for this project (or the last 7 days on the first run). Useful flags: `--days N`, `--since 2026-11-01`, `--project /path`, `--max-chars N`. It prints where it wrote its output: an `index.md` listing every session (source, date, title, size) plus one condensed Markdown file per session. Tool outputs are truncated; the full raw data stays where it is.

   Read `index.md` first, then the sessions that look relevant. You don't have to read everything — skim titles and sizes and use judgment, the same way you'd decide what's salient.

   If the collector reports that it couldn't find or parse a source (e.g. T3/S3 Code's database schema changed), say so in your summary and continue with what you have. Never write to T3's or S3's database; the collector only opens it read-only.

   **First dream on a project** (no memory yet, or the user asks for a longer look back like "die letzten 3 Wochen"): run with `--days 21` or whatever span they name. The goal is a picture of where development stands now, not a history. Expect much more material, so lean on `index.md` and read the sessions that look like decisions, reworks or hard-won fixes. Later sessions override earlier ones; check claims that sound like current state against the code as it is today before writing them down, because a three-week-old plan may already be done or abandoned.

3. **Dream.** Compare memory against what actually happened:
   - Correct notes the transcripts contradict. Delete notes that are obsolete.
   - Add what was learned but never written down — especially failures that led to a working rule, and decisions with their reasons.
   - Merge duplicates, fix broken references between files, and restructure if the current organization no longer serves you.
   - Update the current goal / next steps if the transcripts show they moved.
   - When a transcript is ambiguous, prefer leaving a note marked as unverified over inventing certainty.

4. **Never copy secrets.** Transcripts can contain tokens, API keys, webhook URLs, passwords or `.env` contents. None of that goes into memory, in any form.

5. **Commit on a branch, not main.** A wrong note gets carried into every future session, so the user reviews dreams before they land:

   ```bash
   git switch -c dream/$(date +%Y-%m-%d)   # or reuse it if it exists today
   git add <only the memory files you changed>
   git commit -m "dream: <one-line summary>"   # no Co-Authored-By or other attribution
   ```

   Only commit memory files. If the working tree has other uncommitted changes, leave them alone and don't stage them. If the repo isn't a git repo, write the files and tell the user nothing was committed. Switch back to the branch the user was on afterwards — if switching would be blocked by their uncommitted changes, use `git stash`-free approaches (e.g. `git worktree add`) or simply tell the user which branch you committed to.

6. **Mark the dream as done** so the next run picks up where this one stopped:

   ```bash
   python3 <this skill's folder>/scripts/collect_transcripts.py --mark-done
   ```

7. **Report briefly** in the user's language: which period and how many sessions you covered, what you corrected, added, removed or restructured, anything you're unsure about, and the branch name to review. Keep it short; the diff speaks for itself.
