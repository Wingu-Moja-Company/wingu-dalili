"""
Generate synthetic malaria case data for Khairat Hospital, Kilifi County.

Cases are based on climate-driven epidemiological rules drawn from published
Kilifi malaria seasonality studies (KEMRI Kilifi campus, 2010–2020):

  - Baseline:    ~8 cases/day at Khairat (small district hospital)
  - Rainfall lag: rain 7-14 days ago drives vector breeding → +cases
  - Season:       long-rain peak (Apr-Jun) and short-rain peak (Oct-Dec)
  - Flood events: extreme rainfall (7d sum >150mm) → 3× spike 10-14 days later
  - Random noise: Poisson sampling to mimic real count data

Run:
    python database/seed_data/generate_malaria_cases.py

Inserts directly into disease_cases with source='khairat_register'.
"""

import math
import os
import random

import psycopg2
import psycopg2.extras
import pandas as pd
from sqlalchemy import create_engine

FACILITY_ID = "KHAIRAT_HOSPITAL"
DISEASE = "malaria"
SOURCE = "khairat_register"
BASE_DAILY_CASES = 8
RANDOM_SEED = 42

random.seed(RANDOM_SEED)


def seasonal_multiplier(month: int) -> float:
    """
    Kilifi has two malaria seasons:
      Long rains (Apr-Jun): peak multiplier ~2.2
      Short rains (Oct-Dec): peak multiplier ~1.6
    """
    # Two cosine peaks centred on May (month 5) and November (month 11)
    peak_long  = 2.2 * max(0, math.cos(2 * math.pi * (month - 5) / 12))
    peak_short = 1.6 * max(0, math.cos(2 * math.pi * (month - 11) / 12))
    return 1.0 + peak_long + peak_short


def rainfall_multiplier(rain_lag7: float, rain_lag14: float) -> float:
    """
    Rainfall 7-14 days ago drives Anopheles breeding.
    Each 10mm of lagged rainfall adds ~0.15 to the multiplier.
    """
    effect = (rain_lag7 * 0.012) + (rain_lag14 * 0.008)
    return 1.0 + min(effect, 2.5)  # cap at 3.5× total


def generate_cases(features_df: pd.DataFrame) -> list[dict]:
    rows = []
    rain_col = features_df["rain_lag7"].fillna(0)
    rain14_col = features_df["rain_lag14"].fillna(0)

    for dt, row in features_df.iterrows():
        month = dt.month
        s_mult = seasonal_multiplier(month)
        r_mult = rainfall_multiplier(float(rain_col[dt]), float(rain14_col[dt]))
        flood_bonus = 3.0 if row["flood_flag"] else 1.0

        expected = BASE_DAILY_CASES * s_mult * r_mult * flood_bonus

        # Poisson sampling — realistic integer count data
        count = max(0, round(random.gauss(expected, math.sqrt(expected))))

        rows.append({
            "case_date": dt.date(),
            "facility_id": FACILITY_ID,
            "disease": DISEASE,
            "case_count": count,
            "source": SOURCE,
        })

    return rows


def main():
    db_url = os.environ["DATABASE_URL"]
    engine = create_engine(db_url)

    print("Loading daily_features…")
    with engine.connect() as conn:
        features_df = pd.read_sql(
            "SELECT * FROM daily_features ORDER BY feature_date",
            conn,
            parse_dates=["feature_date"],
            index_col="feature_date",
        )

    print(f"Generating synthetic cases for {len(features_df)} days…")
    rows = generate_cases(features_df)

    insert_sql = """
        INSERT INTO disease_cases
            (case_date, facility_id, disease, case_count, source)
        VALUES
            (%(case_date)s, %(facility_id)s, %(disease)s, %(case_count)s, %(source)s)
        ON CONFLICT DO NOTHING
    """

    with psycopg2.connect(db_url) as conn:
        with conn.cursor() as cur:
            psycopg2.extras.execute_batch(cur, insert_sql, rows, page_size=500)
        conn.commit()

    total = sum(r["case_count"] for r in rows)
    print(f"Inserted {len(rows)} daily rows — {total:,} total synthetic cases.")
    print(f"Avg cases/day: {total / len(rows):.1f}")
    print("Done.")


if __name__ == "__main__":
    main()
