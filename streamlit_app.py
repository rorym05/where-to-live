from pathlib import Path

import pandas as pd
import streamlit as st

DATA_FILE = Path(__file__).parent / "data_clean" / "county_factors.csv"

FACTORS = [
    {
        "column": "rent_share",
        "name": "Affordable rent",
        "help": "A year of typical rent as a percent of the median household income. Lower is better.",
        "label": "Rent (% of income)",
        "higher_is_better": False,
    },
    {
        "column": "unemployment_rate",
        "name": "Low unemployment",
        "help": "Percent of the labor force without a job. Lower is better.",
        "label": "Unemployment (%)",
        "higher_is_better": False,
    },
    {
        "column": "movers_per_1000",
        "name": "People moving in",
        "help": "People moving in from other US counties minus people moving out, per 1,000 residents. Higher is better.",
        "label": "Net movers per 1,000",
        "higher_is_better": True,
    },
    {
        "column": "finance_jobs_per_1000",
        "name": "Finance jobs",
        "help": "Private finance and insurance jobs per 1,000 residents. Higher is better.",
        "label": "Finance jobs per 1,000",
        "higher_is_better": True,
    },
]


@st.cache_data
def load_counties():
    """Counties with all four factors, each factor also scored from 0 to 100."""
    table = pd.read_csv(DATA_FILE, dtype={"GEOID": str})
    table = table.dropna(subset=[f["column"] for f in FACTORS]).copy()
    for f in FACTORS:
        # Percent of counties this county does at least as well as. The best scores 100.
        table[f["column"] + "_score"] = 100 * table[f["column"]].rank(
            pct=True, ascending=f["higher_is_better"], method="max"
        )
    table["County"] = table["NAME"] + ", " + table["USPS"]
    return table


def rank_counties(table, weights):
    """Fit score = weighted average of the four factor scores."""
    weighted = sum(table[column + "_score"] * weight for column, weight in weights.items())
    ranked = table.assign(fit_score=weighted / sum(weights.values()))
    ranked = ranked.sort_values(["fit_score", "County"], ascending=[False, True])
    ranked["Rank"] = range(1, len(ranked) + 1)
    return ranked


st.set_page_config(page_title="Where Should a Finance Graduate Live?", page_icon="🏙️", layout="wide")

st.title("Where should a finance graduate live?")
st.write("Tell us what matters to you, and we'll rank US counties by how well they fit.")

st.header("What matters to you?")
st.write("Rate each one from 0 (don't care) to 10 (care a lot).")

ratings = {}
left, right = st.columns(2)
for i, f in enumerate(FACTORS):
    with (left if i % 2 == 0 else right):
        ratings[f["column"]] = st.slider(f["name"], 0, 10, 5, help=f["help"], key=f["column"])

total = sum(ratings.values())
if total == 0:
    st.warning("Move at least one slider above 0 to see a ranking.")
    st.stop()

st.subheader("Your weights")
st.caption("How much each factor counts toward a county's fit score.")
for box, f in zip(st.columns(len(FACTORS)), FACTORS):
    box.metric(f["name"], f"{100 * ratings[f['column']] / total:.0f}%")

counties = load_counties()
ranked = rank_counties(counties, ratings)

st.header("Your top counties")
how_many = st.radio("How many to show", [10, 25, 50], horizontal=True)

shown = ranked.head(how_many)[["Rank", "County", "fit_score"] + [f["column"] for f in FACTORS]]
column_config = {"fit_score": st.column_config.NumberColumn("Fit score (0 to 100)", format="%.1f")}
for f in FACTORS:
    column_config[f["column"]] = st.column_config.NumberColumn(f["label"], format="%.1f")

st.dataframe(shown, hide_index=True, column_config=column_config, width="stretch")
st.caption(
    f"{len(ranked):,} counties are ranked. Counties missing any of the four values are left out. "
    "\"Per 1,000\" means per 1,000 residents."
)
