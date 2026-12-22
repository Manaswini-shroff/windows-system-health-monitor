"""Disk I/O telemetry collector using psutil.

Collects per-partition disk usage and system-wide disk I/O counters
including read/write bytes, counts, and time. Calculates I/O throughput
rates between successive samples.
"""

import logging
import time
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple

import psutil

logger = logging.getLogger(__name__)


class DiskCollector:
    """Collects disk usage and I/O performance metrics.

    Tracks per-partition space utilization and system-level disk I/O
    counters. Maintains state between samples to compute throughput
    rates (bytes/sec, IOPS).
    """

    def __init__(self) -> None:
        """Initialize the disk collector."""
        self._prev_io: Optional[Any] = None
        self._prev_time: Optional[float] = None

    def collect(self) -> Dict[str, Any]:
        """Collect a full snapshot of disk metrics.

        Returns:
            Dictionary containing:
                - timestamp: ISO 8601 timestamp
                - partitions: list of per-partition usage dicts
                - io_read_bytes: cumulative bytes read since boot
                - io_write_bytes: cumulative bytes written since boot
                - io_read_count: cumulative read operations
                - io_write_count: cumulative write operations
                - io_read_time_ms: cumulative read time in milliseconds
                - io_write_time_ms: cumulative write time in milliseconds
                - io_read_bytes_per_sec: read throughput rate
                - io_write_bytes_per_sec: write throughput rate
                - io_read_iops: read operations per second
                - io_write_iops: write operations per second
        """
        now = datetime.now(timezone.utc)
        current_time = time.monotonic()
        metrics: Dict[str, Any] = {
            "timestamp": now.isoformat(),
        }

        # --- Partition Usage ---
        metrics["partitions"] = self._collect_partitions()

        # --- Disk I/O Counters ---
        try:
            io = psutil.disk_io_counters()
            if io is not None:
                metrics["io_read_bytes"] = io.read_bytes
                metrics["io_write_bytes"] = io.write_bytes
                metrics["io_read_count"] = io.read_count
                metrics["io_write_count"] = io.write_count
                metrics["io_read_time_ms"] = io.read_time
                metrics["io_write_time_ms"] = io.write_time

                # Compute throughput rates
                rates = self._compute_rates(io, current_time)
                metrics["io_read_bytes_per_sec"] = rates[0]
                metrics["io_write_bytes_per_sec"] = rates[1]
                metrics["io_read_iops"] = rates[2]
                metrics["io_write_iops"] = rates[3]

                self._prev_io = io
                self._prev_time = current_time
            else:
                self._set_io_none(metrics)
        except Exception as exc:
            logger.warning("Failed to read disk I/O counters: %s", exc)
            self._set_io_none(metrics)

        return metrics

    def _collect_partitions(self) -> List[Dict[str, Any]]:
        """Collect usage statistics for each mounted partition.

        Returns:
            List of dicts with device, mountpoint, fstype, total, used,
            free, and percent for each accessible partition.
        """
        partitions: List[Dict[str, Any]] = []
        try:
            for part in psutil.disk_partitions(all=False):
                try:
                    usage = psutil.disk_usage(part.mountpoint)
                    partitions.append({
                        "device": part.device,
                        "mountpoint": part.mountpoint,
                        "fstype": part.fstype,
                        "total_bytes": usage.total,
                        "used_bytes": usage.used,
                        "free_bytes": usage.free,
                        "percent": usage.percent,
                    })
                except (PermissionError, OSError) as exc:
                    logger.debug(
                        "Cannot read partition %s: %s", part.mountpoint, exc
                    )
        except Exception as exc:
            logger.warning("Failed to enumerate partitions: %s", exc)

        return partitions

    def _compute_rates(
        self, current_io: Any, current_time: float
    ) -> Tuple[float, float, float, float]:
        """Compute I/O throughput rates from counter deltas.

        Args:
            current_io: Current psutil disk_io_counters() result.
            current_time: Current monotonic timestamp.

        Returns:
            Tuple of (read_bytes/s, write_bytes/s, read_iops, write_iops).
            Returns zeros if no previous sample exists.
        """
        if self._prev_io is None or self._prev_time is None:
            return (0.0, 0.0, 0.0, 0.0)

        elapsed = current_time - self._prev_time
        if elapsed <= 0:
            return (0.0, 0.0, 0.0, 0.0)

        read_bytes_sec = round(
            (current_io.read_bytes - self._prev_io.read_bytes) / elapsed, 2
        )
        write_bytes_sec = round(
            (current_io.write_bytes - self._prev_io.write_bytes) / elapsed, 2
        )
        read_iops = round(
            (current_io.read_count - self._prev_io.read_count) / elapsed, 2
        )
        write_iops = round(
            (current_io.write_count - self._prev_io.write_count) / elapsed, 2
        )

        return (read_bytes_sec, write_bytes_sec, read_iops, write_iops)

    @staticmethod
    def _set_io_none(metrics: Dict[str, Any]) -> None:
        """Set all I/O metric fields to None."""
        for key in (
            "io_read_bytes", "io_write_bytes",
            "io_read_count", "io_write_count",
            "io_read_time_ms", "io_write_time_ms",
            "io_read_bytes_per_sec", "io_write_bytes_per_sec",
            "io_read_iops", "io_write_iops",
        ):
            metrics[key] = None

    @staticmethod
    def bytes_to_human(num_bytes: Optional[int]) -> str:
        """Convert byte count to human-readable string.

        Args:
            num_bytes: Number of bytes.

        Returns:
            Human-readable string (e.g., '256.50 GB').
        """
        if num_bytes is None:
            return "N/A"
        for unit in ("B", "KB", "MB", "GB", "TB"):
            if abs(num_bytes) < 1024.0:
                return f"{num_bytes:.2f} {unit}"
            num_bytes /= 1024.0  # type: ignore[assignment]
        return f"{num_bytes:.2f} PB"
