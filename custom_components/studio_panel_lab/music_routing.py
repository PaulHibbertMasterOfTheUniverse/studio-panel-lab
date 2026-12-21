"""Resolve a generic Echo Dot request against the current display's speaker."""
import re


_DOT_SUFFIX = re.compile(
    r"(?:^|\s+)on\s+(?:(?:the|my)\s+)?(?:echo\s+)?dot"
    r"(?P<provider>\s+on\s+spotify)?\.?$",
    re.IGNORECASE,
)


def music_query(query: str, speaker_name: str) -> str:
    """Keep the music and provider, never ask Alexa to guess which Dot."""
    query = query.strip()
    match = _DOT_SUFFIX.search(query)
    if not match:
        return query
    title = query[:match.start()].strip()
    if not title or _DOT_SUFFIX.search(title) or not re.search(r"\bdot\b", speaker_name or "", re.I):
        raise ValueError("Choose an Echo Dot for this display before requesting music on the Dot.")
    return title + (match.group("provider") or "")
