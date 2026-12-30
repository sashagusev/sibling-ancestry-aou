"""Makes nlsy79_sibling_income_pairs.csv, the national table that notebooks/05_simulation.ipynb reads, from the public-use NLSY79.

What the table is. For Black sibling pairs of the National Longitudinal Survey of Youth 1979, and for each survey year
from 2006 to 2020, how many pairs fall in each combination of the two siblings' household income brackets. It holds
counts of pairs of a public survey and nothing else. The notebook uses it to say how alike siblings' incomes are in a
national sample, once that sample is reweighted to the income mix of the siblings in hand.

How to get the input. In the NLS Investigator (nlsinfo.org/investigator, no account needed as a guest), choose the cohort
NLSY79 and make an extract with these variables, then download it as a comma-separated file:
  R0000100                 respondent's identifier
  R0000149                 identifier of the 1979 household
  R0000150 to R0000159     identifiers of the other interviewed young people of the household (five of them) and each
                           one's relationship to the respondent (6 = brother, 7 = sister)
  R0214700                 race/ethnicity of the screener (2 = Black)
  T0987800 T2210000 T3107800 T4112300 T5022600 T5770800 T8218700 T8787900
                           total net family income in the past calendar year, surveys of 2006 to 2020

What the script does.
  - Sibling pairs: two respondents of one 1979 household, one of whom names the other as brother or sister; both Black.
  - Income of each survey (it is the year before the survey's) is put in 2019 dollars with the consumer price index
    (CPI-U, annual averages of the Bureau of Labor Statistics, typed in below) and then in the nine brackets of the
    All of Us survey question: under 10, 10 to 25, 25 to 35, 35 to 50, 50 to 75, 75 to 100, 100 to 150, 150 to 200
    thousand dollars, and 200 thousand or more; numbered 1 to 9.
  - For each survey year, the pairs in which both siblings have an income are counted by their two brackets (the lower
    one first).
  - The same counts are made for DRAWS bootstrap samples of the 1979 households (drawn with replacement), so that the
    notebook can give a standard error that allows for several pairs coming from one household.

Columns of the table: draw (0 = the sample as it is; 1 to DRAWS = bootstrap draws), year, bracket_a, bracket_b, pairs.

Run: python3 -I make_nlsy79_table.py EXTRACT.csv [OUT.csv]
"""
import sys
from pathlib import Path

import numpy as np
import pandas as pd

CPI = {2005: 195.3, 2007: 207.3, 2009: 214.5, 2011: 224.9, 2013: 233.0, 2015: 237.0, 2017: 245.1, 2019: 255.7}      # CPI-U, annual average (Bureau of Labor Statistics)
INCOME = {2006: "T0987800", 2008: "T2210000", 2010: "T3107800", 2012: "T4112300", 2014: "T5022600", 2016: "T5770800", 2018: "T8218700", 2020: "T8787900"}
EDGES = [10e3, 25e3, 35e3, 50e3, 75e3, 100e3, 150e3, 200e3]
OTHERS = [("R0000150", "R0000151"), ("R0000152", "R0000153"), ("R0000154", "R0000155"), ("R0000156", "R0000157"), ("R0000158", "R0000159")]
DRAWS = 200
SEED = 20261203


def sibling_pairs(d):
    """Pairs of Black respondents one of whom names the other as brother or sister: (array of the two identifiers, the pairs' 1979 household)."""
    black = d["R0214700"] == 2
    pairs = set()
    for other, relation in OTHERS:
        ok = d[relation].isin([6, 7]) & d[other].notna()
        for a, b in zip(d.index[ok], d.loc[ok, other].astype(int)):
            if b in d.index and a != b and black[a] and black[b]:
                pairs.add((min(a, b), max(a, b)))
    pairs = np.array(sorted(pairs))
    household = d["R0000149"].reindex(pairs[:, 0]).to_numpy()
    assert (household == d["R0000149"].reindex(pairs[:, 1]).to_numpy()).all(), "a pair's two siblings are not of one 1979 household"
    return pairs, household


def main(extract, out):
    d = pd.read_csv(extract)
    d = d.where(d >= 0)                                       # negative codes: refusal, don't know, skip, not interviewed
    d["id"] = d["R0000100"].astype(int)
    d = d.set_index("id")
    pairs, household = sibling_pairs(d)
    cells = {}
    for year, column in INCOME.items():
        real = d[column] * CPI[2019] / CPI[year - 1]
        bracket = pd.Series(np.where(real.notna(), np.digitize(real.fillna(0), EDGES) + 1, np.nan), index=d.index)
        b1, b2 = bracket.reindex(pairs[:, 0]).to_numpy(), bracket.reindex(pairs[:, 1]).to_numpy()
        ok = ~np.isnan(b1) & ~np.isnan(b2)
        cells[year] = (np.minimum(b1, b2)[ok].astype(int), np.maximum(b1, b2)[ok].astype(int), household[ok])
    households = np.unique(household)
    rng = np.random.default_rng(SEED)
    rows = []
    for draw in range(DRAWS + 1):
        times = pd.Series(1, index=households) if draw == 0 else pd.Series(rng.choice(households, size=len(households), replace=True)).value_counts()
        for year, (lower, upper, hh) in cells.items():
            weight = times.reindex(hh).fillna(0).to_numpy()
            table = pd.DataFrame({"bracket_a": lower, "bracket_b": upper, "pairs": weight}).groupby(["bracket_a", "bracket_b"], as_index=False).pairs.sum()
            table = table[table.pairs > 0]
            rows.append(table.assign(draw=draw, year=year))
    result = pd.concat(rows, ignore_index=True)[["draw", "year", "bracket_a", "bracket_b", "pairs"]].astype(int)
    result.to_csv(out, index=False)
    first = result[result.draw == 0]
    print(f"Black sibling pairs: {len(pairs):,} in {len(households):,} households of 1979; pairs with both incomes, by survey year: "
          + ", ".join(f"{y} {int(first.pairs[first.year == y].sum())}" for y in INCOME))
    print(f"written: {out} ({len(result):,} rows; draws 0 to {DRAWS})")


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2] if len(sys.argv) > 2 else str(Path(__file__).resolve().parent / "nlsy79_sibling_income_pairs.csv"))
