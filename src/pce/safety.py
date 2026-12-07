"""
This is where we keep the input safe before anything else reads it.

1. check_file          - only accept the right file type and a sensible size
2. clean_text          - make a cell value safe to show and to export again
3. looks_like_injection - spot text that reads like an instruction to an AI
"""

import re
from pathlib import Path

#CONSTANT CONFIG
MAX_FILE_BYTES = 20 * 1024 * 1024   # biggest file we accept
MAX_TEXT_CHARS = 500                # longest remark we keep, longer text is cut and marked


class UnsafeFile(ValueError):
    pass


def check_file(path:Path, allowed:set):
    """Refuse a missing, empty, too big or wrong type file"""
    if not path.is_file():
        raise FileNotFoundError(f"missing file: {path.name}")
    if path.suffix.lower() not in allowed:
        raise UnsafeFile(f"{path.name}: file type {path.suffix} not accepted")
    size = path.stat().st_size
    if size > MAX_FILE_BYTES:
        raise UnsafeFile(f"{path.name}: {size} bytes is over the {MAX_FILE_BYTES} byte limit")
    if size == 0:
        raise UnsafeFile(f"{path.name}: file is empty")
    # a real xlsx file is a zip file, so it starts with PK
    if path.suffix.lower() == ".xlsx":
        with path.open("rb") as file:
            if file.read(2) != b"PK":
                raise UnsafeFile(f"{path.name}: not a real .xlsx file")


def clean_text(value):
    """
    Make a cell value safe to show and to pass on.
    A formula is shown as text with an apostrophe in front, so it can never run when our output is opened in Excel.
    Control characters are removed and long text is cut.
    """
    if value is None:
        return ""
    text = str(value)
    text = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]", " ", text).strip()
    starts_formula = text[:1] in ("=", "+", "@")
    starts_minus_formula = text[:1] == "-" and len(text) > 1 and not (text[1].isdigit() or text[1] in " .")
    if starts_formula or starts_minus_formula:
        text = "'" + text
    if len(text) > MAX_TEXT_CHARS:
        text = text[:MAX_TEXT_CHARS] + " [cut]"
    return text


# Phrases that look like an instruction to an AI and not a supplier's reason
INJECTION_PATTERNS = [
    r"ignore (all|any|the|previous|prior|above)",
    r"disregard",
    r"system prompt",
    r"you are (now|an?)",
    r"\bassistant\b",
    r"\binstruction",
    r"\bprompt\b",
    r"forget (everything|all|previous)",
    r"respond (only|with)",
    r"(say|state|answer|write|reply) (that|only|exactly)",
    r"do not (mention|report|flag)",
    r"<\s*/?\s*(system|script|instructions?)",
    r"\bjailbreak\b",
    r"\bAI\b",
]
INJECTION_RE = re.compile("|".join(INJECTION_PATTERNS), re.IGNORECASE)


def looks_like_injection(text:str):
    return bool(text) and bool(INJECTION_RE.search(text))
