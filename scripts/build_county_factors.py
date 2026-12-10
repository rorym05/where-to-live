"""Build the one table the website reads: four factors per county.

Spine: data_clean/county_table_finance.csv, all rows kept.
Joined by GEOID: rent from county_table_rent.csv, unemployment rate and
median household income from county_table_unemployment.csv, and each county's
center point from the Census gazetteer in data_raw.
Output: data_clean/county_factors.csv
"""
import io
import zipfile
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
CLEAN = ROOT / "data_clean"
GAZETTEER = ROOT / "data_raw" / "2025_Gaz_counties_national_2026-10-13.zip"


def load(name):
    return pd.read_csv(CLEAN / name, dtype={"GEOID": str, "USPS": str}, keep_default_na=False, na_values=[""])


def report(step, table):
    print(f"{step}: rows {len(table)}, columns {table.shape[1]}, "
          f"total of POPESTIMATE2024 {int(table['POPESTIMATE2024'].sum()):,}")


def join(spine, other, columns, label):
    if not (spine["GEOID"].is_unique and other["GEOID"].is_unique):
        raise SystemExit(f"{label}: GEOID is not unique")
    out = spine.merge(other[["GEOID"] + columns], on="GEOID", how="left", validate="one_to_one")
    matched = int(spine["GEOID"].isin(other["GEOID"]).sum())
    print(f"{label}: rows in {len(spine)} and {len(other)}, rows out {len(out)}, matched {matched}, "
          f"unmatched spine {len(spine) - matched}, unmatched other {int((~other['GEOID'].isin(spine['GEOID'])).sum())}")
    report(label, out)
    return out


table = load("county_table_finance.csv")
report("Start", table)
table = join(table, load("county_table_rent.csv"), ["rent_2026_09"], "Rent join")
table = join(table, load("county_table_unemployment.csv"),
             ["Unemployment_rate_2023", "Median_Household_Income_2022"], "Unemployment and income join")

table["rent_share"] = (100 * 12 * table["rent_2026_09"] / table["Median_Household_Income_2022"]).round(6)
table["unemployment_rate"] = table["Unemployment_rate_2023"]
table["movers_per_1000"] = (1000 * table["DOMESTICMIG2024"] / table["POPESTIMATE2024"]).round(6)

# Map location: each county's center point from the Census gazetteer.
with zipfile.ZipFile(GAZETTEER) as z:
    text = z.read(z.namelist()[0]).decode("utf-8-sig")
places = pd.read_csv(io.StringIO(text), sep="|", dtype=str, keep_default_na=False)
places.columns = places.columns.str.strip()
places["latitude"] = pd.to_numeric(places["INTPTLAT"].str.strip())
places["longitude"] = pd.to_numeric(places["INTPTLONG"].str.strip())
table = join(table, places, ["latitude", "longitude"], "Location join")

factors = ["rent_share", "unemployment_rate", "movers_per_1000", "finance_jobs_per_1000"]
keep = ["GEOID", "USPS", "NAME", "POPESTIMATE2024", "rent_2026_09", "Median_Household_Income_2022",
        "latitude", "longitude"] + factors
table = table[keep]
report("Factor columns", table)
for f in factors:
    print(f"{f}: {int(table[f].notna().sum())} counties")
print(f"All four factors: {int(table[factors].notna().all(axis=1).sum())} counties")

table.to_csv(CLEAN / "county_factors.csv", index=False, encoding="utf-8")
