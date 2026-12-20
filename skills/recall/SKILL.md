---
name: recall
description: Search past session transcripts (Claude Code, Codex incl. Codex as subagent, T3 Code, S3 Code) to recover details from earlier work on this or another project. Use this whenever the user refers to something from a previous session that isn't in the current context or project memory — "wie hatten wir das damals gelöst", "was war nochmal der Fehler bei…", "warum haben wir X verworfen", "das hatten wir doch schon mal", "weißt du noch…", "like last time" — or when you're about to re-investigate a problem that smells like it was already solved before. Requires the dream skill (it reuses its transcript reader).
compatibility: Needs the dream skill installed next to this one (../dream/scripts/collect_transcripts.py) and python3.
---

# Recall

Memory holds what was judged important; transcripts hold everything else. When a detail you need isn't in CLAUDE.md or the memory notes, search the transcripts instead of guessing, re-deriving, or asking the user to repeat themselves.

## How

The search uses the dream skill's collector: `../dream/scripts/collect_transcripts.py`, relative to the folder of this SKILL.md (the dream skill is installed next to this one in every agent). Run it from the project root:

```bash
python3 <this skill's folder>/../dream/scripts/collect_transcripts.py --search "ConnectionTimeout"
```

- Searches all history of the current project by default, newest sessions first, case-insensitive.
- Use distinctive words that would actually have appeared in the session: class or file names, error text, feature names, tool names. Meta words ("discussed", "yesterday") won't match anything. If the first search misses, try synonyms and, when sessions mix languages, the same words in the other language.
- `--regex` for patterns, `--days N` to limit to recent work, `--max-hits N`, `--context N` for more surrounding text.
- `--all-projects` when the answer might live in another project ("how did I do this in the other project?").
- A hit shows the session id. To read the surrounding conversation, open that session: `--show <id or prefix>`. Read one or two sessions, not everything.

## Using what you find

- Transcripts are history, not truth. Something decided three weeks ago may have been reverted since — check against the current code before acting on it, and say when the evidence is old.
- Keep track of who said what: the user's decisions are different from your own earlier suggestions, and a plan in a transcript isn't proof it was carried out.
- Answer naturally and mention briefly which session it came from (date + title) so the user can verify.
- If what you found is something future sessions will keep needing, it probably belongs in project memory; mention that it's a candidate for the next dream rather than restructuring memory mid-task.
- Secrets in transcripts are redacted in the output. Don't try to recover them.
