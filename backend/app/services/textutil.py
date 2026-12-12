"""Small text utilities shared by the compiler and the traceability engine."""

from __future__ import annotations

import re

STOPWORDS = {
    "a", "an", "the", "and", "or", "but", "for", "with", "from", "that", "this", "these",
    "those", "into", "onto", "using", "used", "use", "must", "should", "shall", "will",
    "would", "can", "cannot", "may", "might", "have", "has", "had", "are", "is", "was",
    "were", "be", "been", "being", "it", "its", "their", "they", "them", "there", "here",
    "when", "then", "than", "also", "only", "each", "every", "any", "all", "some", "such",
    "user", "users", "system", "feature", "implement", "implements", "implementation",
    "implemented", "support", "supports", "provide", "provides", "allow", "allows",
    "ensure", "ensures", "make", "makes", "add", "adds", "new", "via", "per", "not",
    "before", "after", "during", "while", "which", "who", "what", "where", "how", "why",
    "need", "needs", "required", "require", "requires", "able", "within", "upon",
    "appropriate", "proper", "properly", "correctly", "valid", "validity", "configured",
}

_CAMEL_RE = re.compile(r"(?<=[a-z0-9])(?=[A-Z])")
_WORD_RE = re.compile(r"[A-Za-z][A-Za-z0-9_]{1,}")


def split_identifier(value: str) -> list[str]:
    """Split ``create_reset_token`` / ``createResetToken`` into lowercase words."""
    if not value:
        return []
    spaced = _CAMEL_RE.sub(" ", value)
    parts: list[str] = []
    for chunk in re.split(r"[^A-Za-z0-9]+", spaced):
        if not chunk:
            continue
        parts.extend(p.lower() for p in chunk.split("_") if p)
    return parts


def tokenize(text: str, *, keep_stopwords: bool = False) -> set[str]:
    """Lowercase word set with identifier splitting and stopword removal."""
    if not text:
        return set()
    tokens: set[str] = set()
    for raw in _WORD_RE.findall(text):
        for part in split_identifier(raw):
            if len(part) < 3 and part not in {"db", "id", "ip", "ui", "os", "ok"}:
                continue
            if keep_stopwords or part not in STOPWORDS:
                tokens.add(part)
    return tokens


def stem(word: str) -> str:
    """Very small suffix stripper so ``expire``/``expires``/``expiry`` align."""
    for suffix in ("ations", "ation", "ings", "ing", "ies", "ied", "es", "ed", "s"):
        if len(word) > len(suffix) + 4 and word.endswith(suffix):
            base = word[: -len(suffix)]
            if suffix == "ies":
                base += "y"
            return base
    return word


def stems(text: str) -> set[str]:
    return {stem(token) for token in tokenize(text)}


def normalise_ws(text: str) -> str:
    return re.sub(r"\s+", " ", (text or "").strip())


def snippet(text: str, limit: int = 400) -> str:
    text = normalise_ws(text)
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"


def split_clauses(text: str) -> list[str]:
    """Split a requirement into clause candidates without losing meaning."""
    text = normalise_ws(text)
    if not text:
        return []
    # Sentence boundaries first.
    sentences = re.split(r"(?<=[.!?])\s+(?=[A-Z0-9])", text)
    clauses: list[str] = []
    for sentence in sentences:
        parts = re.split(
            r",\s*|\s*;\s*|\band\b|\bplus\b|\balso\b|\bas well as\b|\bincluding\b|\bwith\b",
            sentence,
            flags=re.IGNORECASE,
        )
        clauses.extend(p.strip(" .\t\n") for p in parts if p and p.strip(" .\t\n"))
    return [c for c in clauses if c]


_TRIPLE = ('"""', "'''")


def strip_comments(text: str, language: str = "python") -> str:
    """Blank comments and docstrings while preserving the line count.

    Evidence patterns must never match a comment such as
    ``# token is not invalidated after use`` and report it as implementation.
    """
    if not text:
        return ""
    lines = text.splitlines()
    output: list[str] = []
    in_block_comment = False
    in_triple: str | None = None

    for line in lines:
        if in_block_comment:
            if "*/" in line:
                in_block_comment = False
                line = line.split("*/", 1)[1]
            else:
                output.append("")
                continue

        if in_triple:
            if in_triple in line:
                line = line.split(in_triple, 1)[1]
                in_triple = None
            else:
                output.append("")
                continue

        cleaned_chars: list[str] = []
        index = 0
        quote: str | None = None
        while index < len(line):
            char = line[index]
            if quote:
                cleaned_chars.append(char)
                if char == "\\":
                    if index + 1 < len(line):
                        cleaned_chars.append(line[index + 1])
                        index += 2
                        continue
                elif char == quote:
                    quote = None
                index += 1
                continue

            if char in "\"'":
                # Triple-quoted string opening (docstring / block string).
                triple = next((t for t in _TRIPLE if line.startswith(t, index)), None)
                if triple:
                    rest = line[index + 3 :]
                    if triple in rest:
                        end = rest.index(triple) + 3
                        cleaned_chars.append(" " * (len(triple) + end))
                        index += 3 + end
                        continue
                    in_triple = triple
                    index = len(line)
                    break
                quote = char
                cleaned_chars.append(char)
                index += 1
                continue

            if language in {"javascript", "typescript"}:
                if line.startswith("//", index):
                    break
                if line.startswith("/*", index):
                    close = line.find("*/", index + 2)
                    if close == -1:
                        in_block_comment = True
                        break
                    index = close + 2
                    continue
            elif char == "#":
                break

            cleaned_chars.append(char)
            index += 1

        output.append("".join(cleaned_chars))

    return "\n".join(output)
