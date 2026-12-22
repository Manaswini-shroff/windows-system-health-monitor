"""Cloud integration modules for Azure Data Explorer (Kusto).

Provides KQL query generation, ADX client connectivity, and telemetry
schema definitions for fleet-wide device health analysis at scale.
"""

from src.cloud.kusto_queries import KustoQueryLibrary
from src.cloud.telemetry_schema import TelemetrySchema
from src.cloud.adx_client import ADXClient, UploadResult, QueryResult, FleetAnalysisReport

__all__ = [
    "KustoQueryLibrary",
    "TelemetrySchema",
    "ADXClient",
    "UploadResult",
    "QueryResult",
    "FleetAnalysisReport",
]
