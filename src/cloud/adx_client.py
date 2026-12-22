"""Azure Data Explorer (Kusto) client for uploading and querying telemetry.

Provides methods to:
- Upload local SQLite telemetry to Azure Data Explorer
- Execute KQL queries against the fleet telemetry database
- Download query results for local analysis

The client operates in two modes:

1. **Online mode** — When ``azure-kusto-data`` and ``azure-kusto-ingest``
   are installed and valid credentials are provided, the client connects to
   a live ADX cluster.

2. **Offline mode** — When the Azure SDK is unavailable the client still
   generates KQL queries (via :class:`KustoQueryLibrary`) and formats them
   for manual use in the ADX web explorer. This allows the codebase to
   demonstrate Kusto expertise without requiring an Azure subscription.
"""

import csv
import json
import logging
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from src.cloud.kusto_queries import KustoQueryLibrary
from src.cloud.telemetry_schema import TelemetrySchema

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Result dataclasses
# ---------------------------------------------------------------------------


@dataclass
class UploadResult:
    """Result of a telemetry upload operation.

    Attributes:
        rows_uploaded: Number of rows sent to ADX.
        duration_ms: Wall-clock time for the upload in milliseconds.
        table: Target ADX table name.
        success: Whether the upload completed without error.
        error: Error message if ``success`` is ``False``.
    """

    rows_uploaded: int = 0
    duration_ms: float = 0.0
    table: str = ""
    success: bool = False
    error: Optional[str] = None


@dataclass
class QueryResult:
    """Result of a KQL query execution.

    Attributes:
        columns: Ordered list of column names.
        rows: List of row dictionaries.
        row_count: Number of rows returned.
        duration_ms: Server-side execution time in milliseconds.
    """

    columns: List[str] = field(default_factory=list)
    rows: List[Dict[str, Any]] = field(default_factory=list)
    row_count: int = 0
    duration_ms: float = 0.0


@dataclass
class FleetAnalysisReport:
    """Aggregated fleet analysis produced by :meth:`ADXClient.run_fleet_analysis`.

    Attributes:
        fleet_size: Number of distinct devices in the fleet.
        avg_health: Average composite health score across all devices.
        critical_devices: Count of devices currently in Critical status.
        top_issues: List of top issue descriptions.
        recommendations: Actionable recommendations based on the analysis.
        generated_at: UTC timestamp when the report was generated.
        raw_results: Mapping of query name to its :class:`QueryResult`.
    """

    fleet_size: int = 0
    avg_health: float = 0.0
    critical_devices: int = 0
    top_issues: List[str] = field(default_factory=list)
    recommendations: List[str] = field(default_factory=list)
    generated_at: str = ""
    raw_results: Dict[str, QueryResult] = field(default_factory=dict)


# ---------------------------------------------------------------------------
# ADX Client
# ---------------------------------------------------------------------------


class ADXClient:
    """Azure Data Explorer client with graceful offline fallback.

    Parameters:
        cluster_url: Full ADX cluster URL, e.g.
            ``https://mycluster.westus.kusto.windows.net``.
        database: Target database name within the cluster.
        client_id: Azure AD application (client) ID for authentication.
        client_secret: Corresponding client secret.

    Example — online usage::

        client = ADXClient(
            cluster_url="https://telemetry.westus.kusto.windows.net",
            database="FleetHealth",
            client_id="...",
            client_secret="...",
        )
        if client.connect():
            result = client.execute_query(
                KustoQueryLibrary.fleet_health_overview()
            )
            print(result.row_count)

    Example — offline usage (no Azure SDK)::

        client = ADXClient(cluster_url="", database="FleetHealth")
        client.connect()  # returns False, logs a warning
        # Queries are still available:
        print(client.query_library.fleet_health_overview())
    """

    def __init__(
        self,
        cluster_url: str,
        database: str,
        client_id: Optional[str] = None,
        client_secret: Optional[str] = None,
    ) -> None:
        self.cluster_url = cluster_url
        self.database = database
        self._client_id = client_id
        self._client_secret = client_secret

        # Public helpers — always available regardless of connection state
        self.query_library = KustoQueryLibrary()
        self.schema = TelemetrySchema()

        # Lazy-initialised SDK objects (None until connect() succeeds)
        self._kusto_client: Any = None
        self._ingest_client: Any = None
        self._connected: bool = False

    # ------------------------------------------------------------------
    # Connection management
    # ------------------------------------------------------------------

    @property
    def is_connected(self) -> bool:
        """Return ``True`` if the client has a live ADX connection."""
        return self._connected

    def connect(self) -> bool:
        """Attempt to establish a connection to Azure Data Explorer.

        Tries to import ``azure.kusto.data`` and
        ``azure.kusto.ingest``.  If either package is missing the
        client falls back to **offline mode** and returns ``False``.

        Returns:
            ``True`` if connected successfully, ``False`` otherwise.
        """
        try:
            from azure.kusto.data import KustoClient, KustoConnectionStringBuilder
            from azure.kusto.ingest import QueuedIngestClient

            if not self.cluster_url:
                logger.warning(
                    "No cluster URL provided — running in offline mode."
                )
                return False

            # Build connection string
            if self._client_id and self._client_secret:
                kcsb = (
                    KustoConnectionStringBuilder
                    .with_aad_application_key_authentication(
                        self.cluster_url,
                        self._client_id,
                        self._client_secret,
                    )
                )
            else:
                # Interactive / managed-identity fallback
                kcsb = KustoConnectionStringBuilder.with_az_cli_authentication(
                    self.cluster_url
                )

            self._kusto_client = KustoClient(kcsb)

            # Ingestion client uses the ingest URI variant
            ingest_url = self.cluster_url.replace(
                "https://", "https://ingest-"
            )
            ingest_kcsb = (
                KustoConnectionStringBuilder
                .with_aad_application_key_authentication(
                    ingest_url,
                    self._client_id,
                    self._client_secret,
                )
                if self._client_id and self._client_secret
                else KustoConnectionStringBuilder.with_az_cli_authentication(
                    ingest_url
                )
            )
            self._ingest_client = QueuedIngestClient(ingest_kcsb)

            self._connected = True
            logger.info(
                "Connected to ADX cluster: %s / %s",
                self.cluster_url,
                self.database,
            )
            return True

        except ImportError:
            logger.warning(
                "azure-kusto-data / azure-kusto-ingest not installed. "
                "Running in offline mode. Install with: "
                "pip install azure-kusto-data azure-kusto-ingest"
            )
            return False

        except Exception as exc:  # pragma: no cover
            logger.error("Failed to connect to ADX: %s", exc)
            return False

    # ------------------------------------------------------------------
    # Telemetry upload
    # ------------------------------------------------------------------

    def upload_telemetry(
        self,
        db_manager: Any,
        table_name: str,
        since_hours: int = 24,
    ) -> UploadResult:
        """Upload local SQLite telemetry to an ADX table.

        Reads recent data from *db_manager* (the local
        :class:`~src.storage.db_manager.DatabaseManager`) and streams
        it to ADX via the queued ingestion client.

        Args:
            db_manager: A ``DatabaseManager`` instance.
            table_name: Target ADX table (e.g. ``'CpuMetrics'``).
            since_hours: How many hours of recent data to upload.

        Returns:
            An :class:`UploadResult` with upload details.
        """
        start_time = time.time()

        # Map ADX table names to local SQLite table names
        adx_to_sqlite = {
            "CpuMetrics": "cpu_metrics",
            "MemoryMetrics": "memory_metrics",
            "DiskMetrics": "disk_metrics",
            "ThermalMetrics": "thermal_metrics",
            "BatteryMetrics": "battery_metrics",
            "HealthScores": "health_scores",
        }

        sqlite_table = adx_to_sqlite.get(table_name)
        if sqlite_table is None:
            return UploadResult(
                table=table_name,
                error=f"Unknown ADX table: {table_name}",
            )

        # Read local data
        try:
            since_dt = datetime.now(timezone.utc).isoformat()
            rows = db_manager.query_metrics(
                sqlite_table, limit=since_hours * 720
            )
        except Exception as exc:
            return UploadResult(
                table=table_name,
                error=f"Failed to read local data: {exc}",
            )

        if not rows:
            return UploadResult(
                table=table_name,
                success=True,
                error="No data to upload",
            )

        # Offline mode — report what *would* be uploaded
        if not self._connected or self._ingest_client is None:
            elapsed = (time.time() - start_time) * 1000
            logger.info(
                "[offline] Would upload %d rows to %s", len(rows), table_name
            )
            return UploadResult(
                rows_uploaded=0,
                duration_ms=round(elapsed, 1),
                table=table_name,
                success=False,
                error=(
                    "Offline mode — data not uploaded. "
                    f"{len(rows)} rows available for upload."
                ),
            )

        # Online mode — ingest via pandas DataFrame if available
        try:
            import pandas as pd
            from azure.kusto.ingest import IngestionProperties

            df = pd.DataFrame(rows)
            props = IngestionProperties(
                database=self.database,
                table=table_name,
            )
            self._ingest_client.ingest_from_dataframe(df, props)

            elapsed = (time.time() - start_time) * 1000
            logger.info(
                "Uploaded %d rows to %s in %.1f ms",
                len(rows), table_name, elapsed,
            )
            return UploadResult(
                rows_uploaded=len(rows),
                duration_ms=round(elapsed, 1),
                table=table_name,
                success=True,
            )

        except ImportError:
            # pandas not available — fall back to JSON ingestion
            try:
                from azure.kusto.ingest import IngestionProperties
                import io

                json_payload = "\n".join(json.dumps(r) for r in rows)
                stream = io.StringIO(json_payload)
                props = IngestionProperties(
                    database=self.database,
                    table=table_name,
                )
                self._ingest_client.ingest_from_stream(stream, props)

                elapsed = (time.time() - start_time) * 1000
                return UploadResult(
                    rows_uploaded=len(rows),
                    duration_ms=round(elapsed, 1),
                    table=table_name,
                    success=True,
                )

            except Exception as exc:
                elapsed = (time.time() - start_time) * 1000
                return UploadResult(
                    duration_ms=round(elapsed, 1),
                    table=table_name,
                    error=f"Ingestion failed: {exc}",
                )

        except Exception as exc:  # pragma: no cover
            elapsed = (time.time() - start_time) * 1000
            return UploadResult(
                duration_ms=round(elapsed, 1),
                table=table_name,
                error=f"Upload failed: {exc}",
            )

    # ------------------------------------------------------------------
    # Query execution
    # ------------------------------------------------------------------

    def execute_query(self, query: str) -> QueryResult:
        """Execute a KQL query against the ADX database.

        In offline mode the query is logged and an empty
        :class:`QueryResult` is returned.

        Args:
            query: A valid KQL query string.

        Returns:
            A :class:`QueryResult` with columns, rows, and timing.
        """
        if not self._connected or self._kusto_client is None:
            logger.info("[offline] Query generated but not executed:\n%s", query)
            return QueryResult()

        try:
            start = time.time()
            response = self._kusto_client.execute(self.database, query)
            elapsed = (time.time() - start) * 1000

            columns: List[str] = []
            rows: List[Dict[str, Any]] = []

            for table in response.primary_results:
                columns = [col.column_name for col in table.columns]
                for row in table:
                    rows.append(
                        {col: row[col] for col in columns}
                    )

            return QueryResult(
                columns=columns,
                rows=rows,
                row_count=len(rows),
                duration_ms=round(elapsed, 1),
            )

        except Exception as exc:
            logger.error("Query execution failed: %s", exc)
            return QueryResult()

    # ------------------------------------------------------------------
    # Fleet analysis
    # ------------------------------------------------------------------

    def run_fleet_analysis(self) -> FleetAnalysisReport:
        """Run all dashboard queries and compile a fleet analysis report.

        In offline mode the report is populated with placeholder values
        and all generated queries are attached to ``raw_results`` so
        they can be inspected or executed manually.

        Returns:
            A :class:`FleetAnalysisReport` instance.
        """
        report = FleetAnalysisReport(
            generated_at=datetime.now(timezone.utc).isoformat(),
        )

        dashboard_queries = self.query_library.create_fleet_dashboard_queries()

        for name, query in dashboard_queries.items():
            result = self.execute_query(query)
            report.raw_results[name] = result

        # If we're online attempt to extract summary numbers from the
        # overview result.
        overview = report.raw_results.get("overview")
        if overview and overview.rows:
            try:
                total_devices = sum(
                    r.get("devices", 0) for r in overview.rows
                )
                avg_health = (
                    sum(r.get("avg_health", 0) * r.get("devices", 1)
                        for r in overview.rows)
                    / max(total_devices, 1)
                )
                critical = sum(
                    int(r.get("devices", 0) * r.get("pct_critical", 0) / 100)
                    for r in overview.rows
                )
                report.fleet_size = total_devices
                report.avg_health = round(avg_health, 1)
                report.critical_devices = critical
            except Exception:
                pass

        # Generate standard recommendations based on what was found
        if report.critical_devices > 0:
            report.top_issues.append(
                f"{report.critical_devices} device(s) in Critical health status"
            )
            report.recommendations.append(
                "Investigate Critical-status devices for thermal or memory issues."
            )

        if report.avg_health < 70:
            report.recommendations.append(
                "Fleet average health below 70 — consider a fleet-wide "
                "diagnostic sweep."
            )

        if not report.recommendations:
            report.recommendations.append(
                "Fleet is healthy. Continue monitoring for regressions."
            )

        return report

    # ------------------------------------------------------------------
    # CSV export
    # ------------------------------------------------------------------

    def export_to_csv(self, query: str, output_path: str) -> str:
        """Execute a query and save the results as a CSV file.

        Args:
            query: KQL query string.
            output_path: Destination file path for the CSV.

        Returns:
            The *output_path* on success, or an empty string on failure.
        """
        result = self.execute_query(query)
        if not result.rows:
            logger.warning("Query returned no rows — CSV not written.")
            return ""

        try:
            with open(output_path, "w", newline="", encoding="utf-8") as fh:
                writer = csv.DictWriter(fh, fieldnames=result.columns)
                writer.writeheader()
                writer.writerows(result.rows)
            logger.info("Exported %d rows to %s", result.row_count, output_path)
            return output_path
        except Exception as exc:
            logger.error("CSV export failed: %s", exc)
            return ""

    # ------------------------------------------------------------------
    # Schema introspection
    # ------------------------------------------------------------------

    def get_table_schema(self, table_name: str) -> Dict[str, str]:
        """Return column-name-to-type mapping for an ADX table.

        In offline mode the schema is derived from
        :class:`TelemetrySchema` definitions.

        Args:
            table_name: ADX table name (e.g. ``'CpuMetrics'``).

        Returns:
            Dictionary of ``{column_name: kusto_type}``.
        """
        # If online query the cluster directly
        if self._connected and self._kusto_client is not None:
            result = self.execute_query(
                f".show table {table_name} schema as json"
            )
            if result.rows:
                try:
                    schema_json = json.loads(
                        result.rows[0].get("Schema", "{}")
                    )
                    return {
                        col["Name"]: col["CslType"]
                        for col in schema_json.get("OrderedColumns", [])
                    }
                except Exception:
                    pass

        # Offline fallback: parse the .create table command
        schema_methods = {
            "CpuMetrics": self.schema.cpu_metrics_schema,
            "MemoryMetrics": self.schema.memory_metrics_schema,
            "DiskMetrics": self.schema.disk_metrics_schema,
            "ThermalMetrics": self.schema.thermal_metrics_schema,
            "BatteryMetrics": self.schema.battery_metrics_schema,
            "HealthScores": self.schema.health_scores_schema,
            "DeviceInfo": self.schema.device_info_schema,
        }

        method = schema_methods.get(table_name)
        if method is None:
            logger.warning("Unknown table: %s", table_name)
            return {}

        schema_text = method()
        columns: Dict[str, str] = {}
        for line in schema_text.splitlines():
            line = line.strip().rstrip(",")
            if ":" in line and not line.startswith("//") and not line.startswith("."):
                parts = line.split(":")
                if len(parts) == 2:
                    col_name = parts[0].strip()
                    col_type = parts[1].strip()
                    columns[col_name] = col_type
        return columns
