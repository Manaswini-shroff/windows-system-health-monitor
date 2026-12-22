"""Battery telemetry collector using psutil.

Collects battery charge percentage, power source status, estimated time
remaining, and calculates discharge rate between successive samples.
Handles systems without a battery gracefully.
"""

import logging
import time
from datetime import datetime, timezone
from typing import Any, Dict, Optional

import psutil

logger = logging.getLogger(__name__)

# psutil constant for unknown seconds-left value
_POWER_TIME_UNKNOWN = psutil.POWER_TIME_UNKNOWN if hasattr(
    psutil, "POWER_TIME_UNKNOWN"
) else -1
_POWER_TIME_UNLIMITED = psutil.POWER_TIME_UNLIMITED if hasattr(
    psutil, "POWER_TIME_UNLIMITED"
) else -2


class BatteryCollector:
    """Collects battery health and power source metrics.

    Tracks charge level, plugged-in status, estimated time remaining,
    and computes discharge rates between samples for drain analysis.
    Returns None-valued fields on desktop systems without a battery.
    """

    def __init__(self) -> None:
        """Initialize the battery collector."""
        self._prev_percent: Optional[float] = None
        self._prev_time: Optional[float] = None

    def collect(self) -> Dict[str, Any]:
        """Collect a full snapshot of battery metrics.

        Returns:
            Dictionary containing:
                - timestamp: ISO 8601 timestamp
                - has_battery: True if a battery is detected
                - percent: charge level (0-100)
                - power_plugged: True if on AC power
                - secs_left: estimated seconds of battery remaining
                - time_left_str: human-readable time remaining string
                - discharge_rate_pct_per_min: rate of discharge in %/min
                - estimated_minutes_remaining: computed from discharge rate
                - power_source: 'AC', 'Battery', or 'Unknown'
        """
        now = datetime.now(timezone.utc)
        current_time = time.monotonic()
        metrics: Dict[str, Any] = {
            "timestamp": now.isoformat(),
        }

        try:
            battery = psutil.sensors_battery()
        except Exception as exc:
            logger.warning("Failed to read battery info: %s", exc)
            battery = None

        if battery is None:
            metrics["has_battery"] = False
            metrics["percent"] = None
            metrics["power_plugged"] = None
            metrics["secs_left"] = None
            metrics["time_left_str"] = "N/A"
            metrics["discharge_rate_pct_per_min"] = None
            metrics["estimated_minutes_remaining"] = None
            metrics["power_source"] = "Unknown"
            return metrics

        metrics["has_battery"] = True
        metrics["percent"] = battery.percent
        metrics["power_plugged"] = battery.power_plugged

        # --- Time remaining ---
        secs_left = battery.secsleft
        if secs_left == _POWER_TIME_UNKNOWN:
            metrics["secs_left"] = None
            metrics["time_left_str"] = "Calculating..."
        elif secs_left == _POWER_TIME_UNLIMITED:
            metrics["secs_left"] = None
            metrics["time_left_str"] = "Charging / Full"
        else:
            metrics["secs_left"] = secs_left
            metrics["time_left_str"] = self._format_seconds(secs_left)

        # --- Power source ---
        if battery.power_plugged is True:
            metrics["power_source"] = "AC"
        elif battery.power_plugged is False:
            metrics["power_source"] = "Battery"
        else:
            metrics["power_source"] = "Unknown"

        # --- Discharge rate ---
        discharge_rate = self._compute_discharge_rate(
            battery.percent, current_time
        )
        metrics["discharge_rate_pct_per_min"] = discharge_rate

        # Estimate remaining time from discharge rate
        if (
            discharge_rate is not None
            and discharge_rate > 0
            and not battery.power_plugged
        ):
            estimated_min = round(battery.percent / discharge_rate, 1)
            metrics["estimated_minutes_remaining"] = estimated_min
        else:
            metrics["estimated_minutes_remaining"] = None

        self._prev_percent = battery.percent
        self._prev_time = current_time

        return metrics

    def _compute_discharge_rate(
        self, current_percent: float, current_time: float
    ) -> Optional[float]:
        """Compute the battery discharge rate in percent per minute.

        Args:
            current_percent: Current battery charge percentage.
            current_time: Current monotonic timestamp.

        Returns:
            Discharge rate in %/min, or None if not computable.
            Positive values indicate discharging; negative means charging.
        """
        if self._prev_percent is None or self._prev_time is None:
            return None

        elapsed_sec = current_time - self._prev_time
        if elapsed_sec <= 0:
            return None

        elapsed_min = elapsed_sec / 60.0
        delta_percent = self._prev_percent - current_percent
        rate = round(delta_percent / elapsed_min, 4)

        return rate

    @staticmethod
    def _format_seconds(seconds: int) -> str:
        """Format seconds into HH:MM:SS string.

        Args:
            seconds: Number of seconds.

        Returns:
            Formatted time string.
        """
        if seconds < 0:
            return "Unknown"
        hours = seconds // 3600
        minutes = (seconds % 3600) // 60
        secs = seconds % 60
        return f"{hours:02d}:{minutes:02d}:{secs:02d}"
