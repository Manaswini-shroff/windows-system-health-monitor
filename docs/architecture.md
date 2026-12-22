# System Architecture

## Overview

The Windows System Health Monitor follows a pipeline architecture where
telemetry data flows through four stages: **Collection**, **Storage**,
**Analysis**, and **Presentation**.

## Architecture Diagram

```
                     +------------------------------------------+
                     |          Monitoring Agent (agent.py)       |
                     |   - Orchestration loop (configurable Hz)  |
                     |   - Signal handling (SIGINT/SIGTERM)      |
                     |   - Argparse configuration                |
                     +------------------+-----------------------+
                                        |
              +-------------------------+-------------------------+
              |                         |                         |
              v                         v                         v
  +-----------+-----------+  +----------+----------+  +-----------+-----------+
  |     COLLECTION        |  |     STORAGE         |  |     ANALYSIS          |
  |                       |  |                     |  |                       |
  | +-------------------+ |  | +------------------+|  | +-------------------+ |
  | | CPU Collector     | |  | | SQLite DB        ||  | | Anomaly Detector  | |
  | | - cpu_percent     | |  | | - cpu_metrics    ||  | | - Z-score method  | |
  | | - cpu_freq        | |  | | - memory_metrics ||  | | - IQR method      | |
  | | - ctx_switches    | |  | | - disk_metrics   ||  | | - Severity levels | |
  | +-------------------+ |  | | - thermal_metrics||  | +-------------------+ |
  |                       |  | | - battery_metrics||  |                       |
  | +-------------------+ |  | | - health_scores  ||  | +-------------------+ |
  | | Memory Collector  | |  | | - system_info    ||  | | Trend Analyzer    | |
  | | - virtual_memory  | |  | +------------------+|  | | - SMA / EMA       | |
  | | - swap_memory     | |  |                     |  | | - Linear regress. | |
  | | - pressure calc   | |  | Features:           |  | | - Direction det.  | |
  | +-------------------+ |  | - WAL journal mode  |  | +-------------------+ |
  |                       |  | - Time-series index  |  |                       |
  | +-------------------+ |  | - Auto cleanup       |  | +-------------------+ |
  | | Disk Collector    | |  | - Thread-safe locks  |  | | Health Scorer     | |
  | | - partition usage | |  +---------------------+  | | - Weighted 0-100  | |
  | | - I/O throughput  | |                            | | - CPU (30%)       | |
  | | - IOPS rates      | |                            | | - Memory (25%)    | |
  | +-------------------+ |                            | | - Disk (20%)      | |
  |                       |                            | | - Thermal (15%)   | |
  | +-------------------+ |                            | | - Battery (10%)   | |
  | | Thermal Collector | |                            | +-------------------+ |
  | | - psutil sensors  | |                            +-----------+-----------+
  | | - WMI fallback    | |                                        |
  | | - throttle detect | |                                        v
  | +-------------------+ |                            +-----------+-----------+
  |                       |                            |     PRESENTATION      |
  | +-------------------+ |                            |                       |
  | | Battery Collector | |                            | +-------------------+ |
  | | - charge level    | |                            | | CLI Dashboard     | |
  | | - discharge rate  | |                            | | - rich library    | |
  | | - power source    | |                            | | - Live refresh    | |
  | +-------------------+ |                            | | - Color-coded     | |
  |                       |                            | | - Status table    | |
  | +-------------------+ |                            | +-------------------+ |
  | | System Info       | |                            |                       |
  | | - OS version      | |                            | +-------------------+ |
  | | - Hardware specs  | |                            | | Logging / Alerts  | |
  | | - BIOS version    | |                            | | - Anomaly alerts  | |
  | +-------------------+ |                            | | - Periodic summary| |
  +-----------------------+                            | +-------------------+ |
                                                       +-----------------------+
```

## Data Flow

```
1. Agent Loop Tick (every N seconds)
   |
   +---> Collect CPU metrics
   +---> Collect Memory metrics
   +---> Collect Disk metrics
   +---> Collect Thermal metrics
   +---> Collect Battery metrics
   |
   +---> Store all metrics in SQLite
   |
   +---> Update rolling history buffers
   |
   +---> Calculate composite health score
   +---> Store health score
   |
   +---> Analyze trends (SMA/EMA/regression)
   +---> Detect anomalies (Z-score/IQR)
   |
   +---> Update CLI dashboard (if enabled)
   +---> Log periodic summary
   +---> Log anomaly alerts (WARNING level)
   |
   +---> Periodic data cleanup (hourly)
```

## Threading Model

The agent runs in a single-threaded event loop. SQLite access is
protected by a threading lock for future multi-threaded extensions.
Database connections are thread-local to support concurrent readers.

## Configuration

All configuration is passed via command-line arguments:
- `--interval`: Collection frequency (seconds)
- `--db-path`: SQLite database file path
- `--log-level`: Logging verbosity
- `--dashboard`: Enable/disable live terminal UI
- `--retention`: Data retention period (days)
