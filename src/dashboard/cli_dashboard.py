"""Terminal-based live dashboard using the rich library.

Displays real-time system health metrics in a color-coded table that
refreshes every 2 seconds. Uses rich's Live display for flicker-free
terminal updates.
"""

import logging
import time
from typing import Any, Dict, Optional

from rich.console import Console
from rich.layout import Layout
from rich.live import Live
from rich.panel import Panel
from rich.table import Table
from rich.text import Text

from src.analyzer.health_scorer import HealthStatus

logger = logging.getLogger(__name__)

# Color mapping for health statuses
_STATUS_COLORS = {
    HealthStatus.HEALTHY: "green",
    HealthStatus.WARNING: "yellow",
    HealthStatus.CRITICAL: "red",
    HealthStatus.UNKNOWN: "dim",
    "Healthy": "green",
    "Warning": "yellow",
    "Critical": "red",
    "Unknown": "dim",
}

# Threshold-based color helpers
_CPU_WARN = 70.0
_CPU_CRIT = 90.0
_MEM_WARN = 75.0
_MEM_CRIT = 90.0
_TEMP_WARN = 75.0
_TEMP_CRIT = 90.0
_BATT_WARN = 30.0
_BATT_CRIT = 15.0


class CLIDashboard:
    """Terminal dashboard for live system health display.

    Renders a rich table with CPU, Memory, Disk, Temperature, Battery,
    and Health Score rows. Each metric is color-coded based on its
    current value relative to warning/critical thresholds.
    """

    def __init__(self, refresh_interval: float = 2.0) -> None:
        """Initialize the CLI dashboard.

        Args:
            refresh_interval: Seconds between display refreshes.
        """
        self._console = Console()
        self._refresh_interval = refresh_interval
        self._latest_data: Dict[str, Any] = {}

    def update(
        self,
        cpu_data: Optional[Dict[str, Any]] = None,
        memory_data: Optional[Dict[str, Any]] = None,
        disk_data: Optional[Dict[str, Any]] = None,
        thermal_data: Optional[Dict[str, Any]] = None,
        battery_data: Optional[Dict[str, Any]] = None,
        health_report: Optional[Any] = None,
        trend_info: Optional[Dict[str, str]] = None,
    ) -> None:
        """Update the dashboard with the latest metric data.

        Args:
            cpu_data: Latest CPU metrics dictionary.
            memory_data: Latest memory metrics dictionary.
            disk_data: Latest disk metrics dictionary.
            thermal_data: Latest thermal metrics dictionary.
            battery_data: Latest battery metrics dictionary.
            health_report: Latest HealthReport object.
            trend_info: Dictionary of metric name -> trend direction string.
        """
        if cpu_data:
            self._latest_data["cpu"] = cpu_data
        if memory_data:
            self._latest_data["memory"] = memory_data
        if disk_data:
            self._latest_data["disk"] = disk_data
        if thermal_data:
            self._latest_data["thermal"] = thermal_data
        if battery_data:
            self._latest_data["battery"] = battery_data
        if health_report:
            self._latest_data["health"] = health_report
        if trend_info:
            self._latest_data["trends"] = trend_info

    def render(self) -> Panel:
        """Render the current dashboard state as a rich Panel.

        Returns:
            Rich Panel containing the metrics table.
        """
        table = Table(
            title="Windows System Health Monitor",
            show_header=True,
            header_style="bold cyan",
            border_style="blue",
            expand=True,
        )

        table.add_column("Metric", style="bold", width=20)
        table.add_column("Value", justify="right", width=15)
        table.add_column("Status", justify="center", width=12)
        table.add_column("Trend", justify="center", width=12)
        table.add_column("Details", width=30)

        trends = self._latest_data.get("trends", {})

        # --- CPU Row ---
        cpu = self._latest_data.get("cpu", {})
        cpu_pct = cpu.get("cpu_percent_overall")
        if cpu_pct is not None:
            cpu_color = self._value_color(cpu_pct, _CPU_WARN, _CPU_CRIT)
            cpu_status = self._value_status(cpu_pct, _CPU_WARN, _CPU_CRIT)
            freq = cpu.get("cpu_freq_current_mhz")
            freq_str = f"{freq:.0f} MHz" if freq else "N/A"
            table.add_row(
                "CPU Usage",
                Text(f"{cpu_pct:.1f}%", style=cpu_color),
                Text(cpu_status, style=_STATUS_COLORS.get(cpu_status, "dim")),
                trends.get("cpu", "---"),
                f"Freq: {freq_str} | Cores: {cpu.get('cpu_count_logical', 'N/A')}",
            )
        else:
            table.add_row("CPU Usage", "N/A", "Unknown", "---", "")

        # --- Memory Row ---
        mem = self._latest_data.get("memory", {})
        mem_pct = mem.get("virtual_percent")
        if mem_pct is not None:
            mem_color = self._value_color(mem_pct, _MEM_WARN, _MEM_CRIT)
            mem_status = self._value_status(mem_pct, _MEM_WARN, _MEM_CRIT)
            used_gb = (mem.get("virtual_used_bytes") or 0) / (1024 ** 3)
            total_gb = (mem.get("virtual_total_bytes") or 0) / (1024 ** 3)
            table.add_row(
                "Memory Usage",
                Text(f"{mem_pct:.1f}%", style=mem_color),
                Text(mem_status, style=_STATUS_COLORS.get(mem_status, "dim")),
                trends.get("memory", "---"),
                f"{used_gb:.1f} / {total_gb:.1f} GB | Pressure: {mem.get('memory_pressure', 'N/A')}",
            )
        else:
            table.add_row("Memory Usage", "N/A", "Unknown", "---", "")

        # --- Disk I/O Row ---
        disk = self._latest_data.get("disk", {})
        read_bps = disk.get("io_read_bytes_per_sec")
        write_bps = disk.get("io_write_bytes_per_sec")
        if read_bps is not None and write_bps is not None:
            read_mb = read_bps / (1024 * 1024)
            write_mb = write_bps / (1024 * 1024)
            total_mb = read_mb + write_mb
            disk_color = self._value_color(total_mb, 50.0, 100.0)
            table.add_row(
                "Disk I/O",
                Text(f"{total_mb:.1f} MB/s", style=disk_color),
                Text("Healthy", style="green"),
                trends.get("disk", "---"),
                f"R: {read_mb:.1f} MB/s | W: {write_mb:.1f} MB/s",
            )
        else:
            # Show partition usage instead
            partitions = disk.get("partitions", [])
            if partitions:
                p = partitions[0]
                table.add_row(
                    "Disk Usage",
                    f"{p.get('percent', 0):.1f}%",
                    self._value_status(p.get("percent", 0), 70.0, 90.0),
                    trends.get("disk", "---"),
                    f"{p.get('mountpoint', '')} ({p.get('fstype', '')})",
                )
            else:
                table.add_row("Disk I/O", "N/A", "Unknown", "---", "")

        # --- Temperature Row ---
        thermal = self._latest_data.get("thermal", {})
        temp = thermal.get("cpu_temp_c")
        if temp is not None:
            temp_color = self._value_color(temp, _TEMP_WARN, _TEMP_CRIT)
            temp_status = self._value_status(temp, _TEMP_WARN, _TEMP_CRIT)
            throttle = "THROTTLING" if thermal.get("is_throttling") else "Normal"
            table.add_row(
                "Temperature",
                Text(f"{temp:.1f} C", style=temp_color),
                Text(temp_status, style=_STATUS_COLORS.get(temp_status, "dim")),
                trends.get("thermal", "---"),
                f"Source: {thermal.get('source', 'N/A')} | {throttle}",
            )
        else:
            table.add_row(
                "Temperature", "N/A", "Unknown", "---",
                f"Source: {thermal.get('source', 'unavailable')}",
            )

        # --- Battery Row ---
        batt = self._latest_data.get("battery", {})
        batt_pct = batt.get("percent")
        if batt_pct is not None:
            batt_color = self._value_color_inverted(batt_pct, _BATT_WARN, _BATT_CRIT)
            batt_status = self._value_status_inverted(batt_pct, _BATT_WARN, _BATT_CRIT)
            table.add_row(
                "Battery",
                Text(f"{batt_pct:.1f}%", style=batt_color),
                Text(batt_status, style=_STATUS_COLORS.get(batt_status, "dim")),
                trends.get("battery", "---"),
                f"{batt.get('power_source', 'N/A')} | {batt.get('time_left_str', 'N/A')}",
            )
        else:
            has_batt = batt.get("has_battery", False)
            detail = "No battery detected" if not has_batt else "Data unavailable"
            table.add_row("Battery", "N/A", "Unknown", "---", detail)

        # --- Health Score Row ---
        health = self._latest_data.get("health")
        if health is not None:
            score = getattr(health, "overall_score", None) or health.get("overall_score") if isinstance(health, dict) else health.overall_score
            status = getattr(health, "overall_status", None)
            if status is None and isinstance(health, dict):
                status_str = health.get("overall_status", "Unknown")
            else:
                status_str = status.value if hasattr(status, "value") else str(status)

            score_color = "green" if score >= 80 else ("yellow" if score >= 50 else "red")
            table.add_row(
                "Health Score",
                Text(f"{score:.0f}/100", style=f"bold {score_color}"),
                Text(status_str, style=_STATUS_COLORS.get(status_str, "dim")),
                "",
                "Composite weighted score",
            )
        else:
            table.add_row("Health Score", "---", "---", "", "Awaiting data...")

        # Determine overall panel border color
        border_color = "green"
        if health is not None:
            score_val = getattr(health, "overall_score", 80) if not isinstance(health, dict) else health.get("overall_score", 80)
            if score_val < 50:
                border_color = "red"
            elif score_val < 80:
                border_color = "yellow"

        timestamp = cpu.get("timestamp", "")
        return Panel(
            table,
            title=f"[bold white]Live Metrics[/bold white] [dim]({timestamp})[/dim]",
            border_style=border_color,
            padding=(1, 2),
        )

    def print_once(self) -> None:
        """Print the dashboard once to the terminal (non-live mode)."""
        self._console.print(self.render())

    @staticmethod
    def _value_color(
        value: float, warn_threshold: float, crit_threshold: float
    ) -> str:
        """Get color string based on value vs thresholds (higher is worse).

        Args:
            value: Current metric value.
            warn_threshold: Warning threshold.
            crit_threshold: Critical threshold.

        Returns:
            Rich color string.
        """
        if value >= crit_threshold:
            return "bold red"
        elif value >= warn_threshold:
            return "yellow"
        else:
            return "green"

    @staticmethod
    def _value_color_inverted(
        value: float, warn_threshold: float, crit_threshold: float
    ) -> str:
        """Get color string based on value vs thresholds (lower is worse).

        Args:
            value: Current metric value.
            warn_threshold: Warning threshold (below this is concerning).
            crit_threshold: Critical threshold (below this is critical).

        Returns:
            Rich color string.
        """
        if value <= crit_threshold:
            return "bold red"
        elif value <= warn_threshold:
            return "yellow"
        else:
            return "green"

    @staticmethod
    def _value_status(
        value: float, warn_threshold: float, crit_threshold: float
    ) -> str:
        """Get status string where higher values are worse."""
        if value >= crit_threshold:
            return "Critical"
        elif value >= warn_threshold:
            return "Warning"
        else:
            return "Healthy"

    @staticmethod
    def _value_status_inverted(
        value: float, warn_threshold: float, crit_threshold: float
    ) -> str:
        """Get status string where lower values are worse."""
        if value <= crit_threshold:
            return "Critical"
        elif value <= warn_threshold:
            return "Warning"
        else:
            return "Healthy"
