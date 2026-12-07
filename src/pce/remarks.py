"""
This is where we read the supplier remarks and sort them into themes.

This part is plain python, no AI. It decides which remark counts as a real reason,
so the AI can never turn a blank or a vague note into a reason.
The themes here are also the answer we show when the AI is switched off.

Remark kinds:
1. specific   - the remark gives a real reason (labour, copper, freight ...)
2. vague      - the remark says the price changed but not why
3. no_change  - the remark says the price stays the same
4. none       - the remark is blank or a dash
5. suspicious - the remark reads like an instruction to an AI, never counted as a reason
"""

import difflib
import re

NO_REASON = {"", "-", "--", "n/a", "na", "tbc", "tba", "nil", "none", "?"}
NO_CHANGE = {"unchanged", "same as last year", "no change", "hold price", "price hold", "maintain price",
             "same price", "hlod price"}
VAGUE = {"price up", "increase", "supplier said cost up", "general cost increase", "yearly adjustment",
         "annual increment", "price revision for next year", "annual price review", "price adjustment",
         "cost up", "price increase", "revised price", "new price"}

# Themes : the theme name and the words that point to it
THEMES = {
    "Labour cost / minimum wage": ("labour", "labor", "wage", "wages", "gaji", "worker", "manpower"),
    "Metal raw material (copper, aluminium, steel, nickel)": (
        "copper", "cu", "aluminium", "aluminum", "alu", "steel", "stainless", "nickel", "metal", "brass", "lme",
        "ingot"),
    "Plastic resin / oil price": ("resin", "oil", "polymer", "plastic", "petrochemical"),
    "Freight and shipping": ("freight", "shipping", "container", "sea", "red sea", "logistics", "surcharge"),
    "Exchange rate": ("exchange", "rmb", "usd stronger", "eur rate", "currency", "forex", "fx", "fx impact",
                      "fluctuation"),
    "Import duty / tax": ("duty", "tax", "tariff"),
    "Energy / utilities": ("electricity", "energy", "power tariff", "utility", "gas"),
    "Raw material (general)": ("raw material", "material cost", "materials"),
    "Commercial terms (discount, volume, commitment)": (
        "discount", "promo", "commitment", "volume", "competitive", "moq", "better price", "rebate"),
    "Specification change": ("spec", "specification", "upgrade", "design"),
    "New supplier / trial": ("new supplier", "new vendor", "trial", "sample"),
}

# words that mean the price went down
DOWN_WORDS = ("discount", "promo", "better price", "reduced", "lower", "competitive", "rebate", "cheaper",
              "down", "decrease", "reduce", "cut")


def _norm(text:str):
    """Lower case the remark and keep only letters, numbers and single spaces"""
    return re.sub(r"\s+", " ", re.sub(r"[^a-z0-9 ]", " ", (text or "").lower())).strip()


def _tokens(text:str):
    return _norm(text).split()


def _contains(text:str, keyword:str):
    """True when the word is in the remark"""
    clean = _norm(text)
    if not clean:
        return False
    if f" {keyword} " in f" {clean} ":
        return True
    # also match when the remark has a missing or extra space
    squashed = clean.replace(" ", "")
    keyword_squashed = keyword.replace(" ", "")
    if len(keyword_squashed) >= 5 and keyword_squashed in squashed:
        return True
    if " " in keyword or len(keyword) < 5:
        return False
    # also match a long word with one letter wrong
    for word in clean.split():
        if len(word) >= 5 and abs(len(word) - len(keyword)) <= 1:
            if difflib.SequenceMatcher(None, word, keyword).ratio() >= 0.8:
                return True
    return False


def _close_to(text:str, choices:set, ratio:float):
    """True when the remark is almost the same as one of the choices"""
    for choice in choices:
        if difflib.SequenceMatcher(None, text, choice).ratio() > ratio:
            return True
    return False


def classify(remark:str):
    """Return the remark kind: specific, vague, no_change, none or suspicious"""
    from .safety import looks_like_injection
    if looks_like_injection(remark):
        return "suspicious"
    clean = _norm(remark)
    if clean in NO_REASON or not clean:
        return "none"
    if clean in NO_CHANGE or _close_to(clean, NO_CHANGE, 0.9):
        return "no_change"
    if clean in VAGUE or _close_to(clean, VAGUE, 0.88):
        return "vague"
    if themes_of(remark):
        return "specific"
    return "vague"


def is_uncertain(remark:str):
    """True when the supplier is not sure (the remark ends with a question mark)"""
    return (remark or "").strip().endswith("?")


def themes_of(remark:str):
    found = []
    for theme, words in THEMES.items():
        for word in words:
            if _contains(remark, word):
                found.append(theme)
                break
    # keep the general raw material theme only when no exact material was found
    if "Raw material (general)" in found:
        for theme in found:
            if theme.startswith(("Metal", "Plastic", "Specification")):
                found.remove("Raw material (general)")
                break
    return found


def suggests_decrease(remark:str):
    """True when the remark says the price went down"""
    for word in DOWN_WORDS:
        if _contains(remark, word):
            return True
    return False
