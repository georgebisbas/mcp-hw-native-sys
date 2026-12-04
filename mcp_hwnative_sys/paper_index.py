"""Corpus index and ranking primitives for the paper-writing tools.

The paper tools retrieve from the markdown corpus of ``pypto-3.0-notes``:
the literature vault under ``research/notes`` (frontmatter-tagged notes with
a ``source`` URL), the architecture / distributed / abstraction notes, and
the paper directory itself. Ranking is frontmatter-aware, so a note whose
*title* or *tag* matches outranks a long note that merely mentions the term.

Everything here is read-only: this module never writes, never shells out,
and never imports ``subprocess``. ``tests/test_paper_lint.py`` asserts that
mechanically.
"""

from __future__ import annotations

import math
import re
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

_SKIP_DIRS = {".git", ".venv", "__pycache__", "node_modules", "_build", ".pytest_cache", ".ruff_cache"}

# A 30 s window amortizes the corpus walk across the several tool calls one
# paper interaction makes, while still picking up an edit within a session.
_PAPER_INDEX_TTL_SECONDS = 30.0

_TOKEN_RE = re.compile(r"[a-z0-9_]{3,}")
_HEADING_RE = re.compile(r"^(#{1,6})\s+(.+?)\s*$")
_FENCE_RE = re.compile(r"^ {0,3}(`{3,}|~{3,})")

_STOPWORDS = frozenset(
    """the and for with that this from are was were has have had not but its it's into than then they them
    their there here when where which who whom whose will would can could should may might must about above
    after again against all also any because been before being below between both during each few further
    how more most other our out over own same some such only very you your use used using one two
    paper section notes note doc docs""".split()
)


@dataclass(frozen=True)
class CorpusDoc:  # noqa: D101 - documented below
    """One indexed markdown file: metadata, headings, and lowercased body."""

    path: str
    kind: str
    weight: float
    title: str
    tags: tuple[str, ...]
    status: str
    deprecated: bool
    source: str
    source_domain: str
    updated: str
    headings: tuple[tuple[int, str, int], ...]  # (level, title, line)
    body_lower: str
    token_counts: dict[str, int]
    title_tokens: frozenset[str]
    tag_tokens: frozenset[str]
    heading_tokens: frozenset[str]
    word_count: int
    size: int
    mtime_ns: int


@dataclass
class CorpusIndex:
    docs: dict[str, CorpusDoc] = field(default_factory=dict)
    df: dict[str, int] = field(default_factory=dict)
    skipped: list[dict[str, Any]] = field(default_factory=list)
    build_ms: float = 0.0


_cache: dict[str, Any] = {"key": None, "ts": 0.0, "index": None}
_cache_lock = threading.Lock()


def clear_paper_index_cache() -> None:
    with _cache_lock:
        _cache.update({"key": None, "ts": 0.0, "index": None})


def tokenize(text: str) -> list[str]:
    return [t for t in _TOKEN_RE.findall(text.lower()) if t not in _STOPWORDS]


def _count_tokens(text: str) -> dict[str, int]:
    """Word-level token frequencies, so scoring never counts 'ring' inside 'during'."""
    counts: dict[str, int] = {}
    for token in tokenize(text):
        counts[token] = counts.get(token, 0) + 1
    return counts


def parse_frontmatter(text: str) -> dict[str, Any]:
    """Minimal YAML frontmatter reader: scalars and ``- item`` lists only.

    The notes corpus writes plain ``key: value`` and single-level lists; a
    full YAML parser would add a dependency for no extra coverage.
    """
    if not text.startswith("---"):
        return {}
    end = text.find("\n---", 3)
    if end == -1:
        return {}
    out: dict[str, Any] = {}
    active_list: str | None = None
    for raw in text[3:end].splitlines():
        if not raw.strip():
            continue
        if raw.lstrip().startswith("- ") and active_list:
            out.setdefault(active_list, []).append(raw.lstrip()[2:].strip().strip("'\""))
            continue
        match = re.match(r"^([A-Za-z_][A-Za-z0-9_]*):\s*(.*)$", raw)
        if not match:
            continue
        key, value = match.group(1).lower(), match.group(2).strip().strip("'\"")
        if value:
            out[key] = value
            active_list = None
        else:
            out[key] = []
            active_list = key
    return out


def _headings_of(text: str) -> list[tuple[int, str, int]]:
    """Markdown headings as (level, title, 1-based line), skipping fences."""
    found: list[tuple[int, str, int]] = []
    fence = ""
    for number, line in enumerate(text.splitlines(), start=1):
        marker = _FENCE_RE.match(line)
        if marker:
            token = marker.group(1)
            if not fence:
                fence = token[0]
            elif token[0] == fence:
                fence = ""
            continue
        if fence:
            continue
        heading = _HEADING_RE.match(line)
        if heading:
            found.append((len(heading.group(1)), heading.group(2).strip(), number))
    return found


def _domain_of(url: str) -> str:
    match = re.match(r"https?://([^/]+)", url or "")
    return match.group(1).lower() if match else ""


def _load_doc(path: Path, rel: str, kind: str, weight: float, stat: Any) -> CorpusDoc:
    text = path.read_text(encoding="utf-8", errors="replace")
    front = parse_frontmatter(text)
    tags_raw = front.get("tags", [])
    tags = tuple(str(t) for t in tags_raw) if isinstance(tags_raw, list) else (str(tags_raw),)
    headings = _headings_of(text)
    title = str(front.get("title") or (headings[0][1] if headings else path.stem))
    source = str(front.get("source") or "")
    body_lower = text.lower()
    return CorpusDoc(
        path=rel,
        kind=kind,
        weight=weight,
        title=title,
        tags=tags,
        status=str(front.get("status") or ""),
        deprecated=str(front.get("deprecated") or "").lower() == "true",
        source=source,
        source_domain=str(front.get("source_domain") or _domain_of(source)),
        updated=str(front.get("updated") or front.get("last_verified") or front.get("created") or ""),
        headings=tuple(headings),
        body_lower=body_lower,
        token_counts=_count_tokens(text),
        title_tokens=frozenset(tokenize(title)),
        tag_tokens=frozenset(tokenize(" ".join(tags))),
        heading_tokens=frozenset(tokenize(" ".join(h[1] for h in headings))),
        word_count=len(text.split()),
        size=stat.st_size,
        mtime_ns=stat.st_mtime_ns,
    )


def _candidate_files(root: Path, roots: list[dict[str, Any]], excludes: list[str]) -> list[tuple[str, str, float, Path]]:
    """(rel path, kind, weight, absolute path) for every indexable markdown file."""
    seen: dict[str, tuple[str, str, float, Path]] = {}
    exclude_paths = [e.replace("\\", "/").rstrip("/") + "/" for e in excludes]
    for entry in roots:
        rel_root = str(entry.get("path", "")).replace("\\", "/").rstrip("/")
        if not rel_root:
            continue
        base = root / rel_root
        if not base.is_dir():
            continue
        kind = str(entry.get("kind", "notes"))
        weight = float(entry.get("weight", 1.0))
        for path in base.rglob("*.md"):
            if any(part in _SKIP_DIRS for part in path.parts):
                continue
            rel = path.relative_to(root).as_posix()
            if any(rel.startswith(prefix) for prefix in exclude_paths):
                continue
            # First root wins, so a more specific root keeps its weight.
            seen.setdefault(rel, (rel, kind, weight, path))
    return sorted(seen.values())


def build_index(root: Path, roots: list[dict[str, Any]], excludes: list[str], limits: dict[str, Any]) -> CorpusIndex:
    """Build (or incrementally refresh) the corpus index for one paper."""
    max_file_bytes = int(limits.get("max_file_bytes", 1_048_576))
    max_files = int(limits.get("max_files", 2000))
    max_total_bytes = int(limits.get("max_total_bytes", 33_554_432))

    candidates = _candidate_files(root, roots, excludes)
    signature: list[tuple[str, int, int]] = []
    usable: list[tuple[str, str, float, Path, Any]] = []
    skipped: list[dict[str, Any]] = []
    total_bytes = 0
    for rel, kind, weight, path in candidates:
        try:
            stat = path.stat()
        except OSError:
            continue
        if stat.st_size > max_file_bytes:
            skipped.append({"path": rel, "reason": "file_too_large", "size": stat.st_size})
            continue
        if len(usable) >= max_files:
            skipped.append({"path": rel, "reason": "max_files"})
            continue
        if total_bytes + stat.st_size > max_total_bytes:
            skipped.append({"path": rel, "reason": "max_total_bytes"})
            continue
        total_bytes += stat.st_size
        usable.append((rel, kind, weight, path, stat))
        signature.append((rel, stat.st_mtime_ns, stat.st_size))

    key = (str(root), tuple(signature))
    now = time.monotonic()
    with _cache_lock:
        cached = _cache["index"]
        if cached is not None and _cache["key"] == key and now - _cache["ts"] < _PAPER_INDEX_TTL_SECONDS:
            return cached
        previous: dict[str, CorpusDoc] = cached.docs if cached is not None else {}

    started = time.monotonic()
    docs: dict[str, CorpusDoc] = {}
    for rel, kind, weight, path, stat in usable:
        old = previous.get(rel)
        if old is not None and old.mtime_ns == stat.st_mtime_ns and old.size == stat.st_size and old.kind == kind:
            docs[rel] = old
            continue
        try:
            docs[rel] = _load_doc(path, rel, kind, weight, stat)
        except OSError:
            skipped.append({"path": rel, "reason": "unreadable"})

    df: dict[str, int] = {}
    for doc in docs.values():
        for token in doc.token_counts:
            df[token] = df.get(token, 0) + 1

    index = CorpusIndex(docs=docs, df=df, skipped=skipped, build_ms=round((time.monotonic() - started) * 1000, 1))
    with _cache_lock:
        _cache.update({"key": key, "ts": time.monotonic(), "index": index})
    return index


def idf(index: CorpusIndex, token: str) -> float:
    total = len(index.docs)
    return math.log((total + 1) / (index.df.get(token, 0) + 1)) + 1.0


_RECENT_RE = re.compile(r"(\d{4})-(\d{2})-(\d{2})")


def _recency(doc: CorpusDoc, today: tuple[int, int, int]) -> float:
    match = _RECENT_RE.search(doc.updated)
    if not match:
        return 0.0
    year, month, day = (int(g) for g in match.groups())
    days = (today[0] - year) * 365 + (today[1] - month) * 30 + (today[2] - day)
    if days <= 90:
        return 1.0
    if days <= 365:
        return 0.5
    return 0.0


def score_documents(
    index: CorpusIndex,
    query_tokens: list[str],
    phrase: str,
    kinds: set[str] | None,
    tags: set[str] | None,
    today: tuple[int, int, int],
) -> list[tuple[float, CorpusDoc, list[str]]]:
    """Rank documents; returns (score, doc, why) sorted by score then path.

    Body hits saturate at 8 so a 400 KB note cannot win on length alone, and
    idf keeps a term present in nearly every note from dominating.
    """
    phrase_lower = phrase.strip().lower()
    unique = list(dict.fromkeys(query_tokens))
    results: list[tuple[float, CorpusDoc, list[str]]] = []
    for doc in index.docs.values():
        if kinds and doc.kind not in kinds:
            continue
        if tags and not (tags & {t.lower() for t in doc.tags}):
            continue
        score = 0.0
        why: list[str] = []
        if phrase_lower and len(phrase_lower) > 3:
            if phrase_lower in doc.title.lower():
                score += 18.0
                why.append(f"phrase-in-title:{phrase_lower}")
            elif any(phrase_lower in h[1].lower() for h in doc.headings):
                score += 12.0
                why.append(f"phrase-in-heading:{phrase_lower}")
            elif phrase_lower in doc.body_lower:
                score += 6.0
                why.append(f"phrase:{phrase_lower}")
        for token in unique:
            weight = idf(index, token)
            hit = 0.0
            if token in doc.title_tokens:
                hit += 5.0
                why.append(f"title:{token}")
            if token in doc.tag_tokens:
                hit += 3.0
                why.append(f"tag:{token}")
            if token in doc.heading_tokens:
                hit += 2.0
                why.append(f"heading:{token}")
            count = doc.token_counts.get(token, 0)
            if count:
                hit += min(count, 8) / 8.0
                if len(why) < 8:
                    why.append(f"body:{token}x{min(count, 99)}")
            score += weight * hit
        if score <= 0:
            continue
        score *= doc.weight
        score += 2.0 * _recency(doc, today)
        if doc.status.lower() in ("evergreen", "primary"):
            score += 1.5
        if doc.deprecated or doc.status.lower() in ("stale", "superseded"):
            score -= 1.5
            why.append("penalty:deprecated-or-stale")
        results.append((round(score, 3), doc, why[:8]))
    results.sort(key=lambda item: (-item[0], item[1].path))
    return results


# --- BibTeX -----------------------------------------------------------------

_ENTRY_START_RE = re.compile(r"@(?P<type>[A-Za-z]+)\s*\{\s*(?P<key>[^,\s]+)\s*,")
_FIELD_RE = re.compile(r"(?P<name>[A-Za-z]+)\s*=\s*", re.MULTILINE)


def _balanced_value(text: str, start: int) -> tuple[str, int]:
    """Read a ``{...}``/``"..."``/bare field value; returns (value, end index)."""
    while start < len(text) and text[start] in " \t\n":
        start += 1
    if start >= len(text):
        return "", start
    if text[start] == "{":
        depth = 0
        for index in range(start, len(text)):
            if text[index] == "{":
                depth += 1
            elif text[index] == "}":
                depth -= 1
                if depth == 0:
                    return text[start + 1 : index], index + 1
        return text[start + 1 :], len(text)
    if text[start] == '"':
        end = text.find('"', start + 1)
        if end == -1:
            return text[start + 1 :], len(text)
        return text[start + 1 : end], end + 1
    end = start
    while end < len(text) and text[end] not in ",}\n":
        end += 1
    return text[start:end].strip(), end


def parse_bib(text: str) -> tuple[list[dict[str, Any]], list[str]]:
    """Parse BibTeX entries. Returns (entries, duplicate keys).

    Brace-matching rather than line-based, so ``title = {The {MPICH} design}``
    and ``%`` comment banners both survive.
    """
    entries: list[dict[str, Any]] = []
    seen: dict[str, int] = {}
    duplicates: list[str] = []
    for match in _ENTRY_START_RE.finditer(text):
        key = match.group("key").strip()
        entry: dict[str, Any] = {"key": key, "entry_type": match.group("type").lower()}
        position = match.end()
        depth = 1
        # Walk fields until the entry's closing brace.
        while position < len(text):
            char = text[position]
            if char == "}" and depth == 1:
                break
            field_match = _FIELD_RE.match(text, position)
            if field_match:
                value, position = _balanced_value(text, field_match.end())
                entry[field_match.group("name").lower()] = re.sub(r"\s+", " ", value.replace("{", "").replace("}", "")).strip()
                continue
            position += 1
        entry["line"] = text.count("\n", 0, match.start()) + 1
        if key in seen:
            duplicates.append(key)
        seen[key] = entry["line"]
        entries.append(entry)
    return entries, duplicates


_CITE_RE = re.compile(r"\\cite[tp]?\s*\{([^}]*)\}")


def cited_keys(text: str) -> dict[str, list[int]]:
    """Bibkey -> 1-based line numbers of every ``\\cite`` that uses it."""
    out: dict[str, list[int]] = {}
    for number, line in enumerate(text.splitlines(), start=1):
        for group in _CITE_RE.findall(line):
            for key in group.split(","):
                key = key.strip()
                if key:
                    out.setdefault(key, []).append(number)
    return out


_DOI_RE = re.compile(r"(?:doi\.org/|doi:\s*)(10\.\d{4,9}/\S+)", re.IGNORECASE)
_ARXIV_RE = re.compile(r"arxiv\.org/(?:abs|pdf)/(\d{4}\.\d{4,5})", re.IGNORECASE)


def _norm_tokens(text: str) -> set[str]:
    return {t for t in re.findall(r"[a-z0-9]{3,}", (text or "").lower())}


def match_note_to_bib(note_title: str, note_source: str, entries: list[dict[str, Any]]) -> dict[str, Any] | None:
    """Match a literature note to a bib entry by DOI, then arXiv id, then title.

    Precision first: the title fallback needs Jaccard >= 0.5, which over the
    real corpus (92 notes x 105 entries) produced exactly one match, correct.
    """
    doi = _DOI_RE.search(note_source or "")
    if doi:
        target = doi.group(1).lower().rstrip(".")
        for entry in entries:
            if target in (entry.get("doi", "") or "").lower():
                return {"bibkey": entry["key"], "how": "doi", "similarity": 1.0}
    arxiv = _ARXIV_RE.search(note_source or "")
    if arxiv:
        target = arxiv.group(1)
        for entry in entries:
            if target in (entry.get("eprint", "") or "") or target in (entry.get("url", "") or ""):
                return {"bibkey": entry["key"], "how": "arxiv", "similarity": 1.0}
    note_tokens = _norm_tokens(note_title)
    if not note_tokens:
        return None
    best: dict[str, Any] | None = None
    for entry in entries:
        entry_tokens = _norm_tokens(entry.get("title", ""))
        if not entry_tokens:
            continue
        overlap = len(note_tokens & entry_tokens) / len(note_tokens | entry_tokens)
        if overlap >= 0.5 and (best is None or overlap > best["similarity"]):
            best = {"bibkey": entry["key"], "how": "title", "similarity": round(overlap, 2)}
    return best
