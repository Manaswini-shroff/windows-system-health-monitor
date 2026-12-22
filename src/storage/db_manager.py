"""SQLite database manager for telemetry time-series storage.

Provides schema creation, metric insertion, time-range queries, and
data retention cleanup for all collected telemetry data. Uses a
context-manager pattern for connection handling and supports both
file-based and in-memory databases.
"""

import json
import logging
import sqlite3
import threading
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, Generator, List, Optional

logger = logging.getLogger(__name__)

# SQL schema definitions
_SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS system_info (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    timestamp TEXT NOT NULL,
    hostname TEXT,
    os_name TEXT,
    os_version TEXT,
    os_release TEXT,
    os_build TEXT,
    architecture TEXT,
    processor TEXT,
    cpu_count_logical INTEGER,
    cpu_count_physical INTEGER,
    total_memory_bytes INTEGER,
    boot_time TEXT,
    bios_version TEXT,
    raw_json TEXT
);

CREATE TABLE IF NOT EXISTS cpu_metrics (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    timestamp TEXT NOT NULL,
    cpu_percent_overall REAL,
    cpu_percent_per_core TEXT,
    cpu_freq_current_mhz REAL,
    cpu_freq_min_mhz REAL,
    cpu_freq_max_mhz REAL,
    cpu_count_logical INTEGER,
    cpu_count_physical INTEGER,
    context_switches INTEGER,
    context_switches_delta INTEGER,
    interrupts INTEGER,
    interrupts_delta INTEGER,
    cpu_times_user REAL,
    cpu_times_system REAL,
    cpu_times_idle REAL,
    load_avg_1m REAL
);

CREATE TABLE IF NOT EXISTS memory_metrics (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    timestamp TEXT NOT NULL,
    virtual_total_bytes INTEGER,
    virtual_available_bytes INTEGER,
    virtual_used_bytes INTEGER,
    virtual_percent REAL,
    virtual_free_bytes INTEGER,
    swap_total_bytes INTEGER,
    swap_used_bytes INTEGER,
    swap_free_bytes INTEGER,
    swap_percent REAL,
    swap_sin_bytes INTEGER,
    swap_sout_bytes INTEGER,
    swap_delta_bytes INTEGER,
    memory_pressure TEXT,
    memory_pressure_score REAL
);

CREATE TABLE IF NOT EXISTS disk_metrics (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    timestamp TEXT NOT NULL,
    partitions_json TEXT,
    io_read_bytes INTEGER,
    io_write_bytes INTEGER,
    io_read_count INTEGER,
    io_write_count INTEGER,
    io_read_time_ms INTEGER,
    io_write_time_ms INTEGER,
    io_read_bytes_per_sec REAL,
    io_write_bytes_per_sec REAL,
    io_read_iops REAL,
    io_write_iops REAL
);

CREATE TABLE IF NOT EXISTS thermal_metrics (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    timestamp TEXT NOT NULL,
    sensors_json TEXT,
    cpu_temp_c REAL,
    max_temp_c REAL,
    throttle_threshold_c REAL,
    is_throttling INTEGER,
    source TEXT
);

CREATE TABLE IF NOT EXISTS battery_metrics (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    timestamp TEXT NOT NULL,
    has_battery INTEGER,
    percent REAL,
    power_plugged INTEGER,
    secs_left INTEGER,
    time_left_str TEXT,
    discharge_rate_pct_per_min REAL,
    estimated_minutes_remaining REAL,
    power_source TEXT
);

CREATE TABLE IF NOT EXISTS health_scores (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    timestamp TEXT NOT NULL,
    overall_score REAL,
    overall_status TEXT,
    cpu_score REAL,
    memory_score REAL,
    disk_score REAL,
    thermal_score REAL,
    battery_score REAL,
    components_json TEXT
);

CREATE INDEX IF NOT EXISTS idx_cpu_timestamp ON cpu_metrics(timestamp);
CREATE INDEX IF NOT EXISTS idx_memory_timestamp ON memory_metrics(timestamp);
CREATE INDEX IF NOT EXISTS idx_disk_timestamp ON disk_metrics(timestamp);
CREATE INDEX IF NOT EXISTS idx_thermal_timestamp ON thermal_metrics(timestamp);
CREATE INDEX IF NOT EXISTS idx_battery_timestamp ON battery_metrics(timestamp);
CREATE INDEX IF NOT EXISTS idx_health_timestamp ON health_scores(timestamp);
"""


class DatabaseManager:
    """Manages SQLite database for telemetry storage.

    Thread-safe database manager with connection pooling via a local
    thread storage pattern. Provides methods to initialize the schema,
    store metrics, query time ranges, and clean up old data.
    """

    def __init__(self, db_path: str = "health_metrics.db") -> None:
        """Initialize the database manager.

        Args:
            db_path: Path to the SQLite database file.
                     Use ':memory:' for in-memory database (testing).
        """
        self._db_path = db_path
        self._local = threading.local()
        self._lock = threading.Lock()
        self._initialized = False

    @property
    def db_path(self) -> str:
        """Return the database file path."""
        return self._db_path

    def _get_connection(self) -> sqlite3.Connection:
        """Get or create a thread-local database connection.

        Returns:
            SQLite connection for the current thread.
        """
        conn = getattr(self._local, "connection", None)
        if conn is None:
            conn = sqlite3.connect(self._db_path)
            conn.row_factory = sqlite3.Row
            conn.execute("PRAGMA journal_mode=WAL")
            conn.execute("PRAGMA synchronous=NORMAL")
            self._local.connection = conn
        return conn

    @contextmanager
    def get_connection(self) -> Generator[sqlite3.Connection, None, None]:
        """Context manager for database connections.

        Yields:
            SQLite connection with automatic commit/rollback.
        """
        conn = self._get_connection()
        try:
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise

    def init_db(self) -> None:
        """Create all tables and indexes if they don't exist."""
        with self.get_connection() as conn:
            conn.executescript(_SCHEMA_SQL)
            self._initialized = True
            logger.info("Database initialized at %s", self._db_path)

    def store_metric(self, table: str, data: Dict[str, Any]) -> int:
        """Store a metric record in the specified table.

        Serializes list/dict fields to JSON strings before insertion.

        Args:
            table: Target table name.
            data: Dictionary of column names to values.

        Returns:
            Row ID of the inserted record.

        Raises:
            ValueError: If table name is not in the allowed set.
        """
        allowed_tables = {
            "system_info", "cpu_metrics", "memory_metrics",
            "disk_metrics", "thermal_metrics", "battery_metrics",
            "health_scores",
        }
        if table not in allowed_tables:
            raise ValueError(f"Unknown table: {table}")

        # Prepare data: serialize complex types to JSON
        prepared = self._prepare_data(table, data)

        columns = ", ".join(prepared.keys())
        placeholders = ", ".join("?" for _ in prepared)
        values = list(prepared.values())

        sql = f"INSERT INTO {table} ({columns}) VALUES ({placeholders})"

        with self._lock:
            with self.get_connection() as conn:
                cursor = conn.execute(sql, values)
                row_id = cursor.lastrowid
                logger.debug("Inserted row %d into %s", row_id, table)
                return row_id

    def query_metrics(
        self,
        table: str,
        start_time: Optional[str] = None,
        end_time: Optional[str] = None,
        limit: int = 1000,
    ) -> List[Dict[str, Any]]:
        """Query metrics from a table within a time range.

        Args:
            table: Source table name.
            start_time: ISO 8601 start timestamp (inclusive).
            end_time: ISO 8601 end timestamp (inclusive).
            limit: Maximum number of rows to return.

        Returns:
            List of dictionaries, one per row.
        """
        allowed_tables = {
            "system_info", "cpu_metrics", "memory_metrics",
            "disk_metrics", "thermal_metrics", "battery_metrics",
            "health_scores",
        }
        if table not in allowed_tables:
            raise ValueError(f"Unknown table: {table}")

        conditions: List[str] = []
        params: List[Any] = []

        if start_time:
            conditions.append("timestamp >= ?")
            params.append(start_time)
        if end_time:
            conditions.append("timestamp <= ?")
            params.append(end_time)

        where_clause = ""
        if conditions:
            where_clause = "WHERE " + " AND ".join(conditions)

        sql = (
            f"SELECT * FROM {table} {where_clause} "
            f"ORDER BY timestamp DESC LIMIT ?"
        )
        params.append(limit)

        with self.get_connection() as conn:
            cursor = conn.execute(sql, params)
            rows = cursor.fetchall()
            return [dict(row) for row in rows]

    def get_latest_metric(self, table: str) -> Optional[Dict[str, Any]]:
        """Get the most recent metric from a table.

        Args:
            table: Source table name.

        Returns:
            Dictionary of the latest row, or None if table is empty.
        """
        results = self.query_metrics(table, limit=1)
        return results[0] if results else None

    def get_metric_values(
        self,
        table: str,
        column: str,
        limit: int = 100,
    ) -> List[Any]:
        """Get a list of values for a specific column.

        Useful for feeding data into the anomaly detector or trend
        analyzer.

        Args:
            table: Source table name.
            column: Column name to extract.
            limit: Maximum number of values.

        Returns:
            List of values ordered by timestamp (oldest first).
        """
        allowed_tables = {
            "cpu_metrics", "memory_metrics", "disk_metrics",
            "thermal_metrics", "battery_metrics", "health_scores",
        }
        if table not in allowed_tables:
            raise ValueError(f"Unknown table: {table}")

        sql = (
            f"SELECT {column} FROM {table} "
            f"WHERE {column} IS NOT NULL "
            f"ORDER BY timestamp ASC LIMIT ?"
        )

        with self.get_connection() as conn:
            cursor = conn.execute(sql, (limit,))
            return [row[0] for row in cursor.fetchall()]

    def cleanup_old_data(self, days: int = 7) -> int:
        """Delete data older than the specified number of days.

        Args:
            days: Retention period in days.

        Returns:
            Total number of rows deleted across all tables.
        """
        cutoff = (
            datetime.now(timezone.utc) - timedelta(days=days)
        ).isoformat()

        tables = [
            "cpu_metrics", "memory_metrics", "disk_metrics",
            "thermal_metrics", "battery_metrics", "health_scores",
        ]

        total_deleted = 0
        with self._lock:
            with self.get_connection() as conn:
                for table in tables:
                    cursor = conn.execute(
                        f"DELETE FROM {table} WHERE timestamp < ?",
                        (cutoff,)
                    )
                    total_deleted += cursor.rowcount

        if total_deleted > 0:
            logger.info(
                "Cleaned up %d old records (older than %d days)",
                total_deleted, days
            )

        return total_deleted

    def get_row_count(self, table: str) -> int:
        """Get the number of rows in a table.

        Args:
            table: Table name.

        Returns:
            Row count.
        """
        with self.get_connection() as conn:
            cursor = conn.execute(f"SELECT COUNT(*) FROM {table}")
            return cursor.fetchone()[0]

    def close(self) -> None:
        """Close the thread-local database connection."""
        conn = getattr(self._local, "connection", None)
        if conn is not None:
            conn.close()
            self._local.connection = None
            logger.debug("Database connection closed")

    def _prepare_data(
        self, table: str, data: Dict[str, Any]
    ) -> Dict[str, Any]:
        """Prepare data for insertion by serializing complex types.

        Args:
            table: Target table name.
            data: Raw data dictionary.

        Returns:
            Prepared data with complex types serialized to JSON.
        """
        prepared: Dict[str, Any] = {}

        # Fields that need JSON serialization
        json_fields = {
            "cpu_metrics": {"cpu_percent_per_core"},
            "disk_metrics": {"partitions"},
            "thermal_metrics": {"sensors"},
            "health_scores": {"components"},
        }

        # Field name mappings for JSON columns
        json_column_names = {
            "partitions": "partitions_json",
            "sensors": "sensors_json",
            "components": "components_json",
        }

        table_json_fields = json_fields.get(table, set())

        for key, value in data.items():
            if key in table_json_fields:
                col_name = json_column_names.get(key, key)
                prepared[col_name] = json.dumps(value) if value is not None else None
            elif isinstance(value, bool):
                prepared[key] = int(value)
            elif isinstance(value, (list, dict)):
                prepared[key] = json.dumps(value)
            else:
                prepared[key] = value

        return prepared
