"""Tests for the Kusto / Azure Data Explorer cloud integration module.

Covers:
- KQL query syntax validation (keyword presence, structure)
- Query parameterisation
- Schema creation commands
- ADX client offline-mode behaviour
- Dataclass structure verification
"""

import pytest

from src.cloud.kusto_queries import KustoQueryLibrary
from src.cloud.telemetry_schema import TelemetrySchema
from src.cloud.adx_client import (
    ADXClient,
    FleetAnalysisReport,
    QueryResult,
    UploadResult,
)


# -----------------------------------------------------------------------
# Fixtures
# -----------------------------------------------------------------------


@pytest.fixture
def library():
    """Return a fresh KustoQueryLibrary instance."""
    return KustoQueryLibrary()


@pytest.fixture
def schema():
    """Return a fresh TelemetrySchema instance."""
    return TelemetrySchema()


@pytest.fixture
def offline_client():
    """Return an ADXClient in offline mode (no cluster URL)."""
    return ADXClient(cluster_url="", database="TestDB")


# -----------------------------------------------------------------------
# KQL query syntax tests
# -----------------------------------------------------------------------


class TestFleetHealthQuery:
    """Tests for fleet_health_overview()."""

    def test_contains_summarize(self, library):
        query = library.fleet_health_overview()
        assert "summarize" in query

    def test_contains_where_ago(self, library):
        query = library.fleet_health_overview()
        assert "where" in query
        assert "ago" in query

    def test_contains_join(self, library):
        query = library.fleet_health_overview()
        assert "join" in query

    def test_groups_by_model_and_os(self, library):
        query = library.fleet_health_overview()
        assert "device_model" in query
        assert "os_version" in query

    def test_contains_percentile(self, library):
        query = library.fleet_health_overview()
        assert "percentile" in query


class TestAnomalyDetectionQuery:
    """Tests for cpu_anomaly_detection()."""

    def test_uses_series_decompose_anomalies(self, library):
        query = library.cpu_anomaly_detection()
        assert "series_decompose_anomalies" in query

    def test_uses_make_series(self, library):
        query = library.cpu_anomaly_detection()
        assert "make-series" in query

    def test_threshold_embedded(self, library):
        query = library.cpu_anomaly_detection(threshold=3.0)
        assert "3.0" in query

    def test_timespan_embedded(self, library):
        query = library.cpu_anomaly_detection(timespan="48h")
        assert "48h" in query


class TestBatteryDrainQuery:
    """Tests for battery_drain_analysis()."""

    def test_uses_stdev(self, library):
        query = library.battery_drain_analysis()
        assert "stdev" in query

    def test_uses_avg(self, library):
        query = library.battery_drain_analysis()
        assert "avg(" in query

    def test_flags_abnormal_drain(self, library):
        query = library.battery_drain_analysis()
        assert "z_score" in query
        assert "is_abnormal" in query


class TestThermalThrottlingQuery:
    """Tests for thermal_throttling_events()."""

    def test_correlates_thermal_with_cpu(self, library):
        query = library.thermal_throttling_events()
        assert "CpuMetrics" in query
        assert "ThermalMetrics" in query

    def test_groups_by_device_model(self, library):
        query = library.thermal_throttling_events()
        assert "device_model" in query


class TestMemoryPressureTrends:
    """Tests for memory_pressure_trends()."""

    def test_uses_series_fit_line(self, library):
        query = library.memory_pressure_trends()
        assert "series_fit_line" in query

    def test_uses_make_series(self, library):
        query = library.memory_pressure_trends()
        assert "make-series" in query

    def test_detects_positive_slope(self, library):
        query = library.memory_pressure_trends()
        assert "slope" in query


class TestDiskIOPatterns:
    """Tests for disk_io_patterns()."""

    def test_references_disk_metrics(self, library):
        query = library.disk_io_patterns()
        assert "DiskMetrics" in query

    def test_uses_bin_for_time_bucketing(self, library):
        query = library.disk_io_patterns()
        assert "bin(" in query


# -----------------------------------------------------------------------
# Parameterisation tests
# -----------------------------------------------------------------------


class TestQueryParameterisation:
    """Verify that timespan and other parameters change the output."""

    def test_fleet_health_timespan(self, library):
        q7 = library.fleet_health_overview(timespan="7d")
        q1 = library.fleet_health_overview(timespan="1d")
        assert "7d" in q7
        assert "1d" in q1
        assert q7 != q1

    def test_cpu_anomaly_threshold(self, library):
        q_low = library.cpu_anomaly_detection(threshold=1.5)
        q_high = library.cpu_anomaly_detection(threshold=4.0)
        assert "1.5" in q_low
        assert "4.0" in q_high
        assert q_low != q_high

    def test_memory_pressure_timespan(self, library):
        q30 = library.memory_pressure_trends(timespan="30d")
        q7 = library.memory_pressure_trends(timespan="7d")
        assert "30d" in q30
        assert "7d" in q7


class TestDeviceComparisonQuery:
    """Tests for device_comparison()."""

    def test_device_ids_embedded(self, library):
        ids = ["DEV-001", "DEV-002", "DEV-003"]
        query = library.device_comparison(device_ids=ids)
        for did in ids:
            assert did in query

    def test_metric_selection(self, library):
        q_cpu = library.device_comparison(["D1"], metric="cpu")
        q_mem = library.device_comparison(["D1"], metric="memory")
        assert "CpuMetrics" in q_cpu
        assert "MemoryMetrics" in q_mem

    def test_render_timechart(self, library):
        query = library.device_comparison(["D1", "D2"])
        assert "render timechart" in query

    def test_uses_dynamic_array(self, library):
        query = library.device_comparison(["A", "B"])
        assert "dynamic(" in query


# -----------------------------------------------------------------------
# All queries non-empty
# -----------------------------------------------------------------------


class TestAllQueriesNonEmpty:
    """Every query method must return a non-empty string."""

    def test_fleet_health_overview(self, library):
        assert len(library.fleet_health_overview()) > 0

    def test_cpu_anomaly_detection(self, library):
        assert len(library.cpu_anomaly_detection()) > 0

    def test_battery_drain_analysis(self, library):
        assert len(library.battery_drain_analysis()) > 0

    def test_thermal_throttling_events(self, library):
        assert len(library.thermal_throttling_events()) > 0

    def test_memory_pressure_trends(self, library):
        assert len(library.memory_pressure_trends()) > 0

    def test_disk_io_patterns(self, library):
        assert len(library.disk_io_patterns()) > 0

    def test_device_comparison(self, library):
        assert len(library.device_comparison(["X"])) > 0

    def test_health_regression_detection(self, library):
        assert len(library.health_regression_detection()) > 0

    def test_dashboard_queries(self, library):
        dashboard = library.create_fleet_dashboard_queries()
        assert isinstance(dashboard, dict)
        assert len(dashboard) > 0
        for name, query in dashboard.items():
            assert isinstance(name, str)
            assert len(query) > 0


# -----------------------------------------------------------------------
# Schema creation tests
# -----------------------------------------------------------------------


class TestSchemaCreation:
    """Verify .create table syntax in schema definitions."""

    def test_cpu_schema_syntax(self, schema):
        s = schema.cpu_metrics_schema()
        assert ".create table" in s
        assert "CpuMetrics" in s
        assert "datetime" in s

    def test_memory_schema_syntax(self, schema):
        s = schema.memory_metrics_schema()
        assert ".create table" in s
        assert "MemoryMetrics" in s

    def test_disk_schema_syntax(self, schema):
        s = schema.disk_metrics_schema()
        assert ".create table" in s
        assert "DiskMetrics" in s

    def test_thermal_schema_syntax(self, schema):
        s = schema.thermal_metrics_schema()
        assert ".create table" in s
        assert "ThermalMetrics" in s

    def test_battery_schema_syntax(self, schema):
        s = schema.battery_metrics_schema()
        assert ".create table" in s
        assert "BatteryMetrics" in s

    def test_health_scores_schema_syntax(self, schema):
        s = schema.health_scores_schema()
        assert ".create table" in s
        assert "HealthScores" in s

    def test_device_info_schema_syntax(self, schema):
        s = schema.device_info_schema()
        assert ".create table" in s
        assert "DeviceInfo" in s

    def test_create_all_tables(self, schema):
        combined = schema.create_all_tables()
        # Must contain every table
        for table in [
            "CpuMetrics", "MemoryMetrics", "DiskMetrics",
            "ThermalMetrics", "BatteryMetrics", "HealthScores",
            "DeviceInfo",
        ]:
            assert table in combined

    def test_ingestion_mappings(self, schema):
        mappings = schema.create_ingestion_mappings()
        assert "ingestion json mapping" in mappings
        assert "CpuMetrics_JSON_Mapping" in mappings
        assert "DeviceInfo_JSON_Mapping" in mappings


# -----------------------------------------------------------------------
# ADX client offline-mode tests
# -----------------------------------------------------------------------


class TestADXClientOfflineMode:
    """ADXClient must work without azure-kusto-data installed."""

    def test_connect_returns_false_offline(self, offline_client):
        result = offline_client.connect()
        assert result is False

    def test_is_connected_false(self, offline_client):
        offline_client.connect()
        assert offline_client.is_connected is False

    def test_query_library_accessible(self, offline_client):
        assert offline_client.query_library is not None
        query = offline_client.query_library.fleet_health_overview()
        assert len(query) > 0

    def test_schema_accessible(self, offline_client):
        assert offline_client.schema is not None
        assert ".create table" in offline_client.schema.cpu_metrics_schema()

    def test_execute_query_returns_empty(self, offline_client):
        offline_client.connect()
        result = offline_client.execute_query("HealthScores | take 10")
        assert isinstance(result, QueryResult)
        assert result.row_count == 0

    def test_run_fleet_analysis_returns_report(self, offline_client):
        offline_client.connect()
        report = offline_client.run_fleet_analysis()
        assert isinstance(report, FleetAnalysisReport)
        assert report.generated_at != ""
        assert len(report.raw_results) > 0

    def test_get_table_schema_offline(self, offline_client):
        schema_dict = offline_client.get_table_schema("CpuMetrics")
        assert isinstance(schema_dict, dict)
        assert "timestamp" in schema_dict
        assert schema_dict["timestamp"] == "datetime"
        assert "cpu_percent_overall" in schema_dict

    def test_export_csv_empty_offline(self, offline_client):
        offline_client.connect()
        result = offline_client.export_to_csv(
            "HealthScores | take 10", "test_output.csv"
        )
        assert result == ""


# -----------------------------------------------------------------------
# Dataclass structure tests
# -----------------------------------------------------------------------


class TestUploadResultStructure:
    """Verify UploadResult fields and defaults."""

    def test_default_values(self):
        r = UploadResult()
        assert r.rows_uploaded == 0
        assert r.duration_ms == 0.0
        assert r.table == ""
        assert r.success is False
        assert r.error is None

    def test_custom_values(self):
        r = UploadResult(
            rows_uploaded=42,
            duration_ms=123.4,
            table="CpuMetrics",
            success=True,
            error=None,
        )
        assert r.rows_uploaded == 42
        assert r.table == "CpuMetrics"
        assert r.success is True


class TestQueryResultStructure:
    """Verify QueryResult fields and defaults."""

    def test_default_values(self):
        r = QueryResult()
        assert r.columns == []
        assert r.rows == []
        assert r.row_count == 0
        assert r.duration_ms == 0.0

    def test_custom_values(self):
        r = QueryResult(
            columns=["device_id", "avg_cpu"],
            rows=[{"device_id": "D1", "avg_cpu": 55.2}],
            row_count=1,
            duration_ms=50.0,
        )
        assert len(r.columns) == 2
        assert r.row_count == 1


class TestFleetAnalysisReportStructure:
    """Verify FleetAnalysisReport fields and defaults."""

    def test_default_values(self):
        r = FleetAnalysisReport()
        assert r.fleet_size == 0
        assert r.avg_health == 0.0
        assert r.critical_devices == 0
        assert r.top_issues == []
        assert r.recommendations == []
        assert r.generated_at == ""
        assert r.raw_results == {}

    def test_custom_values(self):
        r = FleetAnalysisReport(
            fleet_size=1000,
            avg_health=82.5,
            critical_devices=12,
            top_issues=["High CPU on Surface devices"],
            recommendations=["Investigate thermal throttling"],
        )
        assert r.fleet_size == 1000
        assert len(r.top_issues) == 1
        assert len(r.recommendations) == 1


# -----------------------------------------------------------------------
# Health regression detection
# -----------------------------------------------------------------------


class TestHealthRegressionDetection:
    """Tests for health_regression_detection()."""

    def test_contains_statistical_test(self, library):
        query = library.health_regression_detection()
        assert "t_stat" in query

    def test_compares_before_after(self, library):
        query = library.health_regression_detection()
        assert "before_avg" in query
        assert "after_avg" in query

    def test_timespan_embedded(self, library):
        query = library.health_regression_detection(timespan="30d")
        assert "30d" in query
