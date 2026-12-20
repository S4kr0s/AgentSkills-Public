#!/usr/bin/env python3
"""Collect recent session transcripts for one project, for dreaming.

Sources:
  * Claude Code JSONL sessions in ~/.claude/projects/*/*.jsonl
    (CLI, desktop app Code tab, VS Code; T3 Code's Claude provider also writes here)
  * Codex rollouts in ~/.codex/sessions/**/rollout-*.jsonl ($CODEX_HOME honored),
    e.g. when Claude delegates to Codex as a subagent or T3 runs Codex directly
  * T3 Code's and S3 Code's SQLite stores (~/.t3/userdata/statev2.sqlite,
    ~/.s3/userdata/statev2.sqlite; same format). Opened read-only, never written.

Modes:
  (default)        write index.md + one condensed Markdown file per session (for dreaming)
  --search TEXT    search past transcripts (all time by default) and print hits with context
  --show ID        print one session's condensed transcript (id or id prefix from a hit)
  --mark-done      record that a dream finished, so the next run starts here
Only the Python standard library is used.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sqlite3
import subprocess
import sys
import tempfile
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path

HOME = Path.home()
CLAUDE_PROJECTS = HOME / ".claude" / "projects"
CODEX_SESSIONS = Path(os.environ.get("CODEX_HOME", HOME / ".codex")) / "sessions"
STATE_DIR = HOME / ".local" / "state" / "dream"
# T3 Code and its fork S3 Code share one SQLite format.
T3_APPS = [
    {"name": "T3 Code", "source": "t3-code", "tag": "T3",
     "dbs": [HOME / ".t3" / "userdata" / "statev2.sqlite", HOME / ".t3" / "userdata" / "state.sqlite"],
     "dirs": [HOME / "Library" / "Application Support" / "T3 Code",
              HOME / "Library" / "Application Support" / "T3 Code (Alpha)", HOME / ".config" / "t3-code"]},
    {"name": "S3 Code", "source": "s3-code", "tag": "S3",
     "dbs": [HOME / ".s3" / "userdata" / "statev2.sqlite", HOME / ".s3" / "userdata" / "state.sqlite"],
     "dirs": []},
]

TOOL_INPUT_LIMIT = 300
TOOL_RESULT_LIMIT = 500
DELEGATE_RESULT_LIMIT = 4000  # results of codex/subagent calls carry the actual findings
SECRET_PATTERNS = [
    re.compile(r"sk-[A-Za-z0-9_\-]{16,}"),
    re.compile(r"ghp_[A-Za-z0-9]{20,}"),
    re.compile(r"xox[abpr]-[A-Za-z0-9\-]{10,}"),
    re.compile(r"https://(?:ptb\.|canary\.)?discord(?:app)?\.com/api/webhooks/\S+"),
    re.compile(r"(?i)\b(api[_-]?key|token|secret|password|passwd)\b(\s*[:=]\s*)\S+"),
]


# ---------------------------------------------------------------- helpers

def redact(text: str) -> str:
    for pat in SECRET_PATTERNS:
        if pat.groups >= 2:
            text = pat.sub(lambda m: f"{m.group(1)}{m.group(2)}[REDACTED]", text)
        else:
            text = pat.sub("[REDACTED]", text)
    return text


def clip(text: str, limit: int) -> str:
    text = text.strip()
    return text if len(text) <= limit else text[:limit] + f" … [+{len(text) - limit} chars]"


def parse_ts(value) -> datetime | None:
    if value is None or value == "":
        return None
    if isinstance(value, (int, float)):
        v = float(value)
        if v > 1e12:  # milliseconds
            v /= 1000
        try:
            return datetime.fromtimestamp(v, tz=timezone.utc)
        except (OverflowError, OSError, ValueError):
            return None
    s = str(value).strip()
    if s.isdigit():
        return parse_ts(int(s))
    try:
        dt = datetime.fromisoformat(s.replace("Z", "+00:00"))
    except ValueError:
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def norm_path(p: str | Path) -> str:
    try:
        return str(Path(p).expanduser().resolve())
    except (OSError, RuntimeError):
        return str(p)


def under(path: str, root: str) -> bool:
    path, root = norm_path(path), norm_path(root)
    return path == root or path.startswith(root.rstrip("/") + "/")


def project_root(explicit: str | None) -> str:
    if explicit:
        return norm_path(explicit)
    try:
        out = subprocess.run(["git", "rev-parse", "--show-toplevel"],
                             capture_output=True, text=True, check=True)
        return norm_path(out.stdout.strip())
    except (subprocess.CalledProcessError, FileNotFoundError):
        return norm_path(os.getcwd())


def state_file(root: str) -> Path:
    return STATE_DIR / (hashlib.sha1(root.encode()).hexdigest()[:16] + ".json")


@dataclass
class Session:
    source: str
    session_id: str
    title: str = ""
    started: datetime | None = None
    ended: datetime | None = None
    lines: list[str] = field(default_factory=list)
    linked_ids: set[str] = field(default_factory=set)
    project: str = ""
    times: list[datetime] = field(default_factory=list)

    def add(self, ts: datetime | None, line: str):
        if ts:
            self.times.append(ts)
            self.started = min(self.started, ts) if self.started else ts
            self.ended = max(self.ended, ts) if self.ended else ts
        self.lines.append(line)


# ------------------------------------------------------------ Claude Code

_TOOL_NAMES: dict[str, str] = {}


def is_delegate(name: str) -> bool:
    n = (name or "").lower()
    return "codex" in n or n in ("task", "agent")


def render_content(content) -> str:
    if isinstance(content, str):
        return content
    parts = []
    for block in content or []:
        if not isinstance(block, dict):
            parts.append(str(block))
            continue
        kind = block.get("type")
        if kind == "text":
            parts.append(block.get("text", ""))
        elif kind == "tool_use":
            name = block.get("name") or ""
            if block.get("id"):
                _TOOL_NAMES[block["id"]] = name
            inp = json.dumps(block.get("input", {}), ensure_ascii=False)
            limit = DELEGATE_RESULT_LIMIT if is_delegate(name) else TOOL_INPUT_LIMIT
            parts.append(f"[tool: {name}] {clip(inp, limit)}")
        elif kind == "tool_result":
            res = block.get("content")
            if isinstance(res, list):
                res = " ".join(b.get("text", "") for b in res if isinstance(b, dict))
            err = " (error)" if block.get("is_error") else ""
            name = _TOOL_NAMES.get(block.get("tool_use_id", ""), "")
            limit = DELEGATE_RESULT_LIMIT if is_delegate(name) else TOOL_RESULT_LIMIT
            label = f"result from {name}" if is_delegate(name) else "result"
            parts.append(f"[{label}{err}] {clip(str(res or ''), limit)}")
        elif kind == "thinking":
            continue  # private reasoning, skip
        elif kind == "image":
            parts.append("[image]")
    return "\n".join(p for p in parts if p.strip())


def collect_claude(root: str, since: datetime, warnings: list[str]) -> list[Session]:
    sessions: list[Session] = []
    if not CLAUDE_PROJECTS.is_dir():
        warnings.append(f"Claude Code: {CLAUDE_PROJECTS} not found")
        return sessions
    for f in CLAUDE_PROJECTS.glob("*/*.jsonl"):
        try:
            if datetime.fromtimestamp(f.stat().st_mtime, tz=timezone.utc) < since:
                continue
        except OSError:
            continue
        sess = Session(source="claude-code", session_id=f.stem)
        belongs = False
        try:
            with f.open(encoding="utf-8", errors="replace") as fh:
                for raw in fh:
                    try:
                        rec = json.loads(raw)
                    except json.JSONDecodeError:
                        continue
                    cwd = rec.get("cwd")
                    if cwd and under(cwd, root):
                        belongs = True
                        sess.project = sess.project or cwd
                    if rec.get("type") == "summary" and rec.get("summary"):
                        sess.title = sess.title or rec["summary"]
                        continue
                    if rec.get("type") not in ("user", "assistant"):
                        continue
                    ts = parse_ts(rec.get("timestamp"))
                    if ts and ts < since:
                        continue
                    msg = rec.get("message") or {}
                    text = render_content(msg.get("content"))
                    if not text.strip():
                        continue
                    who = msg.get("role", rec["type"])
                    if rec.get("isSidechain"):
                        who += " (subagent)"
                    stamp = ts.strftime("%Y-%m-%d %H:%M") if ts else "?"
                    sess.add(ts, f"**{who}** · {stamp}\n{text}")
        except OSError as e:
            warnings.append(f"Claude Code: could not read {f}: {e}")
            continue
        if belongs and sess.lines:
            if not sess.title:
                users = [l.split("\n", 1)[-1] for l in sess.lines if l.startswith("**user")]
                first = next((u for u in users if not u.startswith("[")), users[0] if users else "")
                sess.title = clip(first.replace("\n", " "), 80)
            sessions.append(sess)
    return sessions


# ------------------------------------------------------------------ Codex

_CODEX_NOISE = ("<environment_context", "<user_instructions", "# AGENTS.md", "<permissions")


def collect_codex(root: str, since: datetime, warnings: list[str]) -> list[Session]:
    sessions: list[Session] = []
    if not CODEX_SESSIONS.is_dir():
        return sessions  # Codex not installed: nothing to report
    for f in CODEX_SESSIONS.rglob("rollout-*.jsonl"):
        try:
            if datetime.fromtimestamp(f.stat().st_mtime, tz=timezone.utc) < since:
                continue
            fh = f.open(encoding="utf-8", errors="replace")
        except OSError:
            continue
        sess, belongs = None, False
        with fh:
            for raw in fh:
                try:
                    rec = json.loads(raw)
                except json.JSONDecodeError:
                    continue
                kind, pl = rec.get("type"), rec.get("payload") or {}
                if kind == "session_meta":
                    belongs = bool(pl.get("cwd")) and under(pl["cwd"], root)
                    if not belongs:
                        break
                    sess = Session(source="codex", session_id=str(pl.get("id") or f.stem), project=pl["cwd"])
                    origin = pl.get("originator") or pl.get("source")
                    if origin:
                        sess.title = f"[{origin}] "
                    continue
                if not sess or kind != "response_item":
                    continue
                ts = parse_ts(rec.get("timestamp"))
                if ts and ts < since:
                    continue
                ptype = pl.get("type")
                if ptype == "message":
                    role = pl.get("role")
                    if role not in ("user", "assistant"):
                        continue
                    text = "\n".join(c.get("text", "") for c in pl.get("content") or [] if isinstance(c, dict))
                    if not text.strip() or text.lstrip().startswith(_CODEX_NOISE):
                        continue
                    if role == "user" and (not sess.title or sess.title.endswith("] ")):
                        sess.title += clip(text.replace("\n", " "), 70)
                elif ptype in ("function_call", "custom_tool_call", "local_shell_call"):
                    args = pl.get("arguments") or pl.get("input") or pl.get("action") or ""
                    role, text = "assistant", f"[tool: {pl.get('name', ptype)}] {clip(str(args), TOOL_INPUT_LIMIT)}"
                elif ptype in ("function_call_output", "custom_tool_call_output"):
                    out = pl.get("output")
                    if isinstance(out, dict):
                        out = out.get("content") or out.get("output") or json.dumps(out)
                    role, text = "tool", f"[result] {clip(str(out or ''), TOOL_RESULT_LIMIT)}"
                else:
                    continue  # reasoning, web_search_call, etc.
                stamp = ts.strftime("%Y-%m-%d %H:%M") if ts else "?"
                sess.add(ts, f"**{role}** · {stamp}\n{text}")
        if belongs and sess and sess.lines:
            sess.title = sess.title.strip()
            sessions.append(sess)
    return sessions


# ------------------------------------------------------- T3 / S3 Code

def find_app_db(app: dict, warnings: list[str]) -> Path | None:
    for p in app["dbs"]:
        if p.is_file():
            return p
    for d in app["dirs"]:
        if d.is_dir():
            hits = sorted(d.rglob("state*.sqlite"), key=lambda p: p.stat().st_size, reverse=True)
            if hits:
                return hits[0]
    return None


def open_ro(db: Path):
    # Read the live database in place, read-only: these stores are several GB, so
    # copying them per run is too slow. A read-only connection never writes the
    # database; in WAL mode it does not block the app.
    con = sqlite3.connect(f"file:{db}?mode=ro", uri=True, timeout=10)
    con.execute("PRAGMA query_only = 1")
    return con


def cols(con, table: str) -> list[str]:
    return [r[1] for r in con.execute(f'PRAGMA table_info("{table}")')]


def pick(columns: list[str], *wanted: str) -> str | None:
    low = {c.lower(): c for c in columns}
    for w in wanted:
        if w in low:
            return low[w]
    for w in wanted:
        for c in columns:
            if w in c.lower():
                return c
    return None


UUID_RE = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}")


def _chunks(items: list[str], n: int = 500):
    for i in range(0, len(items), n):
        yield items[i:i + n]


def _project_ids(con, tables, root: str) -> set[str]:
    ids: set[str] = set()
    t = "projection_projects" if "projection_projects" in tables else \
        next((t for t in tables if t.endswith("projects") and "thread" not in t), None)
    if not t:
        return ids
    pc = cols(con, t)
    pid, ppath = pick(pc, "project_id", "id"), pick(pc, "workspace_root", "cwd", "path", "root")
    if pid and ppath:
        for i, p in con.execute(f'SELECT "{pid}", "{ppath}" FROM "{t}"'):
            if p and under(str(p), root):
                ids.add(str(i))
    return ids


def _collect_v2(con, app, root, since, project_ids, warnings) -> dict[str, Session]:
    """Schema since late 2026: orchestration_v2_projection_* tables, payloads as JSON."""
    threads: dict[str, Session] = {}
    for tid, pid, title, deleted, payload in con.execute(
            'SELECT thread_id, project_id, title, deleted_at, payload_json FROM orchestration_v2_projection_threads'):
        if deleted:
            continue
        wt = None
        try:
            wt = (json.loads(payload or "{}") or {}).get("worktreePath")
        except (json.JSONDecodeError, AttributeError):
            pass
        if str(pid) in project_ids or (wt and under(str(wt), root)):
            threads[str(tid)] = Session(source=app["source"], session_id=str(tid), title=str(title or ""))
    if not threads:
        return threads
    since_s = since.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S")
    ids = list(threads)
    for chunk in _chunks(ids):
        q = ",".join("?" * len(chunk))
        for tid, role, ts_raw, payload in con.execute(
                f'SELECT thread_id, role, created_at, payload_json FROM orchestration_v2_projection_messages '
                f'WHERE thread_id IN ({q}) AND created_at >= ? ORDER BY created_at', [*chunk, since_s]):
            try:
                d = json.loads(payload or "{}")
            except json.JSONDecodeError:
                continue
            text = d.get("text") if isinstance(d, dict) else None
            if not isinstance(text, str):
                text = render_content(d.get("content")) if isinstance(d, dict) and d.get("content") else ""
            if not text.strip():
                continue
            ts = parse_ts(ts_raw)
            stamp = ts.strftime("%Y-%m-%d %H:%M") if ts else "?"
            threads[str(tid)].add(ts, f"**{role or 'message'}** · {stamp}\n{text}")
    # Native provider ids (Claude Code session id, Codex thread id) to fold threads that also
    # exist as that provider's own transcript: only the explicit native refs, not every UUID in
    # the payload. A thread can have several (provider handoffs, new native sessions).
    t = "orchestration_v2_projection_provider_threads"
    if t in con_tables(con):
        for chunk in _chunks(ids):
            q = ",".join("?" * len(chunk))
            for tid, payload in con.execute(f'SELECT thread_id, payload_json FROM "{t}" WHERE thread_id IN ({q})', chunk):
                try:
                    d = json.loads(payload or "{}")
                except json.JSONDecodeError:
                    continue
                for key in ("nativeThreadRef", "nativeConversationHeadRef"):
                    ref = d.get(key) if isinstance(d, dict) else None
                    if isinstance(ref, dict) and isinstance(ref.get("nativeId"), str) and ref["nativeId"]:
                        threads[str(tid)].linked_ids.add(ref["nativeId"])
    return threads


def con_tables(con) -> list[str]:
    return [r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'")]


def _collect_v1(con, app, root, since, project_ids, warnings) -> dict[str, Session]:
    """Older schema: projection_threads / projection_thread_messages."""
    tables = con_tables(con)
    t_threads, t_msgs = "projection_threads", "projection_thread_messages"
    tc = cols(con, t_threads)
    th_id, th_title = pick(tc, "thread_id", "id"), pick(tc, "title", "name")
    th_proj, th_cwd, th_del = pick(tc, "project_id"), pick(tc, "worktree_path", "cwd", "workspace"), pick(tc, "deleted_at")
    threads: dict[str, Session] = {}
    for row in con.execute(f'SELECT * FROM "{t_threads}"'):
        r = dict(zip(tc, row))
        if th_del and r.get(th_del):
            continue
        in_project = (th_proj and str(r.get(th_proj)) in project_ids) or \
                     (th_cwd and r.get(th_cwd) and under(str(r[th_cwd]), root))
        if in_project:
            tid = str(r[th_id])
            threads[tid] = Session(source=app["source"], session_id=tid,
                                   title=str(r.get(th_title) or "") if th_title else "")
    if not threads:
        return threads
    mc = cols(con, t_msgs)
    m_thread, m_role = pick(mc, "thread_id"), pick(mc, "role", "author", "kind")
    m_text, m_ts = pick(mc, "text", "content", "body", "message"), pick(mc, "created_at", "timestamp", "updated_at")
    if not (m_thread and m_text):
        warnings.append(f"{app['name']}: cannot read messages (columns: {', '.join(mc)})")
        return {}
    order = f'ORDER BY "{m_ts}"' if m_ts else ""
    for row in con.execute(f'SELECT * FROM "{t_msgs}" {order}'):
        r = dict(zip(mc, row))
        sess = threads.get(str(r.get(m_thread)))
        if not sess:
            continue
        ts = parse_ts(r.get(m_ts)) if m_ts else None
        if ts and ts < since:
            continue
        text = r.get(m_text) or ""
        if isinstance(text, str) and text.lstrip().startswith(("[", "{")):
            try:
                text = render_content(json.loads(text))
            except (json.JSONDecodeError, AttributeError):
                pass
        text = str(text)
        if text.strip():
            stamp = ts.strftime("%Y-%m-%d %H:%M") if ts else "?"
            sess.add(ts, f"**{r.get(m_role, 'message') if m_role else 'message'}** · {stamp}\n{text}")
    for t in tables:
        if "provider_session" not in t:
            continue
        for row in con.execute(f'SELECT * FROM "{t}"'):
            blob = " ".join(str(v) for v in row if v is not None)
            for tid, sess in threads.items():
                if tid in blob:
                    sess.linked_ids.update(UUID_RE.findall(blob))
    return threads


def collect_app(app: dict, root: str, since: datetime, warnings: list[str]) -> list[Session] | None:
    """Threads of one T3-family app. None when the app is not installed."""
    db = find_app_db(app, warnings)
    if not db:
        return None
    try:
        con = open_ro(db)
        try:
            tables = con_tables(con)
            project_ids = _project_ids(con, tables, root)
            v2 = "orchestration_v2_projection_threads" in tables and "orchestration_v2_projection_messages" in tables
            v1 = "projection_threads" in tables and "projection_thread_messages" in tables
            threads: dict[str, Session] = {}
            if v2:
                threads.update(_collect_v2(con, app, root, since, project_ids, warnings))
            if v1:
                for k, v in _collect_v1(con, app, root, since, project_ids, warnings).items():
                    threads.setdefault(k, v)
            if not (v1 or v2):
                warnings.append(f"{app['name']}: unexpected schema in {db} (tables: {', '.join(tables[:15])})")
                return []
            if not threads and not project_ids and root != "/":
                warnings.append(f"{app['name']}: no project matching this folder")
            return [s for s in threads.values() if s.lines]
        finally:
            con.close()
    except sqlite3.Error as e:
        warnings.append(f"{app['name']}: database error ({e})")
        return []


def collect_t3(root: str, since: datetime, warnings: list[str]) -> list[Session]:
    sessions: list[Session] = []
    found = False
    for app in T3_APPS:
        got = collect_app(app, root, since, warnings)
        if got is not None:
            found = True
            sessions += got
    if not found:
        warnings.append("T3/S3 Code: no database found (skipped)")
    return sessions


# ------------------------------------------------------------------ main

COVER_SLACK = timedelta(minutes=5)


def covered_by_provider(t3: Session, by_id: dict) -> bool:
    """Every native session of the thread was collected, and every T3 message falls inside one of them."""
    if not t3.linked_ids or not all(n in by_id for n in t3.linked_ids):
        return False
    spans = [(n.started, n.ended) for n in (by_id[i] for i in t3.linked_ids) if n.started and n.ended]
    return all(any(a - COVER_SLACK <= ts <= b + COVER_SLACK for a, b in spans) for ts in t3.times)


def gather(root: str, since: datetime, warnings: list[str]):
    claude = collect_claude(root, since, warnings)
    codex = collect_codex(root, since, warnings)
    t3 = collect_t3(root, since, warnings)
    # A T3 thread that ran on Claude Code or Codex also exists as that provider's
    # transcript; keep the richer provider transcript and carry the T3 title over, but
    # only when the provider transcripts cover the whole thread. A thread that spans
    # several native sessions, some of them not collected, keeps its T3 projection.
    provider = claude + codex
    by_id = {s.session_id: s for s in provider}
    folded = 0
    kept = []
    for s in t3:
        if covered_by_provider(s, by_id):
            folded += 1
            for nid in s.linked_ids:
                if s.title:
                    by_id[nid].title = f"{s.title} ({'S3' if s.source == 's3-code' else 'T3'})"
        else:
            kept.append(s)
    t3 = kept
    sessions = sorted(provider + t3, key=lambda s: s.started or since)
    return sessions, (len(claude), len(codex), len(t3), folded)


def fmt(d):
    return d.strftime("%Y-%m-%d %H:%M") if d else "?"


def do_search(sessions, query: str, use_regex: bool, context: int, max_hits: int, show_project: bool):
    try:
        pat = re.compile(query if use_regex else re.escape(query), re.IGNORECASE)
    except re.error as e:
        sys.exit(f"Invalid regex: {e}")
    total, shown = 0, 0
    # newest sessions first: recent answers are usually the ones that still hold
    for s in sorted(sessions, key=lambda s: s.ended or s.started or datetime.min.replace(tzinfo=timezone.utc),
                    reverse=True):
        hits = []
        for line in s.lines:
            for m in pat.finditer(line):
                hits.append((line, m))
                break  # one snippet per message
        if not hits:
            continue
        total += len(hits)
        if shown >= max_hits:
            continue
        where = f" · {s.project}" if show_project and s.project else ""
        print(f"\n=== {s.source} · {fmt(s.started)} · {s.title or '(untitled)'}{where}")
        print(f"    id: {s.session_id}")
        for line, m in hits[: max(1, max_hits - shown)]:
            header, _, body = line.partition("\n")
            start = body.lower().find(m.group(0).lower())
            a, b = max(0, start - context), min(len(body), start + len(m.group(0)) + context)
            snippet = ("…" if a else "") + body[a:b] + ("…" if b < len(body) else "")
            print(f"  {header}\n    " + redact(snippet).replace("\n", "\n    "))
            shown += 1
            if shown >= max_hits:
                break
    if total == 0:
        print("No hits.")
    elif total > shown:
        print(f"\n({total} hits total, {shown} shown — narrow the query, use --days, or raise --max-hits)")


def do_show(sessions, sid: str, max_chars: int):
    match = [s for s in sessions if s.session_id.startswith(sid)]
    if not match:
        sys.exit(f"No session with id {sid!r} in the searched range/project.")
    if len(match) > 1:
        sys.exit("Ambiguous id prefix: " + ", ".join(s.session_id for s in match))
    s = match[0]
    body = redact("\n\n".join(s.lines))
    if len(body) > max_chars:
        half = max_chars // 2
        body = body[:half] + f"\n\n… [{len(body) - max_chars} chars cut from the middle] …\n\n" + body[-half:]
    print(f"# {s.title or s.session_id}\n\nsource: {s.source} · id: {s.session_id} · {fmt(s.started)}–{fmt(s.ended)}\n\n{body}")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--project", help="project root (default: git root or cwd)")
    ap.add_argument("--all-projects", action="store_true", help="search/show across every project")
    ap.add_argument("--days", type=int, help="look back N days")
    ap.add_argument("--since", help="ISO date/time to start from")
    ap.add_argument("--max-chars", type=int, default=40000, help="cap per session file / --show output")
    ap.add_argument("--out", help="output folder (default: temp)")
    ap.add_argument("--mark-done", action="store_true", help="record now as last dream and exit")
    ap.add_argument("--search", metavar="TEXT", help="search transcripts (case-insensitive)")
    ap.add_argument("--regex", action="store_true", help="treat --search as a regular expression")
    ap.add_argument("--context", type=int, default=300, help="chars of context around a hit")
    ap.add_argument("--max-hits", type=int, default=15)
    ap.add_argument("--show", metavar="ID", help="print one session (id or prefix)")
    a = ap.parse_args()

    root = "/" if a.all_projects else project_root(a.project)
    sf = state_file(root)

    if a.mark_done:
        STATE_DIR.mkdir(parents=True, exist_ok=True)
        sf.write_text(json.dumps({"project": root, "last_dream": datetime.now(timezone.utc).isoformat()}))
        print(f"Marked dream done for {root}")
        return

    epoch = datetime(1970, 1, 1, tzinfo=timezone.utc)
    if a.since:
        since = parse_ts(a.since)
        if not since:
            sys.exit(f"Could not parse --since {a.since!r}")
    elif a.days:
        since = datetime.now(timezone.utc) - timedelta(days=a.days)
    elif a.search or a.show:
        since = epoch  # recall looks at all history by default
    elif sf.exists():
        since = parse_ts(json.loads(sf.read_text()).get("last_dream")) or \
                datetime.now(timezone.utc) - timedelta(days=7)
    else:
        since = datetime.now(timezone.utc) - timedelta(days=7)

    warnings: list[str] = []
    sessions, (n_claude, n_codex, n_t3, folded) = gather(root, since, warnings)

    if a.search or a.show:
        scope = "all projects" if a.all_projects else root
        span = "all time" if since == epoch else f"since {fmt(since)}"
        print(f"Searched {len(sessions)} session(s) · {scope} · {span}")
        for w in warnings:
            print(f"Warning: {w}")
        if a.show:
            do_show(sessions, a.show, a.max_chars)
        else:
            do_search(sessions, a.search, a.regex, a.context, a.max_hits, a.all_projects)
        return

    out = Path(a.out) if a.out else Path(tempfile.mkdtemp(prefix="dream-"))
    out.mkdir(parents=True, exist_ok=True)
    index = [f"# Transcripts for {root}", "",
             f"Since: {fmt(since)} UTC · Sessions: {len(sessions)}"
             + (f" · {folded} T3/S3 thread(s) folded into their provider session" if folded else ""), ""]
    if warnings:
        index += ["## Warnings", *[f"- {w}" for w in warnings], ""]
    index += ["## Sessions", "", "| file | source | start | end | title | chars |", "|---|---|---|---|---|---|"]
    for n, s in enumerate(sessions, 1):
        body = redact("\n\n".join(s.lines))
        if len(body) > a.max_chars:
            half = a.max_chars // 2
            body = body[:half] + f"\n\n… [{len(body) - a.max_chars} chars cut from the middle] …\n\n" + body[-half:]
        name = f"{n:03d}-{s.source}.md"
        (out / name).write_text(f"# {s.title or s.session_id}\n\nsource: {s.source} · id: {s.session_id}\n\n{body}\n",
                                encoding="utf-8")
        title = (s.title or "").replace("|", "/")[:70]
        index.append(f"| {name} | {s.source} | {fmt(s.started)} | {fmt(s.ended)} | {title} | {len(body)} |")
    (out / "index.md").write_text("\n".join(index) + "\n", encoding="utf-8")

    print(f"Project: {root}")
    print(f"Since:   {since.isoformat()}")
    print(f"Found:   {n_claude} Claude Code, {n_codex} Codex, {n_t3} T3/S3 Code session(s)"
          + (f", {folded} T3/S3 thread(s) folded" if folded else ""))
    for w in warnings:
        print(f"Warning: {w}")
    print(f"Output:  {out}/index.md")


if __name__ == "__main__":
    main()
