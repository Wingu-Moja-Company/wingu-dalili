"""
Kenya Meteorological Department data ingestion client.

Downloads and parses historical station data for Kilifi/Malindi.
Used as ground-truth validation of Open-Meteo API data.

NOTE: KMD data is manually downloaded from https://www.meteo.go.ke
      and ingested as CSV. This module handles parsing and DB insertion.
"""

# TODO: implement CSV parsing and upsert into climate_observations with source='kenya_met'
