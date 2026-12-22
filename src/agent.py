"""Main monitoring agent orchestration loop.

Coordinates the collect -> store -> analyze -> alert cycle. Runs
continuously at a configurable interval with graceful shutdown on
SIGINT/SIGTERM. Optionally displays a live terminal dashboard.
"""

import argparse
import logging
import signal
import sys
import time
from datetime import datetime, timezone
from typing import Any, Dict, Optional

from src.collector.cpu_collector import CPUCollector
from src.collector.memory_collector import MemoryCollector
from src.collector.disk_collector import DiskCollector
from src.collector.thermal_collector import ThermalCollector
from src.collector.battery_collector import BatteryCollector
from src.collector.system_info import SystemInfoCollector
from src.analyzer.anomaly_detector import AnomalyDetector, Severity
from src.analyzer.trend_analyzer import TrendAnalyzer, TrendDirection
from src.analyzer.health_scorer import HealthScorer, HealthStatus
from src.storage.db_manager import DatabaseManager
from src.dashboard.cli_dashboard import CLIDashboard

logger = logging.getLogger("health_monitor")

# Global shutdown flag
_shutdown_requested = False


def _signal_handler(signum: int, frame: Any) -> None:
    """Handle SIGINT and SIGTERM for graceful shutdown."""
    global _shutdown_requested
    sig_name = signal.Signals(signum).name
    logger.info("Received %s — initiating graceful shutdown...", sig_name)
    _shutdown_requested = True


class MonitorAgent:
    """System health monitoring agent.

    Orchestrates the full telemetry pipeline: data collection from
    all sensor modules, persistent storage in SQLite, statistical
    analysis (anomaly detection, trend analysis, health scoring),
    and optional live dashboard display.
    """

    def __init__(
        self,
        interval: float = 5.0,
        db_path: str = "health_metrics.db",
        enable_dashboard: bool = False,
        retention_days: int = 7,
    ) -> None:
        """Initialize the monitoring agent.

        Args:
            interval: Collection interval in seconds.
            db_path: Path to the SQLite database file.
            enable_dashboard: If True, display live terminal dashboard.
            retention_days: Days of data to retain before cleanup.
        """
        self._interval = interval
        self._retention_days = retention_days
        self._enable_dashboard = enable_dashboard
        self._cycle_count = 0

        # Collectors
        self._cpu_collector = CPUCollector(interval=0.1)
        self._memory_collector = MemoryCollector()
        self._disk_collector = DiskCollector()
        self._thermal_collector = ThermalCollector()
        self._battery_collector = BatteryCollector()
        self._system_info_collector = SystemInfoCollector()

        # Analyzers
        self._anomaly_detector = AnomalyDetector()
        self._trend_analyzer = TrendAnalyzer()
        self._health_scorer = HealthScorer()

        # Storage
        self._db = DatabaseManager(db_path)

        # Dashboard
        self._dashboard = CLIDashboard() if enable_dashboard else None

        # Metric history buffers for analysis
        self._cpu_history: list = []
        self._memory_history: list = []
        self._temp_history: list = []
        self._max_history = 100

    def start(self) -> None:
        """Start the monitoring agent loop.

        Runs until a shutdown signal is received. Collects metrics,
        stores them, runs analysis, and optionally updates the dashboard
        on each cycle.
        """
        global _shutdown_requested

        logger.info("Starting Windows System Health Monitor agent")
        logger.info("Collection interval: %.1f seconds", self._interval)
        logger.info("Database: %s", self._db.db_path)

        # Initialize database
        self._db.init_db()

        # Collect and store static system info
        self._collect_system_info()

        # Register signal handlers
        signal.signal(signal.SIGINT, _signal_handler)
        if hasattr(signal, "SIGTERM"):
            signal.signal(signal.SIGTERM, _signal_handler)

        logger.info("Agent started. Press Ctrl+C to stop.")

        try:
            if self._enable_dashboard and self._dashboard:
                self._run_with_dashboard()
            else:
                self._run_headless()
        except KeyboardInterrupt:
            logger.info("Keyboard interrupt received")
        finally:
            self._shutdown()

    def _run_headless(self) -> None:
        """Run the collection loop without dashboard display."""
        global _shutdown_requested

        while not _shutdown_requested:
            cycle_start = time.monotonic()

            try:
                self._run_cycle()
            except Exception as exc:
                logger.error("Error in collection cycle: %s", exc, exc_info=True)

            # Sleep for remaining interval time
            elapsed = time.monotonic() - cycle_start
            sleep_time = max(0, self._interval - elapsed)
            if sleep_time > 0 and not _shutdown_requested:
                time.sleep(sleep_time)

    def _run_with_dashboard(self) -> None:
        """Run the collection loop with live dashboard display."""
        global _shutdown_requested
        from rich.live import Live

        with Live(
            self._dashboard.render(),
            refresh_per_second=1,
            console=self._dashboard._console,
        ) as live:
            while not _shutdown_requested:
                cycle_start = time.monotonic()

                try:
                    self._run_cycle()
                    live.update(self._dashboard.render())
                except Exception as exc:
                    logger.error("Error in collection cycle: %s", exc, exc_info=True)

                elapsed = time.monotonic() - cycle_start
                sleep_time = max(0, self._interval - elapsed)
                if sleep_time > 0 and not _shutdown_requested:
                    time.sleep(sleep_time)

    def _run_cycle(self) -> None:
        """Execute one collect -> store -> analyze -> alert cycle."""
        self._cycle_count += 1

        # --- Collect ---
        cpu_data = self._cpu_collector.collect()
        memory_data = self._memory_collector.collect()
        disk_data = self._disk_collector.collect()
        thermal_data = self._thermal_collector.collect()
        battery_data = self._battery_collector.collect()

        # --- Store ---
        self._store_metrics(cpu_data, memory_data, disk_data, thermal_data, battery_data)

        # --- Update history buffers ---
        self._update_history(cpu_data, memory_data, thermal_data)

        # --- Analyze ---
        health_report = self._analyze_health(
            cpu_data, memory_data, disk_data, thermal_data, battery_data
        )

        # Store health score
        self._store_health_score(health_report)

        # Trend analysis
        trend_info = self._analyze_trends()

        # Anomaly detection
        self._detect_anomalies()

        # --- Dashboard update ---
        if self._dashboard:
            self._dashboard.update(
                cpu_data=cpu_data,
                memory_data=memory_data,
                disk_data=disk_data,
                thermal_data=thermal_data,
                battery_data=battery_data,
                health_report=health_report,
                trend_info=trend_info,
            )

        # --- Log summary ---
        if self._cycle_count % 12 == 1:  # Log every ~minute at 5s interval
            self._log_summary(cpu_data, memory_data, health_report)

        # --- Periodic cleanup ---
        if self._cycle_count % 720 == 0:  # Every ~hour at 5s interval
            self._db.cleanup_old_data(self._retention_days)

    def _collect_system_info(self) -> None:
        """Collect and store static system information."""
        try:
            info = self._system_info_collector.collect()
            self._db.store_metric("system_info", info)
            logger.info(
                "System: %s %s on %s (%s)",
                info.get("os_name"), info.get("os_version"),
                info.get("hostname"), info.get("processor"),
            )
        except Exception as exc:
            logger.error("Failed to collect system info: %s", exc)

    def _store_metrics(
        self,
        cpu_data: Dict[str, Any],
        memory_data: Dict[str, Any],
        disk_data: Dict[str, Any],
        thermal_data: Dict[str, Any],
        battery_data: Dict[str, Any],
    ) -> None:
        """Store all collected metrics in the database."""
        try:
            self._db.store_metric("cpu_metrics", cpu_data)
            self._db.store_metric("memory_metrics", memory_data)
            self._db.store_metric("disk_metrics", disk_data)
            self._db.store_metric("thermal_metrics", thermal_data)
            self._db.store_metric("battery_metrics", battery_data)
        except Exception as exc:
            logger.error("Failed to store metrics: %s", exc)

    def _update_history(
        self,
        cpu_data: Dict[str, Any],
        memory_data: Dict[str, Any],
        thermal_data: Dict[str, Any],
    ) -> None:
        """Update rolling history buffers for analysis."""
        cpu_pct = cpu_data.get("cpu_percent_overall")
        if cpu_pct is not None:
            self._cpu_history.append(cpu_pct)
            if len(self._cpu_history) > self._max_history:
                self._cpu_history.pop(0)

        mem_pct = memory_data.get("virtual_percent")
        if mem_pct is not None:
            self._memory_history.append(mem_pct)
            if len(self._memory_history) > self._max_history:
                self._memory_history.pop(0)

        temp = thermal_data.get("cpu_temp_c")
        if temp is not None:
            self._temp_history.append(temp)
            if len(self._temp_history) > self._max_history:
                self._temp_history.pop(0)

    def _analyze_health(
        self,
        cpu_data: Dict[str, Any],
        memory_data: Dict[str, Any],
        disk_data: Dict[str, Any],
        thermal_data: Dict[str, Any],
        battery_data: Dict[str, Any],
    ) -> Any:
        """Run health scoring on current metrics."""
        # Get primary disk usage percent
        disk_percent = None
        partitions = disk_data.get("partitions", [])
        if partitions:
            disk_percent = partitions[0].get("percent")

        return self._health_scorer.calculate_score(
            cpu_percent=cpu_data.get("cpu_percent_overall"),
            memory_percent=memory_data.get("virtual_percent"),
            disk_percent=disk_percent,
            temperature_c=thermal_data.get("cpu_temp_c"),
            battery_percent=battery_data.get("percent"),
            timestamp=cpu_data.get("timestamp", ""),
        )

    def _store_health_score(self, report: Any) -> None:
        """Store a health report in the database."""
        try:
            components_data = []
            for comp in report.components:
                components_data.append({
                    "name": comp.name,
                    "score": comp.score,
                    "weight": comp.weight,
                    "status": comp.status.value,
                    "details": comp.details,
                })

            data = {
                "timestamp": report.timestamp,
                "overall_score": report.overall_score,
                "overall_status": report.overall_status.value,
                "cpu_score": next(
                    (c.score for c in report.components if c.name == "CPU"), None
                ),
                "memory_score": next(
                    (c.score for c in report.components if c.name == "Memory"), None
                ),
                "disk_score": next(
                    (c.score for c in report.components if c.name == "Disk"), None
                ),
                "thermal_score": next(
                    (c.score for c in report.components if c.name == "Thermal"), None
                ),
                "battery_score": next(
                    (c.score for c in report.components if c.name == "Battery"), None
                ),
                "components": components_data,
            }
            self._db.store_metric("health_scores", data)
        except Exception as exc:
            logger.error("Failed to store health score: %s", exc)

    def _analyze_trends(self) -> Dict[str, str]:
        """Run trend analysis on metric history buffers.

        Returns:
            Dictionary mapping metric names to trend direction strings.
        """
        trends: Dict[str, str] = {}

        if len(self._cpu_history) >= 5:
            result = self._trend_analyzer.detect_trend(self._cpu_history[-20:])
            trends["cpu"] = result.direction.value

        if len(self._memory_history) >= 5:
            result = self._trend_analyzer.detect_trend(self._memory_history[-20:])
            trends["memory"] = result.direction.value

        if len(self._temp_history) >= 5:
            result = self._trend_analyzer.detect_trend(self._temp_history[-20:])
            trends["thermal"] = result.direction.value

        return trends

    def _detect_anomalies(self) -> None:
        """Run anomaly detection and log any findings."""
        for name, history in [
            ("CPU", self._cpu_history),
            ("Memory", self._memory_history),
            ("Temperature", self._temp_history),
        ]:
            if len(history) < 10:
                continue

            anomalies = self._anomaly_detector.detect(history[-50:])
            for anomaly in anomalies:
                if anomaly.severity in (Severity.HIGH, Severity.CRITICAL):
                    logger.warning(
                        "ANOMALY [%s] %s: value=%.2f, expected_range=%s, "
                        "severity=%s, method=%s",
                        name, anomaly.severity.value, anomaly.value,
                        anomaly.expected_range, anomaly.severity.value,
                        anomaly.method,
                    )

    def _log_summary(
        self,
        cpu_data: Dict[str, Any],
        memory_data: Dict[str, Any],
        health_report: Any,
    ) -> None:
        """Log a periodic health summary."""
        logger.info(
            "Cycle %d | CPU: %.1f%% | Mem: %.1f%% | Health: %.0f/100 (%s)",
            self._cycle_count,
            cpu_data.get("cpu_percent_overall", 0),
            memory_data.get("virtual_percent", 0),
            health_report.overall_score,
            health_report.overall_status.value,
        )

    def _shutdown(self) -> None:
        """Perform graceful shutdown."""
        logger.info("Shutting down agent (completed %d cycles)...", self._cycle_count)
        try:
            self._db.close()
        except Exception as exc:
            logger.error("Error closing database: %s", exc)
        logger.info("Agent stopped.")


def parse_args() -> argparse.Namespace:
    """Parse command-line arguments.

    Returns:
        Parsed argument namespace.
    """
    parser = argparse.ArgumentParser(
        description="Windows System Health Monitor - Telemetry Collection Agent",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=(
            "Examples:\n"
            "  python -m src.agent --interval 5\n"
            "  python -m src.agent --dashboard --interval 2\n"
            "  python -m src.agent --db-path /tmp/metrics.db --log-level DEBUG\n"
        ),
    )
    parser.add_argument(
        "--interval", type=float, default=5.0,
        help="Collection interval in seconds (default: 5.0)",
    )
    parser.add_argument(
        "--db-path", type=str, default="health_metrics.db",
        help="Path to SQLite database file (default: health_metrics.db)",
    )
    parser.add_argument(
        "--log-level", type=str, default="INFO",
        choices=["DEBUG", "INFO", "WARNING", "ERROR"],
        help="Logging level (default: INFO)",
    )
    parser.add_argument(
        "--dashboard", action="store_true",
        help="Enable live CLI dashboard",
    )
    parser.add_argument(
        "--retention", type=int, default=7,
        help="Data retention period in days (default: 7)",
    )
    return parser.parse_args()


def setup_logging(level: str) -> None:
    """Configure logging with structured format.

    Args:
        level: Logging level string (DEBUG, INFO, WARNING, ERROR).
    """
    numeric_level = getattr(logging, level.upper(), logging.INFO)
    logging.basicConfig(
        level=numeric_level,
        format="%(asctime)s [%(levelname)-8s] %(name)s: %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
        handlers=[
            logging.StreamHandler(sys.stdout),
        ],
    )


def main() -> None:
    """Entry point for the monitoring agent."""
    args = parse_args()
    setup_logging(args.log_level)

    agent = MonitorAgent(
        interval=args.interval,
        db_path=args.db_path,
        enable_dashboard=args.dashboard,
        retention_days=args.retention,
    )
    agent.start()


if __name__ == "__main__":
    main()
