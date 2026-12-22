"""Kusto Query Language (KQL) queries for large-scale telemetry analysis.

This module provides pre-built KQL queries for analyzing device health
telemetry stored in Azure Data Explorer (ADX). These queries are designed
for fleet-wide analysis across thousands of Windows devices.

Usage:
    Queries can be executed via the Azure Data Explorer SDK, Azure CLI,
    or pasted directly into the ADX web explorer.

Example:
    >>> library = KustoQueryLibrary()
    >>> query = library.fleet_health_overview(timespan='7d')
    >>> print(query)  # Copy into ADX web explorer or execute via SDK
"""

import logging
from typing import Dict, List

logger = logging.getLogger(__name__)


class KustoQueryLibrary:
    """Pre-built KQL queries for fleet-wide device health telemetry analysis.

    Each method returns a valid KQL query string targeting the standard
    telemetry schema defined in ``telemetry_schema.py``. Queries leverage
    advanced KQL features such as time-series decomposition, anomaly
    detection, and statistical aggregation.

    All queries assume the following ADX tables exist:
        - CpuMetrics
        - MemoryMetrics
        - DiskMetrics
        - ThermalMetrics
        - BatteryMetrics
        - HealthScores
        - DeviceInfo
    """

    # ------------------------------------------------------------------
    # Fleet-level overview
    # ------------------------------------------------------------------

    @staticmethod
    def fleet_health_overview(timespan: str = "7d") -> str:
        """Aggregate health scores across all devices in the fleet.

        Returns a KQL query that computes average health scores, the
        percentage of devices in each status tier (Critical / Warning /
        Healthy), and breaks the results down by device model and OS
        version.

        Args:
            timespan: KQL timespan literal, e.g. ``'7d'``, ``'24h'``.

        Returns:
            KQL query string.
        """
        return f"""\
// Fleet Health Overview — last {timespan}
// Aggregates health scores across all devices, grouped by model & OS.
let _timespan = {timespan};
//
// 1. Join health scores with device metadata
HealthScores
| where timestamp > ago(_timespan)
| join kind=inner (
    DeviceInfo
    | project device_id, device_model, os_version
) on device_id
//
// 2. Classify each reading into a status bucket
| extend status_bucket = case(
    overall_score < 40, "Critical",
    overall_score < 70, "Warning",
    "Healthy")
//
// 3. Per-model, per-OS aggregation
| summarize
    avg_health        = round(avg(overall_score), 1),
    median_health     = round(percentile(overall_score, 50), 1),
    p5_health         = round(percentile(overall_score, 5), 1),
    p95_health        = round(percentile(overall_score, 95), 1),
    total_readings    = count(),
    devices           = dcount(device_id),
    pct_critical      = round(100.0 * countif(status_bucket == "Critical") / count(), 1),
    pct_warning       = round(100.0 * countif(status_bucket == "Warning")  / count(), 1),
    pct_healthy       = round(100.0 * countif(status_bucket == "Healthy")  / count(), 1)
    by device_model, os_version
| order by pct_critical desc, avg_health asc
"""

    # ------------------------------------------------------------------
    # CPU anomaly detection
    # ------------------------------------------------------------------

    @staticmethod
    def cpu_anomaly_detection(threshold: float = 2.5, timespan: str = "24h") -> str:
        """Detect anomalous CPU usage using time-series decomposition.

        Uses ``series_decompose_anomalies()`` to identify sustained CPU
        spikes that deviate significantly from the baseline pattern.

        Args:
            threshold: Anomaly score threshold (higher = fewer alerts).
            timespan: KQL timespan literal.

        Returns:
            KQL query string.
        """
        return f"""\
// CPU Anomaly Detection — last {timespan}, threshold={threshold}
// Uses time-series decomposition to flag abnormal CPU behaviour per device.
let _timespan = {timespan};
let _threshold = {threshold};
//
// 1. Build a 1-minute resolution time series per device
CpuMetrics
| where timestamp > ago(_timespan)
| make-series avg_cpu = avg(cpu_percent_overall) default=0
    on timestamp from ago(_timespan) to now() step 1m
    by device_id
//
// 2. Decompose into baseline, seasonal, residual & anomaly scores
| extend (anomalies, anomaly_score, baseline) =
    series_decompose_anomalies(avg_cpu, _threshold)
//
// 3. Count positive anomaly points per device
| mv-apply anomalies on (
    summarize anomaly_count = countif(anomalies > 0)
)
//
// 4. Keep only devices with meaningful anomaly counts
| where anomaly_count > 5
| project device_id, anomaly_count, avg_cpu, baseline, anomaly_score
| order by anomaly_count desc
"""

    # ------------------------------------------------------------------
    # Battery drain analysis
    # ------------------------------------------------------------------

    @staticmethod
    def battery_drain_analysis(timespan: str = "7d") -> str:
        """Analyse battery drain rates across the device fleet.

        Calculates the average drain rate per device model, identifies
        devices whose drain rate is more than 2 standard deviations from
        the model mean, and shows the drain-rate distribution.

        Args:
            timespan: KQL timespan literal.

        Returns:
            KQL query string.
        """
        return f"""\
// Battery Drain Analysis — last {timespan}
// Identifies devices with abnormal battery drain relative to their model.
let _timespan = {timespan};
//
// 1. Compute per-device average drain rate
let device_drain = BatteryMetrics
    | where timestamp > ago(_timespan) and has_battery == true
    | where power_plugged == false  // only on battery
    | summarize avg_drain = avg(discharge_rate_pct_per_min),
                readings  = count()
        by device_id;
//
// 2. Join with device info to group by model
let model_drain = device_drain
    | join kind=inner (DeviceInfo | project device_id, device_model) on device_id
    | summarize
        model_avg_drain  = avg(avg_drain),
        model_std_drain  = stdev(avg_drain),
        device_count     = dcount(device_id)
        by device_model;
//
// 3. Flag outliers: drain > model_mean + 2 * stdev
device_drain
| join kind=inner (DeviceInfo | project device_id, device_model) on device_id
| join kind=inner model_drain on device_model
| extend z_score = iff(model_std_drain > 0,
    (avg_drain - model_avg_drain) / model_std_drain, 0.0)
| extend is_abnormal = z_score > 2.0
| project device_id, device_model, avg_drain, model_avg_drain,
          model_std_drain, z_score, is_abnormal, readings
| order by z_score desc
"""

    # ------------------------------------------------------------------
    # Thermal throttling events
    # ------------------------------------------------------------------

    @staticmethod
    def thermal_throttling_events(timespan: str = "24h") -> str:
        """Find thermal throttling events correlated with CPU spikes.

        Identifies readings where temperature exceeds the throttle
        threshold, then correlates those moments with CPU usage to
        highlight hardware-specific patterns.

        Args:
            timespan: KQL timespan literal.

        Returns:
            KQL query string.
        """
        return f"""\
// Thermal Throttling Events — last {timespan}
// Correlates thermal events with CPU spikes, grouped by device model.
let _timespan = {timespan};
//
// 1. Find thermal events where temperature exceeds the throttle threshold
let thermal_events = ThermalMetrics
    | where timestamp > ago(_timespan)
    | where cpu_temp_c > throttle_threshold_c or is_throttling == true
    | project timestamp, device_id, cpu_temp_c, throttle_threshold_c, is_throttling;
//
// 2. Correlate with CPU usage at the same time (± 30s window)
let correlated = thermal_events
    | join kind=inner (
        CpuMetrics
        | where timestamp > ago(_timespan)
        | project cpu_ts = timestamp, device_id,
                  cpu_percent_overall, cpu_freq_current_mhz
    ) on device_id
    | where abs(datetime_diff('second', timestamp, cpu_ts)) <= 30
    | project timestamp, device_id, cpu_temp_c,
              throttle_threshold_c, is_throttling,
              cpu_percent_overall, cpu_freq_current_mhz;
//
// 3. Aggregate by device model
correlated
| join kind=inner (DeviceInfo | project device_id, device_model) on device_id
| summarize
    throttle_events     = count(),
    avg_temp_during     = round(avg(cpu_temp_c), 1),
    max_temp            = round(max(cpu_temp_c), 1),
    avg_cpu_during      = round(avg(cpu_percent_overall), 1),
    affected_devices    = dcount(device_id)
    by device_model
| order by throttle_events desc
"""

    # ------------------------------------------------------------------
    # Memory pressure trends
    # ------------------------------------------------------------------

    @staticmethod
    def memory_pressure_trends(timespan: str = "30d") -> str:
        """Track memory pressure over time to detect gradual leaks.

        Uses ``make-series`` with ``series_fit_line`` to compute the
        linear trend slope for each device. A consistently positive
        slope signals a potential memory leak.

        Args:
            timespan: KQL timespan literal.

        Returns:
            KQL query string.
        """
        return f"""\
// Memory Pressure Trends — last {timespan}
// Detects gradual memory leaks using linear trend fitting.
let _timespan = {timespan};
//
// 1. Build hourly memory-usage series per device
MemoryMetrics
| where timestamp > ago(_timespan)
| make-series avg_mem_pct = avg(virtual_percent) default=0
    on timestamp from ago(_timespan) to now() step 1h
    by device_id
//
// 2. Fit a linear trend to each device's series
| extend (rsquare, slope, variance, rvariance, interception, line_fit) =
    series_fit_line(avg_mem_pct)
//
// 3. Flag devices with a meaningfully positive slope (potential leak)
//    slope > 0.01 means ~0.01 pct-point increase per hour
| where slope > 0.01 and rsquare > 0.5
| join kind=inner (DeviceInfo | project device_id, device_model, os_version) on device_id
| project device_id, device_model, os_version,
          slope = round(slope, 4),
          rsquare = round(rsquare, 3),
          avg_mem_pct
| order by slope desc
"""

    # ------------------------------------------------------------------
    # Disk I/O patterns
    # ------------------------------------------------------------------

    @staticmethod
    def disk_io_patterns(timespan: str = "7d") -> str:
        """Analyse disk I/O throughput patterns across the fleet.

        Identifies peak I/O periods and correlates high throughput with
        process-level information when available.

        Args:
            timespan: KQL timespan literal.

        Returns:
            KQL query string.
        """
        return f"""\
// Disk I/O Patterns — last {timespan}
// Analyses throughput trends and peak periods across the fleet.
let _timespan = {timespan};
//
// 1. Build hourly I/O throughput series
DiskMetrics
| where timestamp > ago(_timespan)
| summarize
    avg_read_bps  = avg(io_read_bytes_per_sec),
    avg_write_bps = avg(io_write_bytes_per_sec),
    max_read_bps  = max(io_read_bytes_per_sec),
    max_write_bps = max(io_write_bytes_per_sec),
    avg_read_iops = avg(io_read_iops),
    avg_write_iops = avg(io_write_iops)
    by device_id, bin(timestamp, 1h)
//
// 2. Identify the peak hour per device
| extend total_bps = avg_read_bps + avg_write_bps
| summarize arg_max(total_bps, *) by device_id
//
// 3. Enrich with device model
| join kind=inner (DeviceInfo | project device_id, device_model) on device_id
| project device_id, device_model, timestamp,
          peak_read_MBps  = round(max_read_bps  / 1048576.0, 2),
          peak_write_MBps = round(max_write_bps / 1048576.0, 2),
          avg_read_iops   = round(avg_read_iops, 0),
          avg_write_iops  = round(avg_write_iops, 0)
| order by peak_read_MBps desc
"""

    # ------------------------------------------------------------------
    # Device comparison
    # ------------------------------------------------------------------

    @staticmethod
    def device_comparison(
        device_ids: List[str],
        metric: str = "cpu",
        timespan: str = "24h",
    ) -> str:
        """Side-by-side metric comparison for specific devices.

        Useful for A/B testing configuration changes or comparing
        devices of different hardware specs.

        Args:
            device_ids: List of device identifiers to compare.
            metric: Metric to compare (``'cpu'``, ``'memory'``,
                ``'disk'``, ``'thermal'``, ``'battery'``).
            timespan: KQL timespan literal.

        Returns:
            KQL query string.
        """
        # Build the KQL dynamic array of device IDs
        ids_literal = ", ".join(f'"{did}"' for did in device_ids)

        metric_map = {
            "cpu": ("CpuMetrics", "cpu_percent_overall", "avg_cpu"),
            "memory": ("MemoryMetrics", "virtual_percent", "avg_mem"),
            "disk": ("DiskMetrics", "io_read_bytes_per_sec", "avg_io"),
            "thermal": ("ThermalMetrics", "cpu_temp_c", "avg_temp"),
            "battery": ("BatteryMetrics", "percent", "avg_battery"),
        }

        table, column, alias = metric_map.get(metric, metric_map["cpu"])

        return f"""\
// Device Comparison — {metric} — last {timespan}
// Side-by-side comparison of selected devices.
let _timespan = {timespan};
let _devices = dynamic([{ids_literal}]);
//
{table}
| where timestamp > ago(_timespan)
| where device_id in (_devices)
| make-series {alias} = avg({column}) default=0
    on timestamp from ago(_timespan) to now() step 5m
    by device_id
| render timechart with (title="Device Comparison — {metric}")
"""

    # ------------------------------------------------------------------
    # Health regression detection
    # ------------------------------------------------------------------

    @staticmethod
    def health_regression_detection(timespan: str = "14d") -> str:
        """Detect devices whose health regressed after a software update.

        Splits the analysis window in half and compares each device's
        average health score in the first half vs the second half, then
        applies a statistical significance filter.

        Args:
            timespan: KQL timespan literal.

        Returns:
            KQL query string.
        """
        return f"""\
// Health Regression Detection — last {timespan}
// Compares health scores in the first vs second half of the window.
let _timespan = {timespan};
let _midpoint = ago(_timespan / 2);
//
// 1. Compute per-device stats for each half
let before = HealthScores
    | where timestamp between (ago(_timespan) .. _midpoint)
    | summarize before_avg = avg(overall_score),
                before_std = stdev(overall_score),
                before_n   = count()
        by device_id;
let after = HealthScores
    | where timestamp between (_midpoint .. now())
    | summarize after_avg = avg(overall_score),
                after_std = stdev(overall_score),
                after_n   = count()
        by device_id;
//
// 2. Join halves and compute the drop magnitude
before
| join kind=inner after on device_id
| extend health_drop = round(before_avg - after_avg, 1)
| extend pooled_std = sqrt((before_std * before_std + after_std * after_std) / 2.0)
| extend t_stat = iff(pooled_std > 0,
    health_drop / (pooled_std * sqrt(1.0/before_n + 1.0/after_n)), 0.0)
//
// 3. Keep only statistically significant regressions
//    t_stat > 2.0 approximates p < 0.05 for large samples
| where health_drop > 5 and t_stat > 2.0
| join kind=inner (DeviceInfo | project device_id, device_model, os_version) on device_id
| project device_id, device_model, os_version,
          before_avg = round(before_avg, 1),
          after_avg  = round(after_avg, 1),
          health_drop,
          t_stat     = round(t_stat, 2)
| order by health_drop desc
"""

    # ------------------------------------------------------------------
    # Dashboard query bundle
    # ------------------------------------------------------------------

    def create_fleet_dashboard_queries(self) -> Dict[str, str]:
        """Return all queries needed for a fleet health dashboard.

        Returns:
            Dictionary mapping descriptive names to KQL query strings.
            Keys: ``overview``, ``top_cpu_offenders``, ``health_trend``,
            ``thermal_alerts``, ``battery_outliers``, ``memory_leaks``,
            ``disk_hotspots``, ``regression_check``.
        """
        return {
            "overview": self.fleet_health_overview(timespan="24h"),

            "top_cpu_offenders": """\
// Top CPU Offenders — last 24h
// Devices with the highest sustained CPU usage.
CpuMetrics
| where timestamp > ago(24h)
| summarize avg_cpu = round(avg(cpu_percent_overall), 1),
            max_cpu = round(max(cpu_percent_overall), 1),
            readings = count()
    by device_id
| top 20 by avg_cpu desc
| join kind=inner (DeviceInfo | project device_id, device_model) on device_id
| project device_id, device_model, avg_cpu, max_cpu, readings
""",

            "health_trend": """\
// Fleet Health Trend — last 7 days
// Hourly average health score across all devices.
HealthScores
| where timestamp > ago(7d)
| summarize avg_health = round(avg(overall_score), 1),
            devices = dcount(device_id)
    by bin(timestamp, 1h)
| order by timestamp asc
| render timechart with (title="Fleet Health Trend")
""",

            "thermal_alerts": self.thermal_throttling_events(timespan="24h"),

            "battery_outliers": self.battery_drain_analysis(timespan="7d"),

            "memory_leaks": self.memory_pressure_trends(timespan="30d"),

            "disk_hotspots": self.disk_io_patterns(timespan="7d"),

            "regression_check": self.health_regression_detection(timespan="14d"),
        }
