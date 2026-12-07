"""
This is where we match the supplier names people typed in Excel to the SAP vendor numbers (LFA1).

People write a short name, a city name or the full SAP name in capitals.
So we clean the names first (case, punctuation, company endings like SDN BHD), then accept:
1. an exact match
2. a match on the start of the name, when only one vendor starts that way
3. a close spelling match, when only one vendor is close
A name that does not match exactly one vendor stays unmatched and is flagged.
"""

import difflib
import re
from dataclasses import dataclass

# company endings we ignore when we compare names
SUFFIXES = {"SDN", "BHD", "CO", "LTD", "GMBH", "INC", "JSC", "CORP", "LIMITED", "PTE", "PLC", "LLC"}


def normalise(name:str):
    """Upper case the name, drop punctuation and company endings"""
    text = re.sub(r"[^A-Z0-9 ]", " ", (name or "").upper())
    words = [word for word in text.split() if word not in SUFFIXES]
    return " ".join(words)


@dataclass
class Match:
    vendor: str | None
    name: str | None
    how: str   # exact, prefix, fuzzy, none or ambiguous


class SupplierMatcher:
    def __init__(self, vendors:dict):
        self.vendors = vendors
        self.by_norm = {normalise(v.name): v for v in vendors.values()}
        self._cache = {}

    def match(self, raw:str):
        """Find the one SAP vendor for a typed supplier name"""
        if raw in self._cache:
            return self._cache[raw]
        name = normalise(raw)
        result = Match(None, None, "none")
        if not name:
            result = Match(None, None, "none")
        elif name in self.by_norm:
            vendor = self.by_norm[name]
            result = Match(vendor.vendor, vendor.name, "exact")
        else:
            starts = [v for key, v in self.by_norm.items() if key.startswith(name + " ") or key == name]
            if len(starts) == 1:
                result = Match(starts[0].vendor, starts[0].name, "prefix")
            elif len(starts) > 1:
                result = Match(None, None, "ambiguous")
            else:
                close = difflib.get_close_matches(name, list(self.by_norm), n=2, cutoff=0.88)
                if len(close) == 1:
                    vendor = self.by_norm[close[0]]
                    result = Match(vendor.vendor, vendor.name, "fuzzy")
        self._cache[raw] = result
        return result
