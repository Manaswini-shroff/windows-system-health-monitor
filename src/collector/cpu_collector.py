"""CPU telemetry collector using psutil.

Collects per-core CPU usage, frequency, context switches, interrupts,
and system/user time breakdowns. All values are returned as structured
dictionaries with ISO 8601 timestamps for time-series storage.
"""

import logging
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

import psutil

logger = logging.getLogger(__name__)


class CPUCollector:
    """Collects CPU performance metrics from the operating system.

    Gathers per-core utilization, frequency scaling data, context switch
    counts, and interrupt counts. Designed to be called at regular intervals
    by the monitoring agent.
    """

    def __init__(self, per_cpu: bool = True, interval: float = 1.0) -> None:
        """Initialize the CPU collector.

        Args:
            per_cpu: If True, collect per-core CPU percentages.
            interval: Sampling interval in seconds for cpu_percent measurement.
                      A non-zero interval is needed for the first call to
                      return meaningful values (psutil requirement).
        """
        self._per_cpu = per_cpu
        self._interval = interval
        self._previous_ctx_switches: Optional[int] = None
        self._previous_interrupts: Optional[int] = None
        self._previous_timestamp: Optional[datetime] = None

    def collect(self) -> Dict[str, Any]:
        """Collect a full snapshot of CPU metrics.

        Returns:
            Dictionary containing:
                - timestamp: ISO 8601 timestamp of the collection
                - cpu_percent_overall: aggregate CPU usage (0-100)
                - cpu_percent_per_core: list of per-core usage values
                - cpu_freq_current_mhz: current frequency in MHz
                - cpu_freq_min_mhz: minimum frequency in MHz
                - cpu_freq_max_mhz: maximum frequency in MHz
                - cpu_count_logical: number of logical processors
                - cpu_count_physical: number of physical cores
                - context_switches: total context switches since boot
                - context_switches_delta: context switches since last sample
                - interrupts: total interrupts since boot
                - interrupts_delta: interrupts since last sample
                - cpu_times_user: seconds spent in user mode
                - cpu_times_system: seconds spent in kernel mode
                - cpu_times_idle: seconds spent idle
                - load_avg_1m: 1-minute load average (None on Windows)
        """
        now = datetime.now(timezone.utc)
        metrics: Dict[str, Any] = {
            "timestamp": now.isoformat(),
        }

        # --- CPU Utilization ---
        try:
            metrics["cpu_percent_overall"] = psutil.cpu_percent(
                interval=self._interval
            )
            if self._per_cpu:
                metrics["cpu_percent_per_core"] = psutil.cpu_percent(
                    interval=0, percpu=True
                )
            else:
                metrics["cpu_percent_per_core"] = []
        except Exception as exc:
            logger.warning("Failed to read CPU percent: %s", exc)
            metrics["cpu_percent_overall"] = None
            metrics["cpu_percent_per_core"] = []

        # --- CPU Frequency ---
        try:
            freq = psutil.cpu_freq()
            if freq is not None:
                metrics["cpu_freq_current_mhz"] = round(freq.current, 2)
                metrics["cpu_freq_min_mhz"] = round(freq.min, 2)
                metrics["cpu_freq_max_mhz"] = round(freq.max, 2)
            else:
                metrics["cpu_freq_current_mhz"] = None
                metrics["cpu_freq_min_mhz"] = None
                metrics["cpu_freq_max_mhz"] = None
        except Exception as exc:
            logger.warning("Failed to read CPU frequency: %s", exc)
            metrics["cpu_freq_current_mhz"] = None
            metrics["cpu_freq_min_mhz"] = None
            metrics["cpu_freq_max_mhz"] = None

        # --- Core Counts ---
        metrics["cpu_count_logical"] = psutil.cpu_count(logical=True)
        metrics["cpu_count_physical"] = psutil.cpu_count(logical=False)

        # --- Context Switches & Interrupts ---
        try:
            stats = psutil.cpu_stats()
            metrics["context_switches"] = stats.ctx_switches
            metrics["interrupts"] = stats.interrupts

            # Calculate deltas from previous sample
            if self._previous_ctx_switches is not None:
                metrics["context_switches_delta"] = (
                    stats.ctx_switches - self._previous_ctx_switches
                )
            else:
                metrics["context_switches_delta"] = 0

            if self._previous_interrupts is not None:
                metrics["interrupts_delta"] = (
                    stats.interrupts - self._previous_interrupts
                )
            else:
                metrics["interrupts_delta"] = 0

            self._previous_ctx_switches = stats.ctx_switches
            self._previous_interrupts = stats.interrupts
        except Exception as exc:
            logger.warning("Failed to read CPU stats: %s", exc)
            metrics["context_switches"] = None
            metrics["context_switches_delta"] = None
            metrics["interrupts"] = None
            metrics["interrupts_delta"] = None

        # --- CPU Times ---
        try:
            times = psutil.cpu_times()
            metrics["cpu_times_user"] = round(times.user, 2)
            metrics["cpu_times_system"] = round(times.system, 2)
            metrics["cpu_times_idle"] = round(times.idle, 2)
        except Exception as exc:
            logger.warning("Failed to read CPU times: %s", exc)
            metrics["cpu_times_user"] = None
            metrics["cpu_times_system"] = None
            metrics["cpu_times_idle"] = None

        # --- Load Average (not available on Windows) ---
        try:
            load = psutil.getloadavg()
            metrics["load_avg_1m"] = round(load[0], 2)
        except (AttributeError, OSError):
            metrics["load_avg_1m"] = None

        self._previous_timestamp = now
        return metrics

    def get_per_core_summary(self) -> List[Dict[str, Any]]:
        """Return a per-core summary with frequency info if available.

        Returns:
            List of dicts, one per logical core, each containing:
                - core_id: zero-based core index
                - usage_percent: current usage of that core
                - freq_mhz: current frequency (if per-core freq is available)
        """
        summary: List[Dict[str, Any]] = []
        try:
            percentages = psutil.cpu_percent(interval=0, percpu=True)
            per_core_freq = psutil.cpu_freq(percpu=True)
        except Exception as exc:
            logger.warning("Failed to build per-core summary: %s", exc)
            return summary

        for idx, pct in enumerate(percentages):
            entry: Dict[str, Any] = {
                "core_id": idx,
                "usage_percent": pct,
            }
            if per_core_freq and idx < len(per_core_freq):
                entry["freq_mhz"] = round(per_core_freq[idx].current, 2)
            else:
                entry["freq_mhz"] = None
            summary.append(entry)

        return summary
