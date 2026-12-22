# Windows System Health Monitor

A production-grade telemetry collection agent and analysis dashboard for monitoring Windows device health metrics in real time. Designed for systems software engineers who need deep visibility into hardware/software behavior on individual devices and at scale.

## Architecture

```
+-------------------------------------------------------------------+
|                    Windows System Health Monitor                    |
+-------------------------------------------------------------------+
|                                                                     |
|  +-----------+  +-----------+  +-----------+  +-----------+         |
|  |   CPU     |  |  Memory   |  |   Disk    |  | Thermal   |         |
|  | Collector |  | Collector |  | Collector |  | Collector |         |
|  +-----------+  +-----------+  +-----------+  +-----------+         |
|        |              |              |              |                |
|  +-----------+  +--------------------------------------------+      |
|  | Battery   |  |              Agent Loop                    |      |
|  | Collector |  |  collect -> store -> analyze -> alert      |      |
|  +-----------+  +--------------------------------------------+      |
|        |                         |                                   |
|        v                         v                                   |
|  +-------------------+   +-------------------+                      |
|  |   SQLite Storage  |   |    Analyzers       |                     |
|  |   (Time-Series)   |<->|  - Anomaly Det.   |                     |
|  |   - CPU metrics   |   |  - Trend Analyzer |                     |
|  |   - Memory metrics|   |  - Health Scorer  |                     |
|  |   - Disk metrics  |   +-------------------+                     |
|  |   - Thermal data  |           |                                  |
|  |   - Battery data  |           v                                  |
|  +-------------------+   +-------------------+                      |
|        |                 | CLI Dashboard     |                      |
|        |                 | (rich terminal UI)|                      |
|        |                 +-------------------+                      |
|        v                                                             |
|  +-------------------+       +----------------------------------+   |
|  | ADX Client        |------>| Azure Data Explorer (Kusto)      |   |
|  | (cloud upload)    |       |  - Fleet-wide KQL queries        |   |
|  +-------------------+       |  - Anomaly detection at scale    |   |
|        |                     |  - Power BI / Grafana dashboards |   |
|        v                     +----------------------------------+   |
|  +-------------------+                                               |
|  | KQL Query Library |  Pre-built queries for fleet analysis         |
|  +-------------------+  (works offline without Azure subscription)   |
+---------------------------------------------------------------------+
```

## Features

- **Real-Time Telemetry Collection**: CPU usage (per-core), memory pressure, disk I/O throughput, thermal sensors, and battery health
- **Anomaly Detection**: Z-score and IQR-based statistical anomaly detection on all collected metrics
- **Trend Analysis**: Simple Moving Average (SMA), Exponential Moving Average (EMA), and linear regression slope detection
- **Composite Health Scoring**: Weighted 0-100 health score with Healthy/Warning/Critical status classification
- **Time-Series Storage**: SQLite-backed persistent storage with automatic data retention and cleanup
- **Live CLI Dashboard**: Color-coded terminal dashboard using the `rich` library with 2-second refresh
- **Cloud Integration (Azure Data Explorer)**: Fleet-wide telemetry analysis using Kusto Query Language (KQL) with offline-mode support
- **Graceful Lifecycle Management**: Signal handling (SIGINT/SIGTERM), configurable intervals, structured logging
- **Windows-Optimized**: WMI fallback for thermal data on Windows where `psutil` sensors are unavailable

## Installation

```bash
# Clone the repository
git clone https://github.com/yourusername/windows-system-health-monitor.git
cd windows-system-health-monitor

# Create virtual environment (recommended)
python -m venv venv
venv\Scripts\activate   # Windows
# source venv/bin/activate  # Linux/macOS

# Install dependencies
pip install -r requirements.txt

# Install in development mode
pip install -e .
```

## Usage

### Run the monitoring agent

```bash
# Default: 5-second collection interval
python -m src.agent

# Custom interval and database path
python -m src.agent --interval 10 --db-path metrics.db --log-level DEBUG

# Show live dashboard
python -m src.agent --dashboard
```

### Configuration Options

| Flag           | Default            | Description                                  |
|----------------|--------------------|----------------------------------------------|
| `--interval`   | `5`                | Collection interval in seconds               |
| `--db-path`    | `health_metrics.db`| Path to SQLite database file                 |
| `--log-level`  | `INFO`             | Logging level (DEBUG, INFO, WARNING, ERROR)  |
| `--dashboard`  | `False`            | Enable live CLI dashboard                    |
| `--retention`  | `7`                | Data retention period in days                |

### Sample Output

```
+------------------+--------+---------+----------+
| Metric           | Value  | Status  | Trend    |
+------------------+--------+---------+----------+
| CPU Usage        | 34.2%  | Healthy | Stable   |
| Memory Usage     | 61.8%  | Warning | Rising   |
| Disk I/O (MB/s)  | 12.4   | Healthy | Stable   |
| Temperature (C)  | 58.0   | Healthy | Falling  |
| Battery          | 87.0%  | Healthy | Stable   |
| Health Score     | 82/100 | Healthy |          |
+------------------+--------+---------+----------+
```

## Running Tests

```bash
# Run all tests
pytest tests/ -v

# Run with coverage
pytest tests/ -v --cov=src --cov-report=term-missing

# Lint check
flake8 src/ tests/ --max-line-length=120
```

## Tech Stack

| Component       | Technology            | Rationale                                          |
|-----------------|-----------------------|----------------------------------------------------|
| Telemetry       | `psutil`              | Cross-platform system metrics with Windows support |
| Storage         | `SQLite`              | Embedded, zero-config, time-series capable         |
| Analysis        | Pure Python           | Statistical methods (z-score, IQR, regression)     |
| Dashboard       | `rich`                | Best-in-class terminal UI for Python               |
| Cloud Platform  | Azure Data Explorer   | Columnar store optimised for telemetry at scale    |
| Query Language  | KQL (Kusto)           | Fleet-wide anomaly detection & time-series analysis|
| Windows Extras  | `wmi`                 | Fallback for thermal data via WMI/CIM              |

## Domain Alignment

This project demonstrates competencies in:

- **Telemetry & Trace Data**: Collection, storage, and analysis of device-level metrics
- **Software/Hardware Behavior Analysis**: Anomaly detection and trend identification
- **Windows Internals**: WMI integration, Windows-specific sensor access
- **Performance Analysis**: CPU, memory, disk I/O, and thermal profiling
- **Data-Driven Engineering**: Statistical methods for health scoring and alerting
- **Cloud Data Platforms**: Azure Data Explorer integration with production-grade KQL queries
- **Telemetry at Scale**: Fleet-wide analysis across thousands of devices using Kusto
- **Individual Device & At-Scale Monitoring**: Architecture supports single-device agents reporting to centralized storage

## Project Structure

```
windows-system-health-monitor/
├── src/
│   ├── collector/      # Telemetry collection modules
│   ├── analyzer/       # Statistical analysis engines
│   ├── storage/        # SQLite time-series storage
│   ├── dashboard/      # Terminal-based live dashboard
│   ├── cloud/          # Azure Data Explorer (Kusto) integration
│   │   ├── adx_client.py        # ADX client with offline fallback
│   │   ├── kusto_queries.py     # Pre-built KQL query library
│   │   └── telemetry_schema.py  # ADX table schema definitions
│   └── agent.py        # Main orchestration loop
├── tests/              # pytest test suite
├── docs/               # Architecture, design, and cloud integration docs
└── .github/workflows/  # CI/CD pipeline
```

## Cloud Integration

The `src/cloud` module adds Azure Data Explorer (Kusto) support for fleet-wide telemetry analysis. It operates in two modes:

- **Online mode**: Upload local telemetry to ADX and run KQL queries against a live cluster.
- **Offline mode**: Generate production-ready KQL queries without an Azure subscription. Queries can be pasted into the [ADX web explorer](https://dataexplorer.azure.com) or saved to `.kql` files.

### Quick Start (Offline)

```python
from src.cloud import KustoQueryLibrary, TelemetrySchema

# Generate fleet health overview query
library = KustoQueryLibrary()
print(library.fleet_health_overview(timespan='7d'))

# Generate ADX table schemas
schema = TelemetrySchema()
print(schema.create_all_tables())
```

### Quick Start (Online)

```python
from src.cloud import ADXClient

client = ADXClient(
    cluster_url="https://mycluster.westus2.kusto.windows.net",
    database="FleetHealth",
    client_id="<app-id>",
    client_secret="<secret>",
)
if client.connect():
    result = client.execute_query(
        client.query_library.fleet_health_overview()
    )
    print(f"Rows returned: {result.row_count}")
```

Azure SDK dependencies are **optional** — install with:

```bash
pip install azure-kusto-data>=4.0.0 azure-kusto-ingest>=4.0.0 pandas>=1.5.0
```

For full details, see [docs/cloud_integration.md](docs/cloud_integration.md).

## License

MIT License - see [LICENSE](LICENSE) for details.
