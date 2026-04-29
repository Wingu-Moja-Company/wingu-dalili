"""
Tests for the Open-Meteo ingestion client.
"""

from datetime import date, timedelta
from unittest.mock import MagicMock, patch

import pytest

from ingestion.open_meteo_client import (
    ClimateObservation,
    _date_chunks,
    _fetch_daily,
    fetch_forecast,
    fetch_historical,
)


def _mock_response(start_date: date, n_days: int) -> dict:
    """Build a minimal Open-Meteo API response."""
    dates = [(start_date + timedelta(days=i)).isoformat() for i in range(n_days)]
    return {
        "latitude": -3.6333,
        "longitude": 39.8500,
        "daily": {
            "time": dates,
            "precipitation_sum": [5.0] * n_days,
            "temperature_2m_max": [32.0] * n_days,
            "relative_humidity_2m_mean": [78.0] * n_days,
            "windspeed_10m_max": [12.0] * n_days,
        },
    }


class TestDateChunks:
    def test_single_chunk_within_limit(self):
        start = date(2025, 1, 1)
        end = date(2025, 3, 1)
        chunks = list(_date_chunks(start, end, 90))
        assert len(chunks) == 1
        assert chunks[0] == (start, end)

    def test_splits_into_multiple_chunks(self):
        start = date(2024, 1, 1)
        end = date(2024, 12, 31)
        chunks = list(_date_chunks(start, end, 90))
        assert len(chunks) > 1
        # Chunks must be contiguous and non-overlapping
        for i in range(len(chunks) - 1):
            assert chunks[i][1] + timedelta(days=1) == chunks[i + 1][0]
        assert chunks[0][0] == start
        assert chunks[-1][1] == end


class TestFetchDaily:
    def test_parses_response_into_observations(self):
        start = date(2025, 6, 1)
        mock_resp = MagicMock()
        mock_resp.json.return_value = _mock_response(start, 7)
        mock_resp.raise_for_status = MagicMock()

        session = MagicMock()
        session.get.return_value = mock_resp

        obs = _fetch_daily(session, "https://example.com", start, start + timedelta(days=6))
        assert len(obs) == 7
        assert all(isinstance(o, ClimateObservation) for o in obs)
        assert obs[0].observed_date == start
        assert obs[0].rainfall_mm == 5.0
        assert obs[0].source == "open_meteo"

    def test_handles_empty_response(self):
        mock_resp = MagicMock()
        mock_resp.json.return_value = {"latitude": -3.6333, "longitude": 39.85, "daily": {"time": []}}
        mock_resp.raise_for_status = MagicMock()

        session = MagicMock()
        session.get.return_value = mock_resp

        obs = _fetch_daily(session, "https://example.com", date.today(), date.today())
        assert obs == []

    def test_handles_null_values(self):
        start = date(2025, 6, 1)
        mock_resp = MagicMock()
        payload = _mock_response(start, 1)
        payload["daily"]["precipitation_sum"] = [None]
        mock_resp.json.return_value = payload
        mock_resp.raise_for_status = MagicMock()

        session = MagicMock()
        session.get.return_value = mock_resp

        obs = _fetch_daily(session, "https://example.com", start, start)
        assert obs[0].rainfall_mm is None


class TestFetchHistorical:
    def test_raises_if_start_after_end(self):
        with pytest.raises(ValueError, match="after end_date"):
            fetch_historical(date(2025, 6, 1), date(2025, 5, 1))

    @patch("ingestion.open_meteo_client._build_session")
    @patch("ingestion.open_meteo_client._fetch_daily")
    def test_delegates_to_fetch_daily(self, mock_fetch, mock_session):
        mock_fetch.return_value = [MagicMock(spec=ClimateObservation)]
        result = fetch_historical(date(2025, 1, 1), date(2025, 1, 10))
        assert mock_fetch.called
        assert len(result) >= 1
