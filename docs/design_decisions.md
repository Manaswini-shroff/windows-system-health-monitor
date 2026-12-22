# Design Decisions

This document records the key technical decisions made during the design
of the Windows System Health Monitor, along with the rationale and
tradeoffs considered.

---

## 1. Why psutil for Telemetry Collection

### Decision
Use the `psutil` (process and system utilities) library as the primary
interface for collecting hardware and OS metrics.

### Rationale
- **Cross-platform with Windows priority**: psutil provides a unified API
  that works on Windows, Linux, and macOS. This means the same codebase
  runs in CI on Ubuntu while targeting Windows production use.
- **Mature and battle-tested**: psutil has been maintained since 2009 and
  is used in production by tools like `glances`, `conda`, and Jupyter.
- **Low overhead**: psutil reads from OS kernel interfaces (`/proc` on
  Linux, Performance Counters / WMI on Windows) with minimal CPU cost.
- **Rich API surface**: Covers CPU, memory, disk, network, sensors,
  battery, processes, and boot time in a single dependency.

### Tradeoffs
- **Limited thermal on Windows**: `psutil.sensors_temperatures()` is
  not implemented on Windows. We mitigate this with a WMI fallback.
- **No GPU metrics**: psutil does not cover GPU telemetry. A future
  extension could add `pynvml` or `GPUtil` for NVIDIA GPUs.
- **Snapshot-only**: psutil provides point-in-time readings, not
  continuous event streams. We compensate by polling at regular
  intervals and computing deltas ourselves.

### Alternatives Considered
| Alternative       | Why Not Chosen                                   |
|-------------------|--------------------------------------------------|
| WMI directly      | Windows-only; much more verbose API              |
| Performance Counters (PDH) | Windows-only; C API requires ctypes bindings |
| `/proc` parsing   | Linux-only; not portable to Windows              |
| `py-cpuinfo`      | CPU info only; no memory/disk/battery coverage   |

---

## 2. Why SQLite for Time-Series Storage

### Decision
Use SQLite as the embedded database for storing telemetry time-series data.

### Rationale
- **Zero configuration**: No server process, no network, no credentials.
  A single file contains the entire database.
- **Embedded and portable**: The database file can be copied, backed up,
  or shipped to a central analysis server as a single artifact.
- **Time-series capable**: With timestamp-indexed tables and WAL journal
  mode, SQLite handles sequential writes at the rates we need (one row
  per table per collection interval).
- **Python built-in**: The `sqlite3` module is part of the Python standard
  library. No additional binary dependencies are needed.
- **Proven scale**: SQLite handles databases up to 281 TB and is used in
  more deployed instances than any other database engine.

### Tradeoffs
- **No built-in time-series features**: Unlike InfluxDB or TimescaleDB,
  SQLite has no native downsampling, retention policies, or continuous
  queries. We implement cleanup manually.
- **Write contention**: SQLite uses a database-level write lock. At our
  write rates (~6 inserts per cycle), this is not a bottleneck, but
  scaling to hundreds of concurrent agents would require a client-server
  database.
- **No network access**: SQLite is local-only. For multi-device fleet
  monitoring, agents would need to export data (e.g., via HTTP push)
  to a centralized store.

### Alternatives Considered
| Alternative   | Why Not Chosen                                       |
|---------------|------------------------------------------------------|
| InfluxDB      | Requires separate server process; overkill for single-device |
| PostgreSQL    | Server-based; unnecessary complexity for local agent |
| CSV files     | No indexing, no querying, no concurrent access       |
| In-memory only| Data lost on restart; no historical analysis         |

---

## 3. Why rich for Terminal Dashboard

### Decision
Use the `rich` library for the terminal-based live dashboard.

### Rationale
- **Best-in-class terminal rendering**: rich provides tables, panels,
  color coding, layouts, and live-updating displays out of the box.
- **No curses dependency**: Unlike `ncurses`-based libraries, rich
  works on Windows terminals (CMD, PowerShell, Windows Terminal)
  without additional configuration.
- **Declarative API**: Building a table with status colors is a few
  lines of code rather than manual cursor positioning.
- **Active maintenance**: rich is one of the most popular Python
  libraries (87k+ GitHub stars) with regular releases.

### Tradeoffs
- **Terminal-only**: No web UI or graphical interface. For a richer
  experience, a future extension could add a Flask/Grafana dashboard.
- **No interactivity**: rich's Live display is view-only. Interactive
  features (drill-down, historical charts) would require `textual`
  (rich's TUI framework) or a different approach.

### Alternatives Considered
| Alternative   | Why Not Chosen                                       |
|---------------|------------------------------------------------------|
| `curses`      | Poor Windows support; low-level API                  |
| `textual`     | More powerful but heavier; overkill for status table |
| `blessed`     | Less mature; fewer features than rich                |
| `tabulate`    | No live refresh; static output only                  |

---

## 4. Anomaly Detection Methods

### Decision
Implement both Z-score and IQR-based anomaly detection.

### Rationale
- **Z-score** is effective for normally distributed metrics like CPU
  usage, which tends to cluster around a mean during steady workloads.
- **IQR** is robust to skewed distributions and doesn't assume
  normality, making it suitable for disk I/O patterns that often have
  long tails.
- Using **both methods** and merging results reduces false negatives
  while deduplication prevents alert fatigue.

### Configuration
- Z-score threshold: 2.5 (default) catches ~1.2% of normal data
- IQR multiplier: 1.5 (standard Tukey fence)
- Both are configurable per-instance

---

## 5. Health Scoring Weights

### Decision
Weight components: CPU (30%), Memory (25%), Disk (20%), Thermal (15%), Battery (10%).

### Rationale
- **CPU and Memory** have the highest weights because they most directly
  affect user-perceived performance and system stability.
- **Disk** is weighted moderately; full disks cause failures but high
  I/O is often transient.
- **Thermal** is important for hardware longevity but is often
  self-managed by firmware.
- **Battery** has the lowest weight since desktops may have no battery,
  and low battery alone rarely indicates system health problems.

---

## 6. Single-Threaded Agent Loop

### Decision
Run the collection-analysis-display pipeline in a single thread.

### Rationale
- **Simplicity**: A single-threaded loop is easier to reason about,
  debug, and test.
- **Low overhead**: At 5-second intervals, there is ample time to
  complete all collection, storage, and analysis within one cycle.
- **SQLite-friendly**: SQLite's write lock means concurrent writers
  offer no advantage.

### Future Extension
If collection latency becomes an issue (e.g., WMI calls timing out),
collectors could be moved to a thread pool with results merged in the
main loop.

---

## 7. Data Retention Strategy

### Decision
Default 7-day retention with automatic cleanup every ~hour.

### Rationale
- At 5-second intervals, each table accumulates ~17,280 rows/day.
  Seven days produces ~120,000 rows per table - well within SQLite's
  comfortable range.
- Hourly cleanup batches deletions to minimize write amplification
  compared to per-cycle cleanup.
- The retention period is configurable via `--retention` flag.
