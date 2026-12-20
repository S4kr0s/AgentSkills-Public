# Agent skills (public)

Skills for coding agents: Claude Code, Codex, Antigravity, OpenCode, Cursor and Mistral Vibe all read the same `SKILL.md` format. A skill is a folder with a `SKILL.md` (YAML frontmatter with `name` and `description`, then the instructions) and optional `scripts/` or `references/` next to it.

## Rules for edits

- Write skills agent-agnostic: refer to files next to the `SKILL.md` by relative path, not by an agent's install path. Name tools by what they do and give the per-agent route where it differs.
- No personal data, secrets, tokens, machine paths or private project names.
- No agent or model attribution in commits or PRs.
