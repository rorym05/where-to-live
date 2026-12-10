import html
from pathlib import Path
from urllib.parse import quote

import altair as alt
import pandas as pd
import pydeck as pdk
import streamlit as st

DATA_FILE = Path(__file__).parent / "data_clean" / "county_factors.csv"

# Chart colors for the dark theme, chosen to stay distinct for color-blind readers.
CHART_COLORS = {
    "factors": ["#338ced", "#e76624", "#00a888", "#d28e05"],
    "counties": ["#e24d8b", "#0aac23"],
    "surface": "#111a45",
    "text": "#eef1ff",
}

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


# Six trade-offs: every possible pair of the four factors, so each factor appears three times.
QUIZ = [
    ("It's your first apartment. What matters more?",
     ("rent_share", "Rent that leaves me money to save"),
     ("finance_jobs_per_1000", "Lots of finance employers nearby")),
    ("Money is tight this year. Which would help you sleep?",
     ("rent_share", "A cheaper place to live"),
     ("unemployment_rate", "Knowing jobs are easy to find")),
    ("Pick your neighborhood.",
     ("rent_share", "Quiet and affordable"),
     ("movers_per_1000", "Buzzing with new arrivals")),
    ("Your company has a round of layoffs. What do you want around you?",
     ("unemployment_rate", "A county where very few people are out of work"),
     ("finance_jobs_per_1000", "Plenty of other finance firms to apply to")),
    ("Where would you rather start out?",
     ("unemployment_rate", "A steady, dependable job market"),
     ("movers_per_1000", "A place people are rushing to")),
    ("Five years from now, you'd like to be...",
     ("movers_per_1000", "Growing along with an up-and-coming county"),
     ("finance_jobs_per_1000", "Climbing the ladder in a finance hub")),
]


def quiz_ratings(picks):
    """Slider rating for each factor: 1, plus 3 for every time it was picked."""
    return {f["column"]: 1 + 3 * picks.count(f["column"]) for f in FACTORS}


def apply_quiz():
    """Runs when the quiz is submitted: turn the answers into slider settings."""
    picks = []
    for i, (_, first, second) in enumerate(QUIZ):
        answer = st.session_state.get(f"quiz_{i}")
        if answer is None:
            st.session_state["quiz_message"] = ("warning", "Answer all six questions to set your priorities.")
            return
        picks.append(first[0] if answer == first[1] else second[0])

    ratings = quiz_ratings(picks)
    for column, rating in ratings.items():
        st.session_state[column] = rating
    best = max(ratings.values())
    favorites = [f["name"].lower() for f in FACTORS if ratings[f["column"]] == best]
    st.session_state["quiz_message"] = (
        "success",
        f"Your priorities are set. You care most about {' and '.join(favorites)}.",
    )


def clear_quiz_message():
    st.session_state.pop("quiz_message", None)


def quiz():
    with st.form("quiz"):
        for i, (question, first, second) in enumerate(QUIZ):
            st.radio(f"{i + 1}. {question}", [first[1], second[1]], index=None, key=f"quiz_{i}")
        st.form_submit_button("Set my priorities", type="primary", on_click=apply_quiz)

    if "quiz_message" in st.session_state:
        kind, text = st.session_state["quiz_message"]
        (st.success if kind == "success" else st.warning)(text)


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
    ranked["typical_score"] = ranked["fit_score"].median()  # of all counties, before any size filter
    return ranked


# The smallest population a visitor will accept.
SIZES = {"Any size": 0, "50,000+": 50_000, "100,000+": 100_000, "250,000+": 250_000}


def of_size(ranked, size):
    """Keep counties with at least that many people and renumber them. Fit scores don't change."""
    kept = ranked[ranked["POPESTIMATE2024"] >= SIZES[size]]
    return kept.assign(Rank=range(1, len(kept) + 1))


RENT_LIMIT = 30  # the common guideline: rent at or under 30% of pay before taxes


def rent_of_pay(monthly_rent, salary):
    """A year of rent as a percent of the visitor's own yearly salary."""
    return 100 * 12 * monthly_rent / salary


def compare_counties(a, b, number_ranked, salary=None):
    """One row per measure: both counties' values and which one does better."""
    # (measure, column, how to write the value, higher is better; None = no winner)
    measures = [
        ("Fit score (0 to 100)", "fit_score", "{:.1f}", True),
        (f"Rank (out of {number_ranked:,})", "Rank", "{:,.0f}", False),
    ]
    measures += [(f["label"], f["column"], "{:.1f}", f["higher_is_better"]) for f in FACTORS]
    measures += [
        ("Typical monthly rent, Sept. 2026", "rent_2026_09", "${:,.0f}", None),
        ("Median household income, 2022", "Median_Household_Income_2022", "${:,.0f}", None),
    ]
    if salary:
        a, b = a.copy(), b.copy()
        for county in (a, b):
            county["rent_of_pay"] = rent_of_pay(county["rent_2026_09"], salary)
        measures.insert(2, ("Rent (% of your pay)", "rent_of_pay", "{:.1f}", False))

    rows = []
    for measure, column, style, higher_is_better in measures:
        shown_a, shown_b = style.format(a[column]), style.format(b[column])
        if higher_is_better is None:
            better = ""
        elif shown_a == shown_b:
            better = "Tie"
        else:
            better = a["County"] if (a[column] > b[column]) == higher_is_better else b["County"]
        rows.append({"Measure": measure, a["County"]: shown_a, b["County"]: shown_b, "Which is better": better})
    return pd.DataFrame(rows)


def top_ten_points(ranked, ratings):
    """For the top 10 counties, the points each factor adds to the fit score."""
    total = sum(ratings.values())
    rows = []
    for _, county in ranked.head(10).iterrows():
        for order, f in enumerate(FACTORS):
            score = county[f["column"] + "_score"]
            rows.append({
                "County": county["County"],
                "Factor": f["name"],
                "Order": order,
                "Points": score * ratings[f["column"]] / total,
                "Factor score": score,
                "Fit score": county["fit_score"],
            })
    return pd.DataFrame(rows)


def top_ten_chart(points, colors):
    """Stacked bars: each bar's length is the fit score, split by factor."""
    counties = list(points["County"].unique())
    y = alt.Y("County:N", sort=counties, title=None, axis=alt.Axis(labelLimit=220))
    x_scale = alt.Scale(domain=[0, 110])
    x_axis = alt.Axis(values=[0, 20, 40, 60, 80, 100])

    bars = alt.Chart(points).mark_bar(stroke=colors["surface"], strokeWidth=2).encode(
        x=alt.X("Points:Q", title="Fit score (points out of 100)", scale=x_scale, axis=x_axis),
        y=y,
        color=alt.Color(
            "Factor:N",
            scale=alt.Scale(domain=[f["name"] for f in FACTORS], range=colors["factors"]),
            legend=alt.Legend(orient="top", title=None),
        ),
        order=alt.Order("Order:Q"),
        tooltip=[
            alt.Tooltip("County:N"),
            alt.Tooltip("Factor:N"),
            alt.Tooltip("Factor score:Q", title="Factor score (0 to 100)", format=".1f"),
            alt.Tooltip("Points:Q", title="Points added", format=".1f"),
            alt.Tooltip("Fit score:Q", title="Total fit score", format=".1f"),
        ],
    )
    totals = points.drop_duplicates("County")
    labels = alt.Chart(totals).mark_text(align="left", dx=5, color=colors["text"]).encode(
        x=alt.X("Fit score:Q", scale=x_scale),
        y=y,
        text=alt.Text("Fit score:Q", format=".1f"),
    )
    return (bars + labels).properties(height=380)


def comparison_scores(a, b):
    """Both counties' 0-to-100 score on each factor, with the actual value."""
    rows = []
    for f in FACTORS:
        for county in (a, b):
            rows.append({
                "Factor": f["name"],
                "County": county["County"],
                "Score": county[f["column"] + "_score"],
                "Actual": f"{county[f['column']]:.1f}",
                "Measured as": f["label"],
            })
    return pd.DataFrame(rows)


def comparison_chart(scores, colors):
    """Side-by-side bars for two counties, one pair per factor."""
    counties = list(scores["County"].unique())
    base = alt.Chart(scores).encode(
        y=alt.Y("Factor:N", sort=[f["name"] for f in FACTORS], title=None, axis=alt.Axis(labelLimit=220)),
        yOffset=alt.YOffset("County:N", sort=counties),
        x=alt.X(
            "Score:Q",
            title="Factor score (0 to 100, higher is better)",
            scale=alt.Scale(domain=[0, 110]),
            axis=alt.Axis(values=[0, 20, 40, 60, 80, 100]),
        ),
        tooltip=[
            alt.Tooltip("County:N"),
            alt.Tooltip("Factor:N"),
            alt.Tooltip("Score:Q", title="Factor score (0 to 100)", format=".1f"),
            alt.Tooltip("Measured as:N"),
            alt.Tooltip("Actual:N", title="Actual value"),
        ],
    )
    bars = base.mark_bar(cornerRadiusEnd=4, stroke=colors["surface"], strokeWidth=2).encode(
        color=alt.Color(
            "County:N",
            scale=alt.Scale(domain=counties, range=colors["counties"]),
            legend=alt.Legend(orient="top", title=None, labelLimit=250),
        )
    )
    labels = base.mark_text(align="left", dx=5, color=colors["text"]).encode(
        text=alt.Text("Score:Q", format=".0f")
    )
    return (bars + labels).properties(height=300)


def skyline_svg():
    """A strip of city buildings with lit windows, drawn here so no image file is needed."""
    # Each building is (width, height). Together they are 1200 wide, so the strip repeats cleanly.
    buildings = [
        (70, 90), (50, 150), (80, 110), (40, 195), (65, 130), (90, 75), (55, 170), (75, 100),
        (45, 215), (85, 125), (60, 160), (70, 85), (50, 185), (95, 105), (60, 145), (80, 95),
        (55, 175), (75, 115),
    ]
    shapes = []
    x = 0
    for n, (width, height) in enumerate(buildings):
        top = 230 - height
        shapes.append(f'<rect x="{x}" y="{top}" width="{width - 4}" height="{height}" fill="#080d26"/>')
        for row, y in enumerate(range(top + 10, 220, 18)):
            for col, wx in enumerate(range(x + 8, x + width - 14, 14)):
                if (n * 7 + row * 5 + col * 3) % 11 < 3:  # light some windows, leave most dark
                    shapes.append(f'<rect x="{wx}" y="{y}" width="5" height="7" fill="#ffd166" opacity="0.75"/>')
        x += width
    # Slightly see-through, so text that scrolls over the buildings stays easy to read.
    return (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1200 230">'
        f'<g opacity="0.55">{"".join(shapes)}</g></svg>'
    )


def rising_chart_svg():
    """A faint stock chart climbing across the sky."""
    line = "0,360 90,330 160,345 250,280 330,300 420,230 500,255 600,190 690,215 780,140 870,165 1000,40"
    return (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1000 400" preserveAspectRatio="none">'
        f'<polyline points="{line}" fill="none" stroke="#3dffa8" stroke-width="3" opacity="0.22"/></svg>'
    )


def page_background():
    """The sunset-over-the-city background, and see-through panels for the cards."""
    skyline = "data:image/svg+xml," + quote(skyline_svg())
    chart = "data:image/svg+xml," + quote(rising_chart_svg())
    return f"""
<style>
  .stApp {{
    background-color: #111a45;
    background-image: url("{skyline}"), url("{chart}"),
      linear-gradient(180deg, #0c1440 0%, #1c2573 38%, #47297c 66%, #8c3a74 86%, #ac4a58 100%);
    background-repeat: repeat-x, no-repeat, no-repeat;
    background-position: left bottom, center, center;
    background-size: 574px 110px, 100% 75%, 100% 100%;
    background-attachment: fixed;
  }}
  [data-testid="stHeader"] {{ background: rgba(10, 16, 48, 0.9); }}
  [data-testid="stMetric"], [data-testid="stForm"], [class*="st-key-card"] {{
    background: rgba(12, 19, 54, 0.92);
  }}
  [data-testid="stTable"] table {{ background: #0c1336; }}
</style>
"""


def ticker_symbol(county):
    """A stock-style symbol: first four letters of the county's name, then its state."""
    letters = "".join(ch for ch in county["NAME"] if ch.isalpha())[:4].upper()
    return f"{letters}.{county['USPS']}"


def ticker_tape(ranked):
    """The visitor's top 10 counties scrolling by like stock quotes."""
    typical = ranked["typical_score"].iloc[0]
    quotes = "".join(
        f'<span class="quote"><span class="symbol">{html.escape(ticker_symbol(county))}</span> '
        f'{html.escape(county["County"])} <b>{county["fit_score"]:.1f}</b> '
        f'<span class="up">▲{county["fit_score"] - typical:.1f}</span></span>'
        for _, county in ranked.head(10).iterrows()
    )
    # The quotes appear twice so the loop has no gap.
    return f"""
<style>
  .tape {{ overflow: hidden; white-space: nowrap; padding: 10px 0; background: #080d26;
          border-top: 1px solid #4b5aa0; border-bottom: 1px solid #4b5aa0;
          font-family: 'IBM Plex Mono', monospace; font-size: 14px; color: #e6edf3; }}
  .reel {{ display: inline-block; width: max-content; animation: roll 60s linear infinite; }}
  .tape:hover .reel {{ animation-play-state: paused; }}
  .quote {{ margin-right: 48px; }}
  .symbol {{ color: #ffbf24; font-weight: 700; }}
  .up {{ color: #2ee58f; }}
  @keyframes roll {{ from {{ transform: translateX(0); }} to {{ transform: translateX(-50%); }} }}
  @media (prefers-reduced-motion: reduce) {{ .reel {{ animation: none; }} .tape {{ overflow-x: auto; }} }}
</style>
<div class="tape"><div class="reel">{quotes}{quotes}</div></div>
"""


def stock_cards(ranked):
    """The top three counties, shown like stock quotes."""
    typical = ranked["typical_score"].iloc[0]
    salary = st.session_state.get("salary")
    for box, (_, county) in zip(st.columns(3), ranked.head(3).iterrows()):
        box.metric(
            f"#{county['Rank']} · {ticker_symbol(county)}",
            f"{county['fit_score']:.1f}",
            f"{county['fit_score'] - typical:+.1f} vs. typical county",
            border=True,
        )
        if salary:
            share = rent_of_pay(county["rent_2026_09"], salary)
            rent = f"{'✅' if share <= RENT_LIMIT else '⚠️'} rent {share:.1f}% of your pay"
        else:
            rent = f"rent {county['rent_share']:.1f}% of income"
        box.caption(f"**{county['County']}** · {rent} · {county['unemployment_rate']:.1f}% unemployment")


def county_map(ranked, how_many):
    """Every ranked county as a dot, with the visitor's top counties in gold."""
    dots = ranked[["County", "Rank", "fit_score", "latitude", "longitude"]].copy()
    dots["score"] = dots["fit_score"].map("{:.1f}".format)
    # Other counties: dim blue for a weak fit, bright blue for a strong one.
    low, high = (45, 62, 94), (96, 176, 255)
    strength = (dots["fit_score"] - dots["fit_score"].min()) / max(
        dots["fit_score"].max() - dots["fit_score"].min(), 1
    )
    dots["color"] = [[int(a + (b - a) * s) for a, b in zip(low, high)] + [200] for s in strength]
    top = dots.head(how_many).assign(color=[[255, 191, 36, 255]] * how_many)
    others = dots.iloc[how_many:]

    def layer(data, radius, outline):
        return pdk.Layer(
            "ScatterplotLayer",
            data=data,
            get_position=["longitude", "latitude"],
            get_fill_color="color",
            get_radius=radius,
            radius_units=pdk.types.String("pixels"),
            stroked=outline,
            get_line_color=[255, 255, 255],
            line_width_min_pixels=1 if outline else 0,
            pickable=True,
        )

    return pdk.Deck(
        layers=[layer(others, 3, False), layer(top, 7, True)],
        initial_view_state=pdk.ViewState(latitude=38.5, longitude=-96, zoom=3),
        map_style=None,
        tooltip={"text": "{County}\nRank {Rank}\nFit score {score}"},
    )


def keep_settings():
    """Streamlit forgets a control's value when its screen isn't showing. This keeps them."""
    defaults = {f["column"]: 5 for f in FACTORS}
    defaults.update(
        how_many=10, county_size="Any size", county_a="Benton County, AR", county_b="Washington County, AR"
    )
    for key, value in defaults.items():
        st.session_state[key] = st.session_state.get(key, value)
    # These start empty, so only carry them over once the visitor has filled them in.
    for key in ["salary"] + [f"quiz_{i}" for i in range(len(QUIZ))]:
        if key in st.session_state:
            st.session_state[key] = st.session_state[key]


def current_ratings():
    return {f["column"]: st.session_state[f["column"]] for f in FACTORS}


def go_button(label, screen, primary=True):
    """A button that takes the visitor to another screen."""
    if st.button(label, key=f"go_{screen}", type="primary" if primary else "secondary"):
        st.switch_page(SCREENS[screen])


def show_weights(ratings):
    total = sum(ratings.values())
    st.subheader("Your weights")
    st.caption("How much each factor counts toward a county's fit score.")
    for box, f in zip(st.columns(len(FACTORS)), FACTORS):
        box.metric(f["name"], f"{100 * ratings[f['column']] / total:.0f}%", border=True)


def your_ranking(every_size=False):
    """The ranked counties for the current settings, or None if every slider is at 0."""
    ratings = current_ratings()
    total = sum(ratings.values())
    if total == 0:
        st.warning("All your sliders are at 0. Set at least one above 0 to see a ranking.")
        go_button("Go to my priorities", "priorities")
        return None
    st.caption(
        "Your weights: "
        + " · ".join(f"{f['name']} {100 * ratings[f['column']] / total:.0f}%" for f in FACTORS)
    )
    ranked = rank_counties(load_counties(), ratings)
    return ranked if every_size else of_size(ranked, st.session_state["county_size"])


def size_picker():
    st.radio(
        "County size (minimum population)", list(SIZES), horizontal=True, key="county_size",
        help="Skip small places. This hides smaller counties without changing anyone's fit score.",
    )


def salary_picker():
    st.number_input(
        "💵 Your starting salary (optional, per year before taxes)",
        min_value=1_000, max_value=1_000_000, step=1_000, value=None, key="salary",
        placeholder="Type your salary and press Enter",
        help="See how much of your own pay rent would take. This doesn't change anyone's fit score.",
    )


def salary_summary(ranked):
    """One sentence: the rent this salary can carry, and how many listed counties fit under it."""
    salary = st.session_state.get("salary")
    if not salary:
        return
    most = salary * RENT_LIMIT / 100 / 12
    fits = int((rent_of_pay(ranked["rent_2026_09"], salary) <= RENT_LIMIT).sum())
    message = (
        f"On \\${salary:,.0f} a year, rent up to \\${most:,.0f} a month stays within {RENT_LIMIT}% of your pay. "
        f"Typical rent is that low in {fits:,} of the {len(ranked):,} counties in your list."
    )
    (st.success if fits else st.warning)(message)


def how_many_picker():
    return st.radio("How many to show", [10, 25, 50], horizontal=True, key="how_many")


def home_screen():
    st.title("Where should a finance graduate live?")
    st.write("Welcome to the County Exchange. Tell us what matters to you, and we'll rank US counties like stocks.")

    counties = load_counties()
    first, second, third = st.columns(3)
    first.metric("Counties listed", f"{len(counties):,}", border=True)
    second.metric("Factors tracked", len(FACTORS), border=True)
    ratings = current_ratings()
    if sum(ratings.values()) > 0:
        top = of_size(rank_counties(counties, ratings), st.session_state["county_size"]).iloc[0]
        third.metric("Your current #1", ticker_symbol(top), border=True)
        third.caption(top["County"])

    st.subheader("Pick how to start")
    left, right = st.columns(2)
    with left.container(border=True, height="stretch", key="card_quiz"):
        st.markdown("### 🔔 Take the quiz")
        st.write("Six quick trade-offs, and we set your priorities for you.")
        go_button("Start the quiz →", "quiz")
    with right.container(border=True, height="stretch", key="card_own"):
        st.markdown("### 🎚️ Do it yourself")
        st.write("Rate each factor from 0 to 10 yourself.")
        go_button("Set my priorities →", "priorities", primary=False)

    st.subheader("What we track")
    for box, icon, f in zip(st.columns(len(FACTORS)), ["🏠", "💼", "🚚", "🏦"], FACTORS):
        with box.container(border=True, height="stretch", key=f"card_{f['column']}"):
            st.markdown(f"### {icon}")
            st.markdown(f"**{f['name']}**")
            st.caption(f["help"])

    go_button("📘 How this works", "how", primary=False)


def quiz_screen():
    st.header("🔔 Opening bell quiz")
    st.write("Six quick trade-offs. Pick the one that sounds more like you.")
    quiz()
    ratings = current_ratings()
    if st.session_state.get("quiz_message", ("",))[0] == "success":
        show_weights(ratings)
        go_button("See my rankings →", "rankings")


def priorities_screen():
    st.header("What matters to you?")
    st.write("Rate each one from 0 (don't care) to 10 (care a lot).")

    left, right = st.columns(2)
    for i, f in enumerate(FACTORS):
        with (left if i % 2 == 0 else right):
            st.slider(f["name"], 0, 10, help=f["help"], key=f["column"], on_change=clear_quiz_message)
    size_picker()
    salary_picker()

    ratings = current_ratings()
    if sum(ratings.values()) == 0:
        st.warning("Move at least one slider above 0 to see a ranking.")
        return
    show_weights(ratings)
    go_button("See my rankings →", "rankings")


def rankings_screen():
    st.header("📈 Your top counties")
    ranked = your_ranking()
    if ranked is None:
        return

    size_picker()
    salary_picker()
    salary_summary(ranked)
    stock_cards(ranked)
    how_many = how_many_picker()
    top = ranked.head(how_many)
    shown = top[["Rank", "County", "fit_score"] + [f["column"] for f in FACTORS]]
    column_config = {"fit_score": st.column_config.NumberColumn("Fit score (0 to 100)", format="%.1f")}
    for f in FACTORS:
        column_config[f["column"]] = st.column_config.NumberColumn(f["label"], format="%.1f")
    salary = st.session_state.get("salary")
    if salary:
        share = rent_of_pay(top["rent_2026_09"], salary)
        shown = shown.copy()
        shown.insert(3, "rent_of_pay", share)
        shown.insert(4, "within", share.map(lambda s: "✅ Yes" if s <= RENT_LIMIT else "⚠️ No"))
        column_config["rent_of_pay"] = st.column_config.NumberColumn("Rent (% of your pay)", format="%.1f")
        column_config["within"] = st.column_config.TextColumn(f"Within {RENT_LIMIT}%?")
    st.dataframe(shown, hide_index=True, column_config=column_config, width="stretch")
    size = st.session_state["county_size"]
    listed = (
        f"{len(ranked):,} counties are ranked."
        if size == "Any size"
        else f"{len(ranked):,} ranked counties have {size} people."
    )
    st.caption(
        f"{listed} Counties missing any of the four values are left out. "
        "\"Per 1,000\" means per 1,000 residents."
    )

    st.subheader("What drives the top 10 fit scores")
    st.altair_chart(top_ten_chart(top_ten_points(ranked, current_ratings()), CHART_COLORS), width="stretch")
    st.caption("Each bar is a county's fit score. The colors show how many points each factor adds.")
    go_button("See them on the map →", "map")


def map_screen():
    st.header("🗺️ Your top counties on the map")
    ranked = your_ranking()
    if ranked is None:
        return

    size_picker()
    how_many = how_many_picker()
    st.pydeck_chart(county_map(ranked, how_many), height=560)
    st.caption(
        f"Gold dots are your top {how_many}. Blue dots are the other counties in your list; a brighter blue "
        "means a better fit. Hover over a dot for details, and drag the map to see Alaska and Hawaii."
    )
    go_button("Compare two counties →", "compare")


def compare_screen():
    st.header("⚖️ Compare two counties")
    ranked = your_ranking(every_size=True)
    if ranked is None:
        return

    salary_picker()
    names = sorted(ranked["County"])
    box_a, box_b = st.columns(2)
    first = box_a.selectbox("First county", names, key="county_a")
    second = box_b.selectbox("Second county", names, key="county_b")

    if first == second:
        st.info("Pick two different counties to compare them.")
        return

    a = ranked[ranked["County"] == first].iloc[0]
    b = ranked[ranked["County"] == second].iloc[0]
    table = compare_counties(a, b, len(ranked), st.session_state.get("salary"))
    st.dataframe(table, hide_index=True, width="stretch")
    st.caption(
        "Fit score and rank follow your slider settings. This screen includes counties of every size. "
        "Counties missing any of the four values aren't in the lists."
    )

    st.subheader("Factor by factor")
    st.altair_chart(comparison_chart(comparison_scores(a, b), CHART_COLORS), width="stretch")
    st.caption(
        "A factor score of 90 means the county does at least as well as 90% of ranked counties "
        "on that factor. For rent and unemployment, a higher score means a lower rent share or rate."
    )
    go_button("← Change my priorities", "priorities", primary=False)


def how_this_works():
    """The methodology page: data, sources, weights, fit score and caveats."""
    everything = pd.read_csv(DATA_FILE, dtype={"GEOID": str})
    ranked = load_counties()
    missing = {f["column"]: int(everything[f["column"]].isna().sum()) for f in FACTORS}
    population_share = 100 * ranked["POPESTIMATE2024"].sum() / everything["POPESTIMATE2024"].sum()
    benton = ranked[ranked["GEOID"] == "05007"].iloc[0]
    benton_scores = [benton[f["column"] + "_score"] for f in FACTORS]

    st.header("How this works")
    st.write(
        "This site scores counties on four factors, combines those scores using "
        "your slider ratings, and ranks the counties from best to worst fit."
    )

    st.subheader("The four factors")
    st.table(pd.DataFrame([
        {
            "Factor": "Affordable rent",
            "What it measures": "12 months of typical rent as a percent of median household income",
            "Better when": "Lower",
            "Source": "Rent: Zillow Observed Rent Index. Income: U.S. Census Bureau, Small Area "
                      "Income and Poverty Estimates, via USDA Economic Research Service",
            "Date of data": "Rent: September 2026. Income: 2022",
        },
        {
            "Factor": "Low unemployment",
            "What it measures": "Percent of the labor force without a job",
            "Better when": "Lower",
            "Source": "Bureau of Labor Statistics, Local Area Unemployment Statistics, via USDA "
                      "Economic Research Service",
            "Date of data": "2023 average",
        },
        {
            "Factor": "People moving in",
            "What it measures": "People moving in from other US counties minus people moving out, "
                                "per 1,000 residents",
            "Better when": "Higher",
            "Source": "U.S. Census Bureau, Population Estimates, Vintage 2024",
            "Date of data": "2024",
        },
        {
            "Factor": "Finance jobs",
            "What it measures": "Private-sector finance and insurance jobs per 1,000 residents",
            "Better when": "Higher",
            "Source": "Jobs: Bureau of Labor Statistics, Quarterly Census of Employment and Wages. "
                      "Population: U.S. Census Bureau",
            "Date of data": "Jobs: 2025 average. Population: 2024",
        },
    ]).set_index("Factor"))
    st.markdown(
        "Download pages: [Zillow](https://www.zillow.com/research/data/) · "
        "[USDA Economic Research Service](https://www.ers.usda.gov/data-products/county-level-data-sets/county-level-data-sets-download-data) · "
        "[Census population estimates](https://www2.census.gov/programs-surveys/popest/datasets/2020-2024/counties/totals/co-est2024-alldata.csv) · "
        "[BLS employment and wages](https://www.bls.gov/cew/)"
    )
    st.caption(
        "The rent file is a copy of Zillow's county data taken on October 26, 2026. "
        "The unemployment and income file was downloaded on November 3, 2026, and the finance jobs "
        "file on December 10, 2026. The list of counties, and each county's spot on the map (its "
        "center point), come from the Census Bureau's 2025 county gazetteer."
    )

    st.subheader("How your ratings become weights")
    st.write(
        "Each factor's weight is your rating for it divided by the total of your four ratings. "
        "For example, ratings of 10, 5, 5 and 0 become weights of 50%, 25%, 25% and 0%."
    )
    st.write(
        "**If you take the quiz,** it sets the ratings for you. Its six questions each pit two factors "
        "against each other, so every factor comes up three times. A factor's rating is 1, plus 3 for "
        "each time you pick it, which gives 1, 4, 7 or 10. You can still move the sliders afterward."
    )

    st.subheader("How the fit score is computed")
    st.markdown(
        f"""
1. **Factor score.** On each factor, a county gets a score up to 100: the percent of the {len(ranked):,} ranked
   counties it does at least as well as. The best county scores 100. This puts dollars, percentages
   and job counts on the same scale.
2. **Fit score.** Multiply each factor score by its weight, then add the four results.
"""
    )
    st.write(
        f"**Example: Benton County, Arkansas, with equal ratings.** Its factor scores are "
        f"{benton_scores[0]:.1f} for rent, {benton_scores[1]:.1f} for unemployment, "
        f"{benton_scores[2]:.1f} for people moving in and {benton_scores[3]:.1f} for finance jobs. "
        f"Each counts for 25%, so its fit score is their average, {sum(benton_scores) / 4:.1f}."
    )

    st.subheader("County size filter")
    st.write(
        "You can limit the rankings, map and ticker to counties with at least 50,000, 100,000 or "
        "250,000 people (Census Bureau population estimates for 2024). The filter only hides smaller "
        "counties and renumbers the ranks. It does not change any county's factor scores or fit score. "
        "The Compare screen always includes every ranked county."
    )

    st.subheader("Salary check")
    st.write(
        "If you type in a salary, the site takes 12 months of a county's typical rent and divides it by "
        f"your yearly pay before taxes. Rent of {RENT_LIMIT}% or less is marked ✅, following the common "
        "30% guideline. Your salary does not change any fit score or rank. It assumes you would earn the "
        "same pay in every county and does not account for taxes."
    )

    st.subheader("Reading the ticker")
    st.write(
        "Each county's symbol is the first four letters of its name followed by its state. "
        "The number is its fit score with your current settings, and ▲ shows how many points that is "
        "above the typical county (the median fit score of all ranked counties). These are not real "
        "stocks, and the arrows do not show change over time."
    )

    st.subheader("Caveats")
    st.markdown(
        f"""
- **Many counties are left out.** Only {len(ranked):,} of {len(everything):,} counties have all four values.
  Those counties hold {population_share:.0f}% of the US population (not counting Puerto Rico).
  Counties without a value: rent {missing["rent_share"]:,}, unemployment {missing["unemployment_rate"]:,},
  people moving in {missing["movers_per_1000"]:,}, finance jobs {missing["finance_jobs_per_1000"]:,}.
  Zillow's rent data is the biggest gap.
- **Washington, D.C. is missing** because the Bureau of Labor Statistics withholds its finance job count.
  Other counties with withheld counts are also left out.
- **Connecticut is missing** because the Census Bureau now divides it into planning regions, while the
  rent and unemployment data still use its old counties.
- **Puerto Rico is missing** because this data has no rent or population figures for it.
- **The data comes from different years**, from 2022 incomes to September 2026 rents.
- **The rent factor in the fit score is based on local household incomes**, not on a finance graduate's
  salary. Use the salary check to see rent against your own pay.
- **Finance jobs are counted where people work, not where they live.** A county with a large employer
  and few residents can look unusually high. The count includes all finance and insurance jobs,
  not only ones for new graduates.
- **Scores show order, not distance.** Two counties far apart in score may differ only a little
  in the actual numbers.
- **A county average hides differences between neighborhoods and towns.**
- **Small counties can rank near the top.** The four factors say nothing about city life, weather or
  things to do. Use the county size filter if you want a bigger place.
"""
    )


st.set_page_config(page_title="Where Should a Finance Graduate Live?", page_icon="🏙️", layout="wide")
keep_settings()

SCREENS = {
    "home": st.Page(home_screen, title="Home", icon="🏠", default=True),
    "quiz": st.Page(quiz_screen, title="Quiz", icon="🔔", url_path="quiz"),
    "priorities": st.Page(priorities_screen, title="Priorities", icon="🎚️", url_path="priorities"),
    "rankings": st.Page(rankings_screen, title="Rankings", icon="📈", url_path="rankings"),
    "map": st.Page(map_screen, title="Map", icon="🗺️", url_path="map"),
    "compare": st.Page(compare_screen, title="Compare", icon="⚖️", url_path="compare"),
    "how": st.Page(how_this_works, title="How this works", icon="📘", url_path="how-this-works"),
}
screen = st.navigation(list(SCREENS.values()), position="top")

st.html(page_background())
st.markdown(":green[**▲ THE COUNTY EXCHANGE**]")
if sum(current_ratings().values()) > 0:
    size = st.session_state["county_size"]
    st.html(ticker_tape(of_size(rank_counties(load_counties(), current_ratings()), size)))
    among = "" if size == "Any size" else f" among counties with {size} people"
    st.caption(f"Your top 10{among}: symbol, county, fit score, and ▲ points above the typical (median) county.")

screen.run()
