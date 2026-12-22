"""Thermal telemetry collector with psutil and WMI fallback.

Collects temperature sensor data from the operating system. On Linux,
psutil.sensors_temperatures() is used directly. On Windows, where psutil
often cannot read thermal data, a WMI fallback queries the
MSAcpi_ThermalZoneTemperature class.

Also detects thermal throttling when CPU temperature exceeds a
configurable threshold.
"""

import logging
import sys
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

import psutil

logger = logging.getLogger(__name__)

# Default thermal throttling threshold in degrees Celsius
_DEFAULT_THROTTLE_THRESHOLD_C = 90.0


class ThermalCollector:
    """Collects thermal sensor data and detects throttling conditions.

    Attempts to read temperature sensors via psutil first. On Windows,
    falls back to WMI if psutil sensors are unavailable. Tracks maximum
    observed temperature and flags thermal throttling.
    """

    def __init__(
        self, throttle_threshold_c: float = _DEFAULT_THROTTLE_THRESHOLD_C
    ) -> None:
        """Initialize the thermal collector.

        Args:
            throttle_threshold_c: Temperature in Celsius above which
                                  thermal throttling is flagged.
        """
        self._throttle_threshold = throttle_threshold_c
        self._wmi_available: Optional[bool] = None
        self._max_temp_observed: float = 0.0

    def collect(self) -> Dict[str, Any]:
        """Collect a full snapshot of thermal metrics.

        Returns:
            Dictionary containing:
                - timestamp: ISO 8601 timestamp
                - sensors: list of sensor readings (name, label, current,
                  high, critical temperatures)
                - cpu_temp_c: primary CPU temperature in Celsius
                - max_temp_c: maximum temperature across all sensors
                - throttle_threshold_c: configured throttle threshold
                - is_throttling: True if any sensor exceeds threshold
                - source: data source ('psutil', 'wmi', or 'unavailable')
        """
        now = datetime.now(timezone.utc)
        metrics: Dict[str, Any] = {
            "timestamp": now.isoformat(),
            "throttle_threshold_c": self._throttle_threshold,
        }

        sensors = self._read_psutil_sensors()
        source = "psutil"

        if not sensors and sys.platform == "win32":
            sensors = self._read_wmi_sensors()
            source = "wmi" if sensors else "unavailable"
        elif not sensors:
            source = "unavailable"

        metrics["sensors"] = sensors
        metrics["source"] = source

        # Determine primary CPU temperature and max across all sensors
        cpu_temp = self._extract_cpu_temp(sensors)
        max_temp = self._find_max_temp(sensors)

        metrics["cpu_temp_c"] = cpu_temp
        metrics["max_temp_c"] = max_temp

        if max_temp is not None and max_temp > self._max_temp_observed:
            self._max_temp_observed = max_temp

        # Throttling detection
        metrics["is_throttling"] = (
            max_temp is not None and max_temp >= self._throttle_threshold
        )

        return metrics

    def _read_psutil_sensors(self) -> List[Dict[str, Any]]:
        """Attempt to read temperature sensors via psutil.

        Returns:
            List of sensor reading dicts, empty if unavailable.
        """
        sensors: List[Dict[str, Any]] = []
        try:
            temps = psutil.sensors_temperatures()
            if not temps:
                return sensors
            for name, entries in temps.items():
                for entry in entries:
                    sensors.append({
                        "name": name,
                        "label": entry.label or name,
                        "current_c": entry.current,
                        "high_c": entry.high,
                        "critical_c": entry.critical,
                    })
        except AttributeError:
            logger.debug("psutil.sensors_temperatures() not available")
        except Exception as exc:
            logger.warning("Error reading psutil sensors: %s", exc)

        return sensors

    def _read_wmi_sensors(self) -> List[Dict[str, Any]]:
        """Attempt to read temperature sensors via WMI on Windows.

        Queries MSAcpi_ThermalZoneTemperature for thermal zone data.
        Temperature values from WMI are in tenths of Kelvin and are
        converted to Celsius.

        Returns:
            List of sensor reading dicts, empty if WMI is unavailable.
        """
        if self._wmi_available is False:
            return []

        sensors: List[Dict[str, Any]] = []
        try:
            import wmi  # type: ignore[import-untyped]
            w = wmi.WMI(namespace="root\\wmi")
            thermal_zones = w.MSAcpi_ThermalZoneTemperature()

            for zone in thermal_zones:
                # WMI returns temperature in tenths of Kelvin
                temp_kelvin = zone.CurrentTemperature / 10.0
                temp_celsius = round(temp_kelvin - 273.15, 2)
                sensors.append({
                    "name": "acpi_thermal_zone",
                    "label": getattr(zone, "InstanceName", "ThermalZone"),
                    "current_c": temp_celsius,
                    "high_c": None,
                    "critical_c": None,
                })

            self._wmi_available = True
        except ImportError:
            logger.info("wmi module not installed; thermal data unavailable")
            self._wmi_available = False
        except Exception as exc:
            logger.debug("WMI thermal query failed: %s", exc)
            self._wmi_available = False

        return sensors

    @staticmethod
    def _extract_cpu_temp(sensors: List[Dict[str, Any]]) -> Optional[float]:
        """Extract the primary CPU temperature from sensor readings.

        Looks for sensors with 'cpu' or 'core' in the name/label.
        Falls back to the first available sensor.

        Args:
            sensors: List of sensor reading dicts.

        Returns:
            CPU temperature in Celsius, or None if no sensors.
        """
        if not sensors:
            return None

        # Prefer sensors labeled as CPU or Core
        for sensor in sensors:
            label_lower = (sensor.get("label") or "").lower()
            name_lower = (sensor.get("name") or "").lower()
            if "cpu" in label_lower or "core" in name_lower or "cpu" in name_lower:
                return sensor["current_c"]

        # Fallback to first available sensor
        return sensors[0]["current_c"]

    @staticmethod
    def _find_max_temp(sensors: List[Dict[str, Any]]) -> Optional[float]:
        """Find the maximum temperature across all sensors.

        Args:
            sensors: List of sensor reading dicts.

        Returns:
            Maximum temperature in Celsius, or None if no sensors.
        """
        if not sensors:
            return None

        temps = [
            s["current_c"] for s in sensors
            if s.get("current_c") is not None
        ]
        return max(temps) if temps else None

    @property
    def max_temp_observed(self) -> float:
        """Return the highest temperature observed across all samples."""
        return self._max_temp_observed
