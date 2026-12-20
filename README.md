# Agent skills

Skills and one small tool for coding agents. Every skill is a plain folder with a `SKILL.md`, so the same copy works in Claude Code, Codex, Antigravity, OpenCode, Cursor and Mistral Vibe.

| Name | Kind | What it does | Needs |
| --- | --- | --- | --- |
| [council](skills/council/SKILL.md) | skill | Asks three strong models from different providers (Gemini, Claude, GPT) to review the request, then fixes and re-reviews until they agree. | T3 Code's `delegate_task`, or the `agy`, `claude` and `codex` CLIs |
| [dream](skills/dream/SKILL.md) | skill | Reads recent session transcripts and consolidates the project's memory notes against them. | python3 |
| [recall](skills/recall/SKILL.md) | skill | Searches past session transcripts for details from earlier work. | python3, the dream skill next to it |
| [agent-procs](tools/agent-procs) | tool | Lists and stops the background processes (dev servers, simulators, watchers) an agent session started. | python3, macOS |

Transcripts are read from Claude Code (`~/.claude/projects`), Codex (`~/.codex/sessions`) and T3 Code or its fork S3 Code (their SQLite stores, opened read-only). Sources that are not installed are skipped. The collector's `--mark-done` keeps one small state file per project in `~/.local/state/dream/`; nothing else is written outside the output folder.

## Install

Link (or copy) each skill folder into your agent's skills folder:

| Agent | Skills folder |
| --- | --- |
| Claude Code | `~/.claude/skills/<name>` |
| Codex, OpenCode, Cursor, Mistral Vibe | `~/.agents/skills/<name>` |
| Antigravity | `~/.gemini/config/skills/<name>` |

```bash
mkdir -p ~/.claude/skills ~/.local/bin
for s in skills/*/; do ln -s "$PWD/${s%/}" ~/.claude/skills/; done   # repeat per agent folder
ln -s "$PWD/tools/agent-procs" ~/.local/bin/agent-procs
```

Keep `dream` and `recall` side by side: recall runs dream's transcript reader.

## License

MIT, see [LICENSE](LICENSE).
