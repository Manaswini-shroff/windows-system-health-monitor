"""Azure Data Explorer table schemas for device telemetry.

Defines the Kusto table creation commands (``.create table``) and
ingestion mappings for all telemetry types. These schemas mirror the
local SQLite tables in ``src.storage.db_manager`` but are optimised for
Azure Data Explorer's columnar store and large-scale analytical queries.

Usage:
    >>> schema = TelemetrySchema()
    >>> print(schema.create_all_tables())   # paste into ADX to provision
    >>> print(schema.create_ingestion_mappings())  # for JSON ingestion
"""

import logging

logger = logging.getLogger(__name__)


class TelemetrySchema:
    """ADX table schema definitions for fleet-wide device telemetry.

    Every ``*_schema()`` method returns a KQL ``.create table`` command.
    ``create_all_tables()`` combines them into one deployable script, and
    ``create_ingestion_mappings()`` provides the JSON column mappings
    required by the ingestion pipeline.
    """

    # ------------------------------------------------------------------
    # Individual table schemas
    # ------------------------------------------------------------------

    @staticmethod
    def cpu_metrics_schema() -> str:
        """Return the ``.create table`` command for CPU metrics.

        Columns:
            timestamp (datetime): UTC collection time.
            device_id (string): Unique device identifier.
            cpu_percent_overall (real): Aggregate CPU usage [0-100].
            cpu_percent_per_core (dynamic): JSON array of per-core %.
            cpu_freq_current_mhz (real): Current clock frequency.
            cpu_freq_min_mhz (real): Minimum supported frequency.
            cpu_freq_max_mhz (real): Maximum supported frequency.
            cpu_count_logical (int): Logical processor count.
            cpu_count_physical (int): Physical core count.
            context_switches (long): Cumulative context-switch counter.
            context_switches_delta (long): Delta since previous reading.
            interrupts (long): Cumulative hardware interrupt counter.
            interrupts_delta (long): Delta since previous reading.
            cpu_times_user (real): Seconds spent in user mode.
            cpu_times_system (real): Seconds spent in kernel mode.
            cpu_times_idle (real): Seconds spent idle.
            load_avg_1m (real): 1-minute load average (Linux/macOS).

        Returns:
            KQL ``.create table`` command string.
        """
        return """\
// CpuMetrics — per-reading CPU telemetry from each device agent.
.create table CpuMetrics (
    timestamp: datetime,
    device_id: string,
    cpu_percent_overall: real,
    cpu_percent_per_core: dynamic,
    cpu_freq_current_mhz: real,
    cpu_freq_min_mhz: real,
    cpu_freq_max_mhz: real,
    cpu_count_logical: int,
    cpu_count_physical: int,
    context_switches: long,
    context_switches_delta: long,
    interrupts: long,
    interrupts_delta: long,
    cpu_times_user: real,
    cpu_times_system: real,
    cpu_times_idle: real,
    load_avg_1m: real
)
"""

    @staticmethod
    def memory_metrics_schema() -> str:
        """Return the ``.create table`` command for memory metrics.

        Columns:
            timestamp (datetime): UTC collection time.
            device_id (string): Unique device identifier.
            virtual_total_bytes (long): Total physical RAM in bytes.
            virtual_available_bytes (long): Available RAM in bytes.
            virtual_used_bytes (long): Used RAM in bytes.
            virtual_percent (real): Used RAM percentage [0-100].
            virtual_free_bytes (long): Free RAM in bytes.
            swap_total_bytes (long): Total page-file/swap in bytes.
            swap_used_bytes (long): Used page-file/swap in bytes.
            swap_free_bytes (long): Free page-file/swap in bytes.
            swap_percent (real): Used swap percentage [0-100].
            swap_sin_bytes (long): Bytes swapped in (cumulative).
            swap_sout_bytes (long): Bytes swapped out (cumulative).
            swap_delta_bytes (long): Swap-out delta since last reading.
            memory_pressure (string): Categorical pressure level.
            memory_pressure_score (real): Numeric pressure score.

        Returns:
            KQL ``.create table`` command string.
        """
        return """\
// MemoryMetrics — virtual and swap memory from each device agent.
.create table MemoryMetrics (
    timestamp: datetime,
    device_id: string,
    virtual_total_bytes: long,
    virtual_available_bytes: long,
    virtual_used_bytes: long,
    virtual_percent: real,
    virtual_free_bytes: long,
    swap_total_bytes: long,
    swap_used_bytes: long,
    swap_free_bytes: long,
    swap_percent: real,
    swap_sin_bytes: long,
    swap_sout_bytes: long,
    swap_delta_bytes: long,
    memory_pressure: string,
    memory_pressure_score: real
)
"""

    @staticmethod
    def disk_metrics_schema() -> str:
        """Return the ``.create table`` command for disk I/O metrics.

        Columns:
            timestamp (datetime): UTC collection time.
            device_id (string): Unique device identifier.
            partitions_json (dynamic): JSON array of partition details.
            io_read_bytes (long): Cumulative bytes read.
            io_write_bytes (long): Cumulative bytes written.
            io_read_count (long): Cumulative read operations.
            io_write_count (long): Cumulative write operations.
            io_read_time_ms (long): Cumulative read time in ms.
            io_write_time_ms (long): Cumulative write time in ms.
            io_read_bytes_per_sec (real): Instantaneous read throughput.
            io_write_bytes_per_sec (real): Instantaneous write throughput.
            io_read_iops (real): Instantaneous read IOPS.
            io_write_iops (real): Instantaneous write IOPS.

        Returns:
            KQL ``.create table`` command string.
        """
        return """\
// DiskMetrics — disk I/O counters and throughput per device.
.create table DiskMetrics (
    timestamp: datetime,
    device_id: string,
    partitions_json: dynamic,
    io_read_bytes: long,
    io_write_bytes: long,
    io_read_count: long,
    io_write_count: long,
    io_read_time_ms: long,
    io_write_time_ms: long,
    io_read_bytes_per_sec: real,
    io_write_bytes_per_sec: real,
    io_read_iops: real,
    io_write_iops: real
)
"""

    @staticmethod
    def thermal_metrics_schema() -> str:
        """Return the ``.create table`` command for thermal metrics.

        Columns:
            timestamp (datetime): UTC collection time.
            device_id (string): Unique device identifier.
            sensors_json (dynamic): Raw sensor readings (JSON).
            cpu_temp_c (real): CPU package temperature in Celsius.
            max_temp_c (real): Hottest sensor reading.
            throttle_threshold_c (real): Thermal throttle point.
            is_throttling (bool): Whether thermal throttling is active.
            source (string): Sensor data source (psutil / WMI).

        Returns:
            KQL ``.create table`` command string.
        """
        return """\
// ThermalMetrics — temperature sensors and throttle state.
.create table ThermalMetrics (
    timestamp: datetime,
    device_id: string,
    sensors_json: dynamic,
    cpu_temp_c: real,
    max_temp_c: real,
    throttle_threshold_c: real,
    is_throttling: bool,
    source: string
)
"""

    @staticmethod
    def battery_metrics_schema() -> str:
        """Return the ``.create table`` command for battery metrics.

        Columns:
            timestamp (datetime): UTC collection time.
            device_id (string): Unique device identifier.
            has_battery (bool): Whether a battery is present.
            percent (real): Current charge level [0-100].
            power_plugged (bool): AC adapter connected.
            secs_left (long): Estimated seconds of battery remaining.
            time_left_str (string): Human-readable time remaining.
            discharge_rate_pct_per_min (real): Drain rate.
            estimated_minutes_remaining (real): Estimated minutes left.
            power_source (string): 'AC' or 'Battery'.

        Returns:
            KQL ``.create table`` command string.
        """
        return """\
// BatteryMetrics — charge level, drain rate, and power source.
.create table BatteryMetrics (
    timestamp: datetime,
    device_id: string,
    has_battery: bool,
    percent: real,
    power_plugged: bool,
    secs_left: long,
    time_left_str: string,
    discharge_rate_pct_per_min: real,
    estimated_minutes_remaining: real,
    power_source: string
)
"""

    @staticmethod
    def health_scores_schema() -> str:
        """Return the ``.create table`` command for composite health scores.

        Columns:
            timestamp (datetime): UTC collection time.
            device_id (string): Unique device identifier.
            overall_score (real): Weighted composite score [0-100].
            overall_status (string): 'Healthy', 'Warning', or 'Critical'.
            cpu_score (real): CPU component score.
            memory_score (real): Memory component score.
            disk_score (real): Disk component score.
            thermal_score (real): Thermal component score.
            battery_score (real): Battery component score.
            components_json (dynamic): Full component breakdown.

        Returns:
            KQL ``.create table`` command string.
        """
        return """\
// HealthScores — composite health score per device reading.
.create table HealthScores (
    timestamp: datetime,
    device_id: string,
    overall_score: real,
    overall_status: string,
    cpu_score: real,
    memory_score: real,
    disk_score: real,
    thermal_score: real,
    battery_score: real,
    components_json: dynamic
)
"""

    @staticmethod
    def device_info_schema() -> str:
        """Return the ``.create table`` command for static device info.

        Columns:
            device_id (string): Unique device identifier.
            hostname (string): Machine hostname.
            os_name (string): Operating system name.
            os_version (string): OS version string.
            os_release (string): OS release identifier.
            os_build (string): OS build number.
            architecture (string): CPU architecture (x86_64, ARM64).
            processor (string): Processor model string.
            cpu_count_logical (int): Logical processor count.
            cpu_count_physical (int): Physical core count.
            total_memory_bytes (long): Total RAM in bytes.
            device_model (string): OEM device model name.
            bios_version (string): BIOS/UEFI firmware version.
            first_seen (datetime): First telemetry timestamp.
            last_seen (datetime): Most recent telemetry timestamp.

        Returns:
            KQL ``.create table`` command string.
        """
        return """\
// DeviceInfo — static / slowly-changing device metadata.
.create table DeviceInfo (
    device_id: string,
    hostname: string,
    os_name: string,
    os_version: string,
    os_release: string,
    os_build: string,
    architecture: string,
    processor: string,
    cpu_count_logical: int,
    cpu_count_physical: int,
    total_memory_bytes: long,
    device_model: string,
    bios_version: string,
    first_seen: datetime,
    last_seen: datetime
)
"""

    # ------------------------------------------------------------------
    # Combined helpers
    # ------------------------------------------------------------------

    def create_all_tables(self) -> str:
        """Return a combined KQL script that creates every table.

        Suitable for pasting directly into the ADX web explorer or
        executing via the management client.

        Returns:
            Multi-statement KQL script separated by blank lines.
        """
        sections = [
            "// ============================================================",
            "// Azure Data Explorer — Fleet Telemetry Schema",
            "// Generated by Windows System Health Monitor",
            "// ============================================================",
            "",
            self.device_info_schema(),
            self.cpu_metrics_schema(),
            self.memory_metrics_schema(),
            self.disk_metrics_schema(),
            self.thermal_metrics_schema(),
            self.battery_metrics_schema(),
            self.health_scores_schema(),
        ]
        return "\n".join(sections)

    @staticmethod
    def create_ingestion_mappings() -> str:
        """Return JSON ingestion column mappings for all tables.

        These mappings tell the ADX ingestion pipeline how to map JSON
        fields from the agent payload to table columns.

        Returns:
            KQL ``.create table ingestion json mapping`` commands.
        """
        return """\
// ============================================================
// JSON Ingestion Mappings
// ============================================================

.create table CpuMetrics ingestion json mapping 'CpuMetrics_JSON_Mapping'
'['
'  {"column": "timestamp",              "path": "$.timestamp",              "datatype": "datetime"},'
'  {"column": "device_id",              "path": "$.device_id",              "datatype": "string"},'
'  {"column": "cpu_percent_overall",    "path": "$.cpu_percent_overall",    "datatype": "real"},'
'  {"column": "cpu_percent_per_core",   "path": "$.cpu_percent_per_core",   "datatype": "dynamic"},'
'  {"column": "cpu_freq_current_mhz",   "path": "$.cpu_freq_current_mhz",  "datatype": "real"},'
'  {"column": "cpu_freq_min_mhz",       "path": "$.cpu_freq_min_mhz",      "datatype": "real"},'
'  {"column": "cpu_freq_max_mhz",       "path": "$.cpu_freq_max_mhz",      "datatype": "real"},'
'  {"column": "cpu_count_logical",      "path": "$.cpu_count_logical",      "datatype": "int"},'
'  {"column": "cpu_count_physical",     "path": "$.cpu_count_physical",     "datatype": "int"},'
'  {"column": "context_switches",       "path": "$.context_switches",       "datatype": "long"},'
'  {"column": "context_switches_delta", "path": "$.context_switches_delta", "datatype": "long"},'
'  {"column": "interrupts",             "path": "$.interrupts",             "datatype": "long"},'
'  {"column": "interrupts_delta",       "path": "$.interrupts_delta",       "datatype": "long"},'
'  {"column": "cpu_times_user",         "path": "$.cpu_times_user",         "datatype": "real"},'
'  {"column": "cpu_times_system",       "path": "$.cpu_times_system",       "datatype": "real"},'
'  {"column": "cpu_times_idle",         "path": "$.cpu_times_idle",         "datatype": "real"},'
'  {"column": "load_avg_1m",            "path": "$.load_avg_1m",            "datatype": "real"}'
']'

.create table MemoryMetrics ingestion json mapping 'MemoryMetrics_JSON_Mapping'
'['
'  {"column": "timestamp",              "path": "$.timestamp",              "datatype": "datetime"},'
'  {"column": "device_id",              "path": "$.device_id",              "datatype": "string"},'
'  {"column": "virtual_total_bytes",    "path": "$.virtual_total_bytes",    "datatype": "long"},'
'  {"column": "virtual_available_bytes","path": "$.virtual_available_bytes", "datatype": "long"},'
'  {"column": "virtual_used_bytes",     "path": "$.virtual_used_bytes",     "datatype": "long"},'
'  {"column": "virtual_percent",        "path": "$.virtual_percent",        "datatype": "real"},'
'  {"column": "virtual_free_bytes",     "path": "$.virtual_free_bytes",     "datatype": "long"},'
'  {"column": "swap_total_bytes",       "path": "$.swap_total_bytes",       "datatype": "long"},'
'  {"column": "swap_used_bytes",        "path": "$.swap_used_bytes",        "datatype": "long"},'
'  {"column": "swap_free_bytes",        "path": "$.swap_free_bytes",        "datatype": "long"},'
'  {"column": "swap_percent",           "path": "$.swap_percent",           "datatype": "real"},'
'  {"column": "swap_sin_bytes",         "path": "$.swap_sin_bytes",         "datatype": "long"},'
'  {"column": "swap_sout_bytes",        "path": "$.swap_sout_bytes",        "datatype": "long"},'
'  {"column": "swap_delta_bytes",       "path": "$.swap_delta_bytes",       "datatype": "long"},'
'  {"column": "memory_pressure",        "path": "$.memory_pressure",        "datatype": "string"},'
'  {"column": "memory_pressure_score",  "path": "$.memory_pressure_score",  "datatype": "real"}'
']'

.create table DiskMetrics ingestion json mapping 'DiskMetrics_JSON_Mapping'
'['
'  {"column": "timestamp",              "path": "$.timestamp",              "datatype": "datetime"},'
'  {"column": "device_id",              "path": "$.device_id",              "datatype": "string"},'
'  {"column": "partitions_json",        "path": "$.partitions_json",        "datatype": "dynamic"},'
'  {"column": "io_read_bytes",          "path": "$.io_read_bytes",          "datatype": "long"},'
'  {"column": "io_write_bytes",         "path": "$.io_write_bytes",         "datatype": "long"},'
'  {"column": "io_read_count",          "path": "$.io_read_count",          "datatype": "long"},'
'  {"column": "io_write_count",         "path": "$.io_write_count",         "datatype": "long"},'
'  {"column": "io_read_time_ms",        "path": "$.io_read_time_ms",       "datatype": "long"},'
'  {"column": "io_write_time_ms",       "path": "$.io_write_time_ms",      "datatype": "long"},'
'  {"column": "io_read_bytes_per_sec",  "path": "$.io_read_bytes_per_sec", "datatype": "real"},'
'  {"column": "io_write_bytes_per_sec", "path": "$.io_write_bytes_per_sec","datatype": "real"},'
'  {"column": "io_read_iops",           "path": "$.io_read_iops",          "datatype": "real"},'
'  {"column": "io_write_iops",          "path": "$.io_write_iops",         "datatype": "real"}'
']'

.create table ThermalMetrics ingestion json mapping 'ThermalMetrics_JSON_Mapping'
'['
'  {"column": "timestamp",              "path": "$.timestamp",              "datatype": "datetime"},'
'  {"column": "device_id",              "path": "$.device_id",              "datatype": "string"},'
'  {"column": "sensors_json",           "path": "$.sensors_json",           "datatype": "dynamic"},'
'  {"column": "cpu_temp_c",             "path": "$.cpu_temp_c",             "datatype": "real"},'
'  {"column": "max_temp_c",             "path": "$.max_temp_c",             "datatype": "real"},'
'  {"column": "throttle_threshold_c",   "path": "$.throttle_threshold_c",  "datatype": "real"},'
'  {"column": "is_throttling",          "path": "$.is_throttling",          "datatype": "bool"},'
'  {"column": "source",                 "path": "$.source",                 "datatype": "string"}'
']'

.create table BatteryMetrics ingestion json mapping 'BatteryMetrics_JSON_Mapping'
'['
'  {"column": "timestamp",                  "path": "$.timestamp",                  "datatype": "datetime"},'
'  {"column": "device_id",                  "path": "$.device_id",                  "datatype": "string"},'
'  {"column": "has_battery",                "path": "$.has_battery",                "datatype": "bool"},'
'  {"column": "percent",                    "path": "$.percent",                    "datatype": "real"},'
'  {"column": "power_plugged",              "path": "$.power_plugged",              "datatype": "bool"},'
'  {"column": "secs_left",                  "path": "$.secs_left",                  "datatype": "long"},'
'  {"column": "time_left_str",              "path": "$.time_left_str",              "datatype": "string"},'
'  {"column": "discharge_rate_pct_per_min", "path": "$.discharge_rate_pct_per_min", "datatype": "real"},'
'  {"column": "estimated_minutes_remaining","path": "$.estimated_minutes_remaining","datatype": "real"},'
'  {"column": "power_source",               "path": "$.power_source",               "datatype": "string"}'
']'

.create table HealthScores ingestion json mapping 'HealthScores_JSON_Mapping'
'['
'  {"column": "timestamp",        "path": "$.timestamp",        "datatype": "datetime"},'
'  {"column": "device_id",        "path": "$.device_id",        "datatype": "string"},'
'  {"column": "overall_score",    "path": "$.overall_score",    "datatype": "real"},'
'  {"column": "overall_status",   "path": "$.overall_status",   "datatype": "string"},'
'  {"column": "cpu_score",        "path": "$.cpu_score",        "datatype": "real"},'
'  {"column": "memory_score",     "path": "$.memory_score",     "datatype": "real"},'
'  {"column": "disk_score",       "path": "$.disk_score",       "datatype": "real"},'
'  {"column": "thermal_score",    "path": "$.thermal_score",    "datatype": "real"},'
'  {"column": "battery_score",    "path": "$.battery_score",    "datatype": "real"},'
'  {"column": "components_json",  "path": "$.components_json",  "datatype": "dynamic"}'
']'

.create table DeviceInfo ingestion json mapping 'DeviceInfo_JSON_Mapping'
'['
'  {"column": "device_id",          "path": "$.device_id",          "datatype": "string"},'
'  {"column": "hostname",           "path": "$.hostname",           "datatype": "string"},'
'  {"column": "os_name",            "path": "$.os_name",            "datatype": "string"},'
'  {"column": "os_version",         "path": "$.os_version",         "datatype": "string"},'
'  {"column": "os_release",         "path": "$.os_release",         "datatype": "string"},'
'  {"column": "os_build",           "path": "$.os_build",           "datatype": "string"},'
'  {"column": "architecture",       "path": "$.architecture",       "datatype": "string"},'
'  {"column": "processor",          "path": "$.processor",          "datatype": "string"},'
'  {"column": "cpu_count_logical",  "path": "$.cpu_count_logical",  "datatype": "int"},'
'  {"column": "cpu_count_physical", "path": "$.cpu_count_physical", "datatype": "int"},'
'  {"column": "total_memory_bytes", "path": "$.total_memory_bytes", "datatype": "long"},'
'  {"column": "device_model",       "path": "$.device_model",       "datatype": "string"},'
'  {"column": "bios_version",       "path": "$.bios_version",       "datatype": "string"},'
'  {"column": "first_seen",         "path": "$.first_seen",         "datatype": "datetime"},'
'  {"column": "last_seen",          "path": "$.last_seen",          "datatype": "datetime"}'
']'
"""
