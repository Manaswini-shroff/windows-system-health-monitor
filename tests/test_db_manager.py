"""Tests for the SQLite database manager."""

import json
from datetime import datetime, timezone

import pytest

from src.storage.db_manager import DatabaseManager


@pytest.fixture
def db():
    """Create an in-memory database for testing."""
    manager = DatabaseManager(db_path=":memory:")
    manager.init_db()
    yield manager
    manager.close()


class TestDatabaseInitialization:
    """Tests for database schema creation."""

    def test_init_creates_tables(self, db):
        """All expected tables should exist after init_db()."""
        with db.get_connection() as conn:
            cursor = conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table' "
                "ORDER BY name"
            )
            tables = {row[0] for row in cursor.fetchall()}

        expected_tables = {
            "system_info", "cpu_metrics", "memory_metrics",
            "disk_metrics", "thermal_metrics", "battery_metrics",
            "health_scores",
        }
        assert expected_tables.issubset(tables)

    def test_init_creates_indexes(self, db):
        """Expected indexes should exist after init_db()."""
        with db.get_connection() as conn:
            cursor = conn.execute(
                "SELECT name FROM sqlite_master WHERE type='index' "
                "AND name LIKE 'idx_%'"
            )
            indexes = {row[0] for row in cursor.fetchall()}

        assert "idx_cpu_timestamp" in indexes
        assert "idx_memory_timestamp" in indexes
        assert "idx_health_timestamp" in indexes

    def test_init_idempotent(self, db):
        """Calling init_db() twice should not raise errors."""
        db.init_db()  # Second call
        assert db.get_row_count("cpu_metrics") == 0


class TestStoreMetric:
    """Tests for storing metrics."""

    def test_store_cpu_metric(self, db):
        """Store and retrieve a CPU metric record."""
        data = {
            "timestamp": "2025-01-15T12:00:00+00:00",
            "cpu_percent_overall": 45.2,
            "cpu_percent_per_core": [30.0, 60.0, 50.0, 40.0],
            "cpu_freq_current_mhz": 3200.0,
            "cpu_freq_min_mhz": 800.0,
            "cpu_freq_max_mhz": 4500.0,
            "cpu_count_logical": 8,
            "cpu_count_physical": 4,
            "context_switches": 1000000,
            "context_switches_delta": 500,
            "interrupts": 500000,
            "interrupts_delta": 200,
            "cpu_times_user": 12345.67,
            "cpu_times_system": 5678.90,
            "cpu_times_idle": 98765.43,
            "load_avg_1m": None,
        }

        row_id = db.store_metric("cpu_metrics", data)
        assert row_id >= 1

        rows = db.query_metrics("cpu_metrics")
        assert len(rows) == 1
        assert rows[0]["cpu_percent_overall"] == 45.2
        assert rows[0]["cpu_freq_current_mhz"] == 3200.0

    def test_store_memory_metric(self, db):
        """Store and retrieve a memory metric record."""
        data = {
            "timestamp": "2025-01-15T12:00:00+00:00",
            "virtual_total_bytes": 17179869184,
            "virtual_available_bytes": 8589934592,
            "virtual_used_bytes": 8589934592,
            "virtual_percent": 50.0,
            "virtual_free_bytes": 4294967296,
            "swap_total_bytes": 8589934592,
            "swap_used_bytes": 1073741824,
            "swap_free_bytes": 7516192768,
            "swap_percent": 12.5,
            "swap_sin_bytes": 0,
            "swap_sout_bytes": 0,
            "swap_delta_bytes": 0,
            "memory_pressure": "low",
            "memory_pressure_score": 38.5,
        }

        row_id = db.store_metric("memory_metrics", data)
        assert row_id >= 1

        rows = db.query_metrics("memory_metrics")
        assert len(rows) == 1
        assert rows[0]["virtual_percent"] == 50.0

    def test_store_health_score(self, db):
        """Store and retrieve a health score record."""
        data = {
            "timestamp": "2025-01-15T12:00:00+00:00",
            "overall_score": 85.5,
            "overall_status": "Healthy",
            "cpu_score": 80.0,
            "memory_score": 90.0,
            "disk_score": 85.0,
            "thermal_score": 95.0,
            "battery_score": 70.0,
            "components": [
                {"name": "CPU", "score": 80.0},
                {"name": "Memory", "score": 90.0},
            ],
        }

        row_id = db.store_metric("health_scores", data)
        assert row_id >= 1

    def test_store_invalid_table_raises(self, db):
        """Storing to an unknown table should raise ValueError."""
        with pytest.raises(ValueError, match="Unknown table"):
            db.store_metric("nonexistent_table", {"timestamp": "now"})

    def test_store_boolean_conversion(self, db):
        """Boolean values should be stored as integers."""
        data = {
            "timestamp": "2025-01-15T12:00:00+00:00",
            "has_battery": True,
            "percent": 85.0,
            "power_plugged": False,
            "secs_left": 3600,
            "time_left_str": "01:00:00",
            "discharge_rate_pct_per_min": 0.5,
            "estimated_minutes_remaining": 170.0,
            "power_source": "Battery",
        }

        db.store_metric("battery_metrics", data)
        rows = db.query_metrics("battery_metrics")
        assert len(rows) == 1
        # SQLite stores booleans as 0/1
        assert rows[0]["has_battery"] in (1, True)


class TestQueryMetrics:
    """Tests for querying metrics."""

    def test_query_with_time_range(self, db):
        """Query should respect start and end time filters."""
        for hour in range(5):
            db.store_metric("cpu_metrics", {
                "timestamp": f"2025-01-15T{hour:02d}:00:00+00:00",
                "cpu_percent_overall": 50.0 + hour,
            })

        rows = db.query_metrics(
            "cpu_metrics",
            start_time="2025-01-15T01:00:00+00:00",
            end_time="2025-01-15T03:00:00+00:00",
        )
        assert len(rows) == 3

    def test_query_with_limit(self, db):
        """Query should respect the limit parameter."""
        for i in range(20):
            db.store_metric("cpu_metrics", {
                "timestamp": f"2025-01-15T00:{i:02d}:00+00:00",
                "cpu_percent_overall": 50.0,
            })

        rows = db.query_metrics("cpu_metrics", limit=5)
        assert len(rows) == 5

    def test_query_ordered_by_timestamp_desc(self, db):
        """Results should be ordered newest first."""
        for hour in range(3):
            db.store_metric("cpu_metrics", {
                "timestamp": f"2025-01-15T{hour:02d}:00:00+00:00",
                "cpu_percent_overall": float(hour),
            })

        rows = db.query_metrics("cpu_metrics")
        assert rows[0]["timestamp"] == "2025-01-15T02:00:00+00:00"
        assert rows[-1]["timestamp"] == "2025-01-15T00:00:00+00:00"

    def test_get_latest_metric(self, db):
        """get_latest_metric should return the most recent row."""
        for i in range(5):
            db.store_metric("cpu_metrics", {
                "timestamp": f"2025-01-15T0{i}:00:00+00:00",
                "cpu_percent_overall": float(i * 10),
            })

        latest = db.get_latest_metric("cpu_metrics")
        assert latest is not None
        assert latest["cpu_percent_overall"] == 40.0

    def test_get_latest_metric_empty_table(self, db):
        """get_latest_metric on empty table should return None."""
        result = db.get_latest_metric("cpu_metrics")
        assert result is None

    def test_get_metric_values(self, db):
        """get_metric_values should return a flat list of values."""
        for i in range(10):
            db.store_metric("cpu_metrics", {
                "timestamp": f"2025-01-15T00:{i:02d}:00+00:00",
                "cpu_percent_overall": float(i * 10),
            })

        values = db.get_metric_values(
            "cpu_metrics", "cpu_percent_overall", limit=5
        )
        # Ordered ASC, so first 5 values
        assert len(values) == 5
        assert values[0] == 0.0
        assert values[4] == 40.0


class TestCleanup:
    """Tests for data retention cleanup."""

    def test_cleanup_removes_old_data(self, db):
        """Old records should be removed by cleanup."""
        # Insert old records
        db.store_metric("cpu_metrics", {
            "timestamp": "2020-01-01T00:00:00+00:00",
            "cpu_percent_overall": 50.0,
        })
        # Insert recent record
        now = datetime.now(timezone.utc).isoformat()
        db.store_metric("cpu_metrics", {
            "timestamp": now,
            "cpu_percent_overall": 60.0,
        })

        assert db.get_row_count("cpu_metrics") == 2

        deleted = db.cleanup_old_data(days=1)
        assert deleted >= 1
        assert db.get_row_count("cpu_metrics") == 1

    def test_cleanup_preserves_recent_data(self, db):
        """Recent data should not be removed by cleanup."""
        now = datetime.now(timezone.utc).isoformat()
        db.store_metric("cpu_metrics", {
            "timestamp": now,
            "cpu_percent_overall": 50.0,
        })

        deleted = db.cleanup_old_data(days=1)
        assert deleted == 0
        assert db.get_row_count("cpu_metrics") == 1


class TestRowCount:
    """Tests for row counting."""

    def test_row_count_empty(self, db):
        """Empty table should have count 0."""
        assert db.get_row_count("cpu_metrics") == 0

    def test_row_count_after_inserts(self, db):
        """Row count should match number of inserts."""
        for i in range(7):
            db.store_metric("cpu_metrics", {
                "timestamp": f"2025-01-15T00:{i:02d}:00+00:00",
                "cpu_percent_overall": 50.0,
            })
        assert db.get_row_count("cpu_metrics") == 7
