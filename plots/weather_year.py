"""Seattle year-to-date chart and daily histograms. Writes to docs/."""
from pathlib import Path
import datetime as dt
import json
from urllib.request import urlopen
from zoneinfo import ZoneInfo

import matplotlib
matplotlib.use("Agg")
import matplotlib.dates as mdates
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "docs"
HISTORY = ROOT / "data" / "seattle_sand_point_cleaned.csv"
STATION = "USW00094290"  # Sand Point, same as the history file
LAT, LON = 47.68, -122.26


def tidy(df):
    df.columns = df.columns.str.lower()
    df["date"] = pd.to_datetime(df["date"])
    return df.set_index("date")[["tmax", "tmin", "prcp"]].apply(pd.to_numeric, errors="coerce")


def observed(start, end):
    url = ("https://www.ncei.noaa.gov/access/services/data/v1?dataset=daily-summaries"
           f"&stations={STATION}&startDate={start}&endDate={end}"
           "&dataTypes=PRCP,TMAX,TMIN&units=standard&format=csv")
    return tidy(pd.read_csv(url))


def forecast(today):
    url = (f"https://api.open-meteo.com/v1/forecast?latitude={LAT}&longitude={LON}"
           "&daily=temperature_2m_max,temperature_2m_min&temperature_unit=fahrenheit"
           f"&timezone=America%2FLos_Angeles&start_date={today}&end_date={today}")
    with urlopen(url, timeout=60) as r:
        d = json.load(r)["daily"]
    return d["temperature_2m_max"][0], d["temperature_2m_min"][0]


def climatology(hist):
    """Normal and record values for every calendar day."""
    c = hist.groupby(hist.index.strftime("%m-%d")).agg(
        hi=("tmax", "mean"), lo=("tmin", "mean"),
        rec_hi=("tmax", "max"), rec_lo=("tmin", "min"), rain=("prcp", "mean"))
    # smooth the normals over 15 days, wrapping around New Year
    wrapped = pd.concat([c.tail(7), c, c.head(7)])[["hi", "lo", "rain"]]
    c[["hi", "lo", "rain"]] = wrapped.rolling(15, center=True).mean().iloc[7:-7]
    return c


def season_key(d):
    # Dec-Feb, Mar-May, Jun-Aug, Sep-Nov
    return (d + pd.DateOffset(months=1)).to_period("Q").astype(str)


def year_chart(obs, clim, today, years):
    days = pd.date_range(f"{today.year - 1}-12-01", f"{today.year}-12-31")
    normal = clim.reindex(days.strftime("%m-%d")).set_index(days)
    now = obs.reindex(days)
    this_year = days.year == today.year

    fig, axes = plt.subplots(4, 1, figsize=(16, 12), sharex=True,
                             height_ratios=[3, 1, 1, 1], layout="constrained")
    temp = axes[0]
    x = days[this_year]
    n, o = normal[this_year], now[this_year]
    temp.bar(x, n.rec_hi - n.rec_lo, bottom=n.rec_lo, width=1, color="#e8e4da", label="Record range")
    temp.bar(x, n.hi - n.lo, bottom=n.lo, width=1, color="#bdb6a6", label="Normal range")
    temp.bar(x, o.tmax - o.tmin, bottom=o.tmin, width=0.6, color="#5a1f2e", label=f"{today.year} low to high")
    temp.plot(x, (o.tmax + o.tmin) / 2, color="#e4572e", lw=1, label="Daily midpoint")
    temp.set_title(f"Seattle weather, {today.year} (normals and records from {years})", loc="left", fontsize=16)
    temp.set_ylabel("Temperature (F)")
    temp.legend(frameon=False, ncols=4, loc="upper left")

    groups = [("Month", days.strftime("%Y-%m")), ("Season", season_key(days)),
              ("Year", days.year.astype(str))]
    for ax, (name, key) in zip(axes[1:], groups):
        avg = normal.rain.groupby(key).cumsum()
        # days with no reading add nothing to the total
        total = now.prcp.fillna(0).groupby(key).cumsum().where(days <= pd.Timestamp(today))
        for k in pd.unique(key[this_year]):
            m = (key == k) & this_year
            ax.plot(days[m], avg[m], color="#8a8272", lw=1.2)
            ax.plot(days[m], total[m], color="#1f6f8b", lw=1.8)
            ax.fill_between(days[m], total[m], color="#1f6f8b", alpha=0.15)
        ax.set_ylabel(f"{name} rain (in)")
        ax.set_ylim(bottom=0)

    past = days[this_year & (days < pd.Timestamp(today))]
    missing = int(now.loc[past, "prcp"].isna().sum())
    axes[1].set_title(f"Cumulative rain: blue is observed, grey is average. "
                      f"Days missing a reading: {missing}", loc="left", fontsize=10)
    for ax in axes:
        ax.spines[["top", "right"]].set_visible(False)
    temp.set_xlim(dt.date(today.year, 1, 1), dt.date(today.year, 12, 31))
    axes[-1].xaxis.set_major_locator(mdates.MonthLocator())
    axes[-1].xaxis.set_major_formatter(mdates.DateFormatter("%b"))
    fig.savefig(OUT / "year.png", dpi=130)
    plt.close(fig)


def histograms(obs, hist, day, path):
    # all history within 7 days of this calendar day, across New Year too
    target = dt.date(2001, day.month, min(day.day, 28) if day.month == 2 else day.day)
    doy = pd.to_datetime("2001-" + hist.index.strftime("%m-%d"), errors="coerce").dayofyear
    gap = np.abs(doy - target.timetuple().tm_yday)
    window = hist[np.minimum(gap, 365 - gap) <= 7]

    fig, axes = plt.subplots(1, 2, figsize=(11, 4.2), layout="constrained")
    for ax, col, name in zip(axes, ["tmax", "tmin"], ["High", "Low"]):
        values = window[col].dropna().round()
        value = obs[col].get(pd.Timestamp(day), np.nan)
        bins = np.arange(values.min(), values.max() + 2) - 0.5
        if pd.notna(value):
            value = round(value)
            bins = np.arange(min(values.min(), value), max(values.max(), value) + 2) - 0.5
        _, edges, bars = ax.hist(values, bins=bins, color="#bdb6a6", edgecolor="white")
        text = f"Average: {values.mean():.1f}\nRange: {values.min():.0f} to {values.max():.0f}"
        if pd.notna(value):
            i = int(value - edges[0] - 0.5)
            bars[i].set_color("red")
            ax.axvline(value, color="red", lw=0.8)
            pct = ((values < value).mean() + (values <= value).mean()) * 50
            text = f"{name}: {value}\nPercentile: {pct:.0f}\n" + text
        else:
            text = "No reading\n" + text
        ax.text(0.98, 0.97, text, transform=ax.transAxes, ha="right", va="top", fontsize=9)
        ax.set_title(f"{name}s within a week of {day:%b} {day.day}")
        ax.set_xlabel(f"Daily {name.lower()} (F)")
        ax.spines[["top", "right"]].set_visible(False)
    axes[0].set_ylabel("Days in history")
    fig.savefig(path, dpi=110)
    plt.close(fig)


def main():
    today = dt.datetime.now(ZoneInfo("America/Los_Angeles")).date()
    hist = tidy(pd.read_csv(HISTORY))
    hist = hist[hist.index.year < today.year]
    years = f"{hist.index.year.min()}\u2013{hist.index.year.max()}"

    obs = observed(f"{today.year - 1}-12-01", today)
    hi, lo = forecast(today)
    obs.loc[pd.Timestamp(today), ["tmax", "tmin"]] = [hi, lo]  # today is a forecast
    obs = obs.sort_index()

    (OUT / "days").mkdir(parents=True, exist_ok=True)
    year_chart(obs, climatology(hist), today, years)
    for day in pd.date_range(f"{today.year}-01-01", today):
        histograms(obs, hist, day.date(), OUT / "days" / f"{day:%Y-%m-%d}.png")
    (OUT / "latest.js").write_text(f'const latest = "{today}";\n')


if __name__ == "__main__":
    main()
