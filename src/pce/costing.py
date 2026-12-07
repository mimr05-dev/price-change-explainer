"""
This is how SAP costs a BOM, done again from the exported files.

The rule is written at the bottom of every Old Product Bom sheet, and we checked it against
SAP_EXPORT_COSTED_BOM.csv for every product:

1. unit cost of a component = average over every supplier price valid on the costing date of
   (price / price unit) x (MYR for 1 unit of the currency, latest rate valid on that date),
   rounded to 5 decimals
2. line value = quantity x unit cost, rounded to 4 decimals
3. product material cost = sum of the line values

SAP works in floating point and rounds the same way as python round(),
so we do the same here to get the same figures as SAP to the last digit.
"""

import datetime as dt
from dataclasses import dataclass

from .sap_exports import fx_on


@dataclass
class Offer:
    vendor: str
    vendor_name: str
    price: float
    currency: str
    per: float
    rate: float
    valid_from: dt.date
    source: str
    precise_source: str | None = None   # price list row that gave the 4 decimal price

    @property
    def myr_per_unit(self):
        """MYR for one unit of the component from this supplier"""
        return float(self.price) / float(self.per) * float(self.rate)


def unit_cost(offers:list):
    """Average MYR per unit over all suppliers, rounded to 5 decimals"""
    if not offers:
        return None
    values = [offer.myr_per_unit for offer in offers]
    return round(sum(values) / len(values), 5)


def line_value(qty:float, unit:float):
    return round(float(qty) * unit, 4)


def offers_on(conditions:list, rates:list, material:str, on:dt.date):
    """Every supplier price of the material that is valid on the date"""
    out = []
    for c in conditions:
        if c.material == material and c.valid_from <= on <= c.valid_to:
            rate = float(fx_on(rates, c.currency, on))
            out.append(Offer(c.vendor, c.vendor_name, float(c.price), c.currency, float(c.per), rate,
                             c.valid_from, c.source))
    return sorted(out, key=lambda o: o.vendor)
