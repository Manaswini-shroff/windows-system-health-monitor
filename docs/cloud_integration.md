# Cloud Integration — Azure Data Explorer (Kusto)

This document describes the cloud data-platform integration that extends the Windows System Health Monitor from a single-device agent to a fleet-wide telemetry solution using **Azure Data Explorer (ADX)**.

---

## Architecture

```
+------------------------------+        +-----------------------------+
|  Windows Device (Agent)      |        |  Azure Data Explorer (ADX)  |
|                              |        |                             |
|  Collectors --> SQLite DB ---+------->|  Ingestion Pipeline         |
|  (CPU, Mem, Disk, Thermal,   |  JSON/ |   - CpuMetrics              |
|   Battery)                   |  CSV   |   - MemoryMetrics           |
|                              |        |   - DiskMetrics             |
|  ADXClient (upload_telemetry)|        |   - ThermalMetrics          |
+------------------------------+        |   - BatteryMetrics          |
         |                              |   - HealthScores            |
         | offline mode:                |   - DeviceInfo              |
         | generate queries             |                             |
         v                              +----------+------------------+
+------------------------------+                   |
| KustoQueryLibrary            |                   | KQL Queries
| (pre-built KQL queries)      |                   v
+------------------------------+        +-----------------------------+
                                        |  Fleet Dashboard            |
                                        |  - Azure Monitor            |
                                        |  - Power BI                 |
                                        |  - ADX Web Explorer         |
                                        +-----------------------------+
```

### Data Flow

1. **Collection** — Each Windows device runs the health-monitor agent, collecting CPU, memory, disk, thermal, and battery metrics every few seconds into a local SQLite database.
2. **Upload** — `ADXClient.upload_telemetry()` reads recent data from SQLite and streams it to an Azure Data Explorer cluster via the queued-ingestion pipeline.
3. **Storage** — ADX stores telemetry in columnar tables optimised for analytical queries across millions of rows from thousands of devices.
4. **Analysis** — `KustoQueryLibrary` provides pre-built KQL queries for fleet-wide anomaly detection, trend analysis, and health scoring.
5. **Visualisation** — Query results feed into Azure Monitor dashboards, Power BI reports, or the ADX web explorer.

---

## Setting Up Azure Data Explorer

### Prerequisites

- An Azure subscription
- Azure CLI installed (`az login`)
- Python 3.9+

### 1. Create an ADX Cluster

```bash
# Create resource group
az group create --name rg-fleet-telemetry --location westus2

# Create ADX cluster (Dev/Test SKU for experimentation)
az kusto cluster create \
    --name fleet-telemetry-adx \
    --resource-group rg-fleet-telemetry \
    --location westus2 \
    --sku name="Dev(No SLA)_Standard_E2a_v4" tier="Basic" capacity=1

# Create database
az kusto database create \
    --cluster-name fleet-telemetry-adx \
    --resource-group rg-fleet-telemetry \
    --database-name FleetHealth \
    --read-write-database soft-delete-period=P365D hot-cache-period=P31D
```

### 2. Create Tables

Open the ADX web explorer at `https://dataexplorer.azure.com` and run the schema script:

```python
from src.cloud import TelemetrySchema

schema = TelemetrySchema()
print(schema.create_all_tables())
print(schema.create_ingestion_mappings())
```

Copy the output into the ADX query editor and execute it.

### 3. Install Python Dependencies

```bash
pip install azure-kusto-data>=4.0.0 azure-kusto-ingest>=4.0.0 pandas>=1.5.0
```

### 4. Configure the Client

```python
from src.cloud import ADXClient

client = ADXClient(
    cluster_url="https://fleet-telemetry-adx.westus2.kusto.windows.net",
    database="FleetHealth",
    client_id="<your-app-client-id>",       # Azure AD app registration
    client_secret="<your-app-client-secret>",
)
client.connect()
```

---

## Table Schema Reference

| Table | Description | Key Columns |
|-------|-------------|-------------|
| `DeviceInfo` | Static device metadata | `device_id`, `device_model`, `os_version` |
| `CpuMetrics` | Per-reading CPU telemetry | `cpu_percent_overall`, `cpu_freq_current_mhz` |
| `MemoryMetrics` | Virtual and swap memory | `virtual_percent`, `memory_pressure` |
| `DiskMetrics` | Disk I/O counters and throughput | `io_read_bytes_per_sec`, `io_write_bytes_per_sec` |
| `ThermalMetrics` | Temperature sensors and throttle state | `cpu_temp_c`, `is_throttling` |
| `BatteryMetrics` | Charge level and drain rate | `percent`, `discharge_rate_pct_per_min` |
| `HealthScores` | Composite health score per reading | `overall_score`, `overall_status` |

All tables include `timestamp` (datetime) and `device_id` (string) columns for time-range filtering and per-device grouping.

Full column definitions are in `src/cloud/telemetry_schema.py`.

---

## Query Examples

### Fleet Health Overview

```kql
HealthScores
| where timestamp > ago(7d)
| join kind=inner (DeviceInfo | project device_id, device_model, os_version) on device_id
| extend status_bucket = case(
    overall_score < 40, "Critical",
    overall_score < 70, "Warning",
    "Healthy")
| summarize
    avg_health = round(avg(overall_score), 1),
    pct_critical = round(100.0 * countif(status_bucket == "Critical") / count(), 1),
    devices = dcount(device_id)
    by device_model, os_version
| order by pct_critical desc
```

**Expected output**: One row per model/OS combination with average health score, percentage of devices in each status tier, and total device count.

### CPU Anomaly Detection

```kql
CpuMetrics
| where timestamp > ago(24h)
| make-series avg_cpu = avg(cpu_percent_overall) default=0
    on timestamp from ago(24h) to now() step 1m
    by device_id
| extend (anomalies, anomaly_score, baseline) =
    series_decompose_anomalies(avg_cpu, 2.5)
| mv-apply anomalies on (
    summarize anomaly_count = countif(anomalies > 0)
)
| where anomaly_count > 5
| order by anomaly_count desc
```

**Expected output**: Devices ranked by anomaly count with their CPU time-series, baseline, and anomaly scores.

### Memory Leak Detection

```kql
MemoryMetrics
| where timestamp > ago(30d)
| make-series avg_mem_pct = avg(virtual_percent) default=0
    on timestamp from ago(30d) to now() step 1h
    by device_id
| extend (rsquare, slope, variance, rvariance, interception, line_fit) =
    series_fit_line(avg_mem_pct)
| where slope > 0.01 and rsquare > 0.5
| order by slope desc
```

**Expected output**: Devices with a statistically significant upward trend in memory usage, indicating potential memory leaks.

---

## Offline Mode

The cloud module is designed to work **without an Azure subscription**. When `azure-kusto-data` is not installed:

1. `ADXClient.connect()` returns `False` and logs a warning.
2. `KustoQueryLibrary` is fully functional — all queries are generated and can be:
   - Printed and pasted into the [ADX web explorer](https://dataexplorer.azure.com)
   - Saved to `.kql` files for version control
   - Reviewed for KQL correctness
3. `TelemetrySchema` generates all `.create table` commands offline.
4. `ADXClient.get_table_schema()` parses schema definitions locally.

```python
from src.cloud import ADXClient, KustoQueryLibrary

# No Azure credentials needed
client = ADXClient(cluster_url="", database="FleetHealth")
client.connect()  # Returns False — offline mode

# Generate queries for manual use
library = KustoQueryLibrary()
print(library.fleet_health_overview())
print(library.cpu_anomaly_detection(threshold=3.0))

# Get all dashboard queries at once
for name, query in library.create_fleet_dashboard_queries().items():
    print(f"--- {name} ---")
    print(query)
```

---

## Integration with Azure Monitor / Power BI

### Azure Monitor

ADX integrates natively with Azure Monitor for alerting:

1. Create an **Azure Monitor alert rule** that runs a KQL query on a schedule.
2. Use the `thermal_throttling_events()` query to trigger alerts when devices overheat.
3. Connect to Azure Action Groups for email/SMS/webhook notifications.

### Power BI

1. In Power BI Desktop, select **Get Data > Azure Data Explorer**.
2. Enter the cluster URL and database name.
3. Import queries from `KustoQueryLibrary.create_fleet_dashboard_queries()`.
4. Build interactive dashboards with:
   - Fleet health heatmap (by model/OS)
   - CPU anomaly timeline
   - Battery drain distribution charts
   - Memory trend sparklines

### Grafana

ADX also supports a [Grafana data source plugin](https://grafana.com/grafana/plugins/grafana-azure-data-explorer-datasource/):

1. Install the Azure Data Explorer plugin in Grafana.
2. Configure the data source with the cluster URL and credentials.
3. Use the KQL queries from this module directly in Grafana panels.

---

## Running Tests

```bash
# Run cloud module tests
pytest tests/test_kusto_queries.py -v

# Run all tests including cloud
pytest tests/ -v --cov=src --cov-report=term-missing
```

All cloud tests run in offline mode — no Azure subscription or network access required.
