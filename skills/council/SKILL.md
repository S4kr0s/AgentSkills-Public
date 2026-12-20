---
name: council
description: Ask a council of three strong delegate models from different providers (Gemini, Claude and GPT, one strong current model each) to review or give feedback on the request, then summarize, fix and re-review until they are satisfied. Use whenever the user's prompt contains the word "council" (for example "council review this", "ask the council", "with council"), also with models named next to it ("council with opus and gpt-6.3-astra").
---

# Council

Get three independent opinions on the request from strong models of different providers. A council is usually for review and feedback, not for doing the work.

## The delegates

One delegate per provider: Gemini (Antigravity), Claude and GPT (Codex). For each, pick that provider's strongest current model; do not hard-code a version from memory, model names change.

**Models the user names.** If the request names models or providers next to the trigger word ("council with opus and gpt-6.3-astra", "council, only gemini and gpt"), use those: a named model replaces that provider's default, and naming only some providers limits the council to them. Match each name to an id the harness or CLI lists. If a name matches nothing, ask instead of guessing.

**Newer models first.** Before you start any delegate, check every model you are about to use, named or default, against what its provider offers now (`orchestrator_capabilities`, `agy models`, Codex's or Claude's model list). If a newer iteration of that model's family exists (for example `gpt-6.4` while the council would run `gpt-6.3-astra`), start nothing: tell the user which model is outdated and which newer one is available, and ask them to switch to it (and to update the defaults below). Never swap a model silently. If the user then keeps the older model on purpose, run with it.

Defaults when the user names none:

- **GPT (Codex):** the strongest GPT model offered (for example `gpt-6.3-astra`), reasoning effort `medium`.
- **Claude:** the strongest Claude model offered (the starred/favorite Opus-class one), effort `high`.
- **Gemini (Antigravity):** the strongest Gemini model offered (the starred/favorite one), thought level `high`.

Pick the route by what your tools offer:
- **In T3 Code (or its fork S3 Code)** you have the `delegate_task` tool (named `mcp__t3-code__delegate_task` or `mcp__t3_code_direct__delegate_task` depending on the client). Use the T3 route for all three delegates, whichever provider runs this thread. Each delegate becomes a thread the user can open, and T3 handles each provider's sign-in.
- **Anywhere else** (Claude Code, Codex, Claude Desktop, no `delegate_task`) use the CLI route. It is not a fallback for T3.

### T3 route

1. Call `orchestrator_capabilities` once. For each provider take the `driverKind`, the model id and the id of its effort option (it differs per provider, e.g. `reasoningEffort` for Codex, `effort` for Claude, `thought_level` for Antigravity) and use only ids it lists; never guess. If a provider or model is not offered or `canRunChildTask` is false, report it in one line and continue with the available delegates. T3 forbids falling back to CLIs or native tools (Agent tool, `codex exec`, `agy`) for it.
2. In the same turn, start one `delegate_task` per delegate:
   - `task`: the brief (see Briefing). The child gets no history, so the brief must stand on its own. No secrets.
   - `title`: e.g. "Council R1: Gemini".
   - `role: "review"`, `interactionMode: "plan"`, `isolation: "shared"`, `mode: "async"`.
   - `target`: `{ driverKind, model, options: { <effort option id>: <effort> } }` with the ids from step 1.
   - Leave out `runtimeMode`: narrow modes pause for approval, they do not make a child read-only. The brief's read-only rule and plan mode do that.
3. Keep each `taskId` and thread id, then end your turn. T3 wakes you when the children finish; do not poll.
4. Each new round is a fresh `delegate_task` per delegate (title "Council R2: …"), so every review is an independent read.

### CLI route

Needs the provider CLIs you want on the council (`agy`, `claude`, `codex`), each signed in.

Find the current model ids first (`agy models`, `codex` model list or its docs); the ones below are examples.

1. **Gemini.** Antigravity CLI (`agy`) headless, always in plan mode. It reads the repo itself; plan mode keeps it from editing files or running modifying commands (tested: the default mode does write files and run shell, so never leave out `--mode=plan`, never add `--dangerously-skip-permissions`):
   ```bash
   cd <repo> && agy -p "<prompt>" --model gemini-4-neon-high --mode=plan --print-timeout 900s \
     </dev/null > <scratchpad>/council-gemini.md 2>&1
   ```
   `--add-dir <dir>` adds files outside the repo. Ignore any mention of an `implementation_plan.md` under `~/.gemini`. Everything it reads goes to Google: never point it at secrets, `.env` files or credentials. On `Authentication required`, the user must run `agy` in a terminal and sign in. The old `gemini` CLI no longer works with Google logins.
2. **Claude.** In Claude Code use the Agent tool with the strongest Claude model and `effort: "high"`, with an agent type without edit tools (for example `Plan`), or `general-purpose` told to stay read-only. Elsewhere: `claude -p "<prompt>" --model <opus id> --permission-mode plan </dev/null > <scratchpad>/council-claude.md 2>&1`.
3. **GPT.** Codex in its read-only sandbox:
   ```bash
   codex exec -m gpt-6.3-astra -c model_reasoning_effort="medium" -s read-only --ephemeral --skip-git-repo-check \
     -C <repo> -o <scratchpad>/council-gpt.md "<prompt>" \
     </dev/null > <scratchpad>/council-gpt.log 2>&1
   ```
   Read only the `-o` file; the log is for errors. Keep `</dev/null`: without it, codex in a background shell waits on stdin and never finishes.

Start all delegates in the same turn so they run in parallel. Run shell delegates in the background and wait for their completion notice; do not poll and do not block for more than 4 minutes.

If a delegate is unavailable, run the council with the others and say so in one line. Do not substitute a weak model.

## Briefing

Give each delegate the same brief:
- the request
- the relevant context: paths, the diff or how to get it (`git diff main...HEAD`), the ticket or acceptance criteria, and decisions already made
- what kind of answer you want

For review or feedback, keep their work read-only. Tell them not to edit files, commit or push. Ask for a short structured answer: blocking findings with `file:line`, notes, and, for a code review, a score out of 10.

Do not give them your own conclusions. You want independent reads.

## Collecting

Collect their responses and summarize:
- the useful findings, with who raised each one
- disagreements between delegates
- the recommended next steps

Check a finding against the code before acting on it. A delegate can be wrong with confidence.

## Rounds and scores

For a code review, ask each delegate for a score out of 10. Each full review pass is one round. A fresh review after fixes starts a new round.

If you agree with their recommendations, make the changes and request a fresh review after. Continue until all delegates are satisfied with the outcome.

Do not let repeated reviews result in scope creep. It is your job to fight to keep scope limited:
- Fix what is wrong with the change as asked.
- Decline new feature ideas, refactors of untouched code, and polish that a later round dreams up. Name them once as follow-ups instead.
- A delegate that keeps raising something you declined does not block. Note the disagreement and move on.

## Reporting

If the work ends in a pull request, put the results in the PR description. Add no agent or model attribution line to the PR.

```markdown
## Council review

Rounds: 2

| Delegate | Round 1 | Round 2 |
| --- | --- | --- |
| Gemini (<model>) | 6/10 | 9/10 |
| Claude (<model>) | 7/10 | 9/10 |
| GPT (<model>) | 8/10 | 10/10 |
```

- Leave out the row of a delegate that did not take part.
- If a delegate gives no score, write `no score`. Do not invent one.
- If the PR is already open, edit its description (`gh pr edit <n> --body-file …`). Do not post a comment for this.
- If there is no PR, put the same results in the final reply only.
