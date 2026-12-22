"""Memory telemetry collector using psutil.

Collects virtual memory and swap memory statistics including total,
available, used, percent, and swap usage. Calculates a memory pressure
indicator to identify when the system is under memory stress.
"""

import logging
from datetime import datetime, timezone
from typing import Any, Dict, Optional

import psutil

logger = logging.getLogger(__name__)

# Memory pressure thresholds
_PRESSURE_LOW = 60.0       # Below this: low pressure
_PRESSURE_MEDIUM = 80.0    # Below this: medium pressure
_PRESSURE_HIGH = 90.0      # Below this: high pressure
                            # Above this: critical pressure


class MemoryCollector:
    """Collects memory performance metrics from the operating system.

    Tracks virtual memory usage, swap utilization, and calculates a
    memory pressure indicator based on configurable thresholds. Supports
    delta calculations between samples for rate-of-change analysis.
    """

    def __init__(self) -> None:
        """Initialize the memory collector."""
        self._previous_swap_used: Optional[int] = None
        self._previous_timestamp: Optional[datetime] = None

    def collect(self) -> Dict[str, Any]:
        """Collect a full snapshot of memory metrics.

        Returns:
            Dictionary containing:
                - timestamp: ISO 8601 timestamp
                - virtual_total_bytes: total physical RAM in bytes
                - virtual_available_bytes: available RAM in bytes
                - virtual_used_bytes: used RAM in bytes
                - virtual_percent: RAM usage percentage
                - virtual_free_bytes: free RAM in bytes
                - swap_total_bytes: total swap space in bytes
                - swap_used_bytes: used swap in bytes
                - swap_free_bytes: free swap in bytes
                - swap_percent: swap usage percentage
                - swap_sin_bytes: cumulative bytes swapped in from disk
                - swap_sout_bytes: cumulative bytes swapped out to disk
                - memory_pressure: categorical pressure level
                - memory_pressure_score: numeric pressure score (0-100)
                - swap_delta_bytes: change in swap usage since last sample
        """
        now = datetime.now(timezone.utc)
        metrics: Dict[str, Any] = {
            "timestamp": now.isoformat(),
        }

        # --- Virtual Memory ---
        try:
            vm = psutil.virtual_memory()
            metrics["virtual_total_bytes"] = vm.total
            metrics["virtual_available_bytes"] = vm.available
            metrics["virtual_used_bytes"] = vm.used
            metrics["virtual_percent"] = vm.percent
            metrics["virtual_free_bytes"] = getattr(vm, "free", 0)
        except Exception as exc:
            logger.warning("Failed to read virtual memory: %s", exc)
            metrics["virtual_total_bytes"] = None
            metrics["virtual_available_bytes"] = None
            metrics["virtual_used_bytes"] = None
            metrics["virtual_percent"] = None
            metrics["virtual_free_bytes"] = None

        # --- Swap Memory ---
        try:
            swap = psutil.swap_memory()
            metrics["swap_total_bytes"] = swap.total
            metrics["swap_used_bytes"] = swap.used
            metrics["swap_free_bytes"] = swap.free
            metrics["swap_percent"] = swap.percent
            metrics["swap_sin_bytes"] = getattr(swap, "sin", 0)
            metrics["swap_sout_bytes"] = getattr(swap, "sout", 0)

            # Calculate swap delta
            if self._previous_swap_used is not None:
                metrics["swap_delta_bytes"] = (
                    swap.used - self._previous_swap_used
                )
            else:
                metrics["swap_delta_bytes"] = 0

            self._previous_swap_used = swap.used
        except Exception as exc:
            logger.warning("Failed to read swap memory: %s", exc)
            metrics["swap_total_bytes"] = None
            metrics["swap_used_bytes"] = None
            metrics["swap_free_bytes"] = None
            metrics["swap_percent"] = None
            metrics["swap_sin_bytes"] = None
            metrics["swap_sout_bytes"] = None
            metrics["swap_delta_bytes"] = None

        # --- Memory Pressure ---
        pressure = self._calculate_pressure(
            metrics.get("virtual_percent"),
            metrics.get("swap_percent"),
        )
        metrics["memory_pressure"] = pressure["level"]
        metrics["memory_pressure_score"] = pressure["score"]

        self._previous_timestamp = now
        return metrics

    @staticmethod
    def _calculate_pressure(
        virtual_percent: Optional[float],
        swap_percent: Optional[float],
    ) -> Dict[str, Any]:
        """Calculate memory pressure indicator.

        Combines virtual memory usage and swap usage into a single
        pressure score. Virtual memory accounts for 70% of the score
        and swap for 30%.

        Args:
            virtual_percent: Virtual memory usage percentage (0-100).
            swap_percent: Swap memory usage percentage (0-100).

        Returns:
            Dictionary with:
                - level: categorical string (low, medium, high, critical)
                - score: numeric score (0-100, higher = more pressure)
        """
        if virtual_percent is None:
            return {"level": "unknown", "score": 0.0}

        vm_weight = 0.70
        swap_weight = 0.30
        swap_pct = swap_percent if swap_percent is not None else 0.0

        score = round(
            (virtual_percent * vm_weight) + (swap_pct * swap_weight), 2
        )

        if score < _PRESSURE_LOW:
            level = "low"
        elif score < _PRESSURE_MEDIUM:
            level = "medium"
        elif score < _PRESSURE_HIGH:
            level = "high"
        else:
            level = "critical"

        return {"level": level, "score": score}

    @staticmethod
    def bytes_to_human(num_bytes: Optional[int]) -> str:
        """Convert byte count to human-readable string.

        Args:
            num_bytes: Number of bytes.

        Returns:
            Human-readable string (e.g., '8.00 GB').
        """
        if num_bytes is None:
            return "N/A"
        for unit in ("B", "KB", "MB", "GB", "TB"):
            if abs(num_bytes) < 1024.0:
                return f"{num_bytes:.2f} {unit}"
            num_bytes /= 1024.0  # type: ignore[assignment]
        return f"{num_bytes:.2f} PB"
