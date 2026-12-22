"""Static system information collector.

Gathers one-time system identification data: OS version, CPU model,
architecture, hostname, boot time, and hardware configuration. This
snapshot is used for telemetry correlation and device identification.
"""

import logging
import platform
import sys
from datetime import datetime, timezone
from typing import Any, Dict, Optional

import psutil

logger = logging.getLogger(__name__)


class SystemInfoCollector:
    """Collects static system identification and configuration data.

    This collector is intended to be called once at agent startup to
    capture a system fingerprint. The data rarely changes during a
    monitoring session.
    """

    def __init__(self) -> None:
        """Initialize the system info collector."""
        self._cached_info: Optional[Dict[str, Any]] = None

    def collect(self, force_refresh: bool = False) -> Dict[str, Any]:
        """Collect static system information.

        Results are cached after the first call. Use force_refresh=True
        to re-collect.

        Args:
            force_refresh: If True, re-collect even if cached.

        Returns:
            Dictionary containing:
                - timestamp: ISO 8601 timestamp of collection
                - hostname: machine hostname
                - os_name: operating system name (e.g., 'Windows')
                - os_version: OS version string
                - os_release: OS release identifier
                - os_build: OS build number (Windows-specific)
                - architecture: CPU architecture (e.g., 'AMD64')
                - processor: CPU model string
                - python_version: Python interpreter version
                - cpu_count_logical: number of logical CPUs
                - cpu_count_physical: number of physical CPU cores
                - total_memory_bytes: total installed RAM
                - total_memory_human: human-readable RAM string
                - boot_time: system boot timestamp (ISO 8601)
                - uptime_seconds: seconds since last boot
                - platform_info: full platform string
                - bios_version: BIOS/UEFI version (Windows WMI, if available)
        """
        if self._cached_info is not None and not force_refresh:
            return self._cached_info

        now = datetime.now(timezone.utc)
        info: Dict[str, Any] = {
            "timestamp": now.isoformat(),
        }

        # --- Platform Identification ---
        info["hostname"] = platform.node()
        info["os_name"] = platform.system()
        info["os_version"] = platform.version()
        info["os_release"] = platform.release()
        info["architecture"] = platform.machine()
        info["processor"] = platform.processor()
        info["python_version"] = platform.python_version()
        info["platform_info"] = platform.platform()

        # Windows build number
        if sys.platform == "win32":
            try:
                win_ver = sys.getwindowsversion()
                info["os_build"] = win_ver.build
            except AttributeError:
                info["os_build"] = None
        else:
            info["os_build"] = None

        # --- Hardware ---
        info["cpu_count_logical"] = psutil.cpu_count(logical=True)
        info["cpu_count_physical"] = psutil.cpu_count(logical=False)

        try:
            mem = psutil.virtual_memory()
            info["total_memory_bytes"] = mem.total
            info["total_memory_human"] = self._bytes_to_human(mem.total)
        except Exception as exc:
            logger.warning("Failed to read total memory: %s", exc)
            info["total_memory_bytes"] = None
            info["total_memory_human"] = "N/A"

        # --- Boot Time & Uptime ---
        try:
            boot_ts = psutil.boot_time()
            boot_dt = datetime.fromtimestamp(boot_ts, tz=timezone.utc)
            info["boot_time"] = boot_dt.isoformat()
            info["uptime_seconds"] = round(
                (now - boot_dt).total_seconds(), 0
            )
        except Exception as exc:
            logger.warning("Failed to read boot time: %s", exc)
            info["boot_time"] = None
            info["uptime_seconds"] = None

        # --- BIOS Version (Windows only) ---
        info["bios_version"] = self._get_bios_version()

        self._cached_info = info
        return info

    @staticmethod
    def _get_bios_version() -> Optional[str]:
        """Attempt to retrieve BIOS version via WMI on Windows.

        Returns:
            BIOS version string, or None if unavailable.
        """
        if sys.platform != "win32":
            return None

        try:
            import wmi  # type: ignore[import-untyped]
            w = wmi.WMI()
            for bios in w.Win32_BIOS():
                return bios.SMBIOSBIOSVersion
        except ImportError:
            logger.debug("wmi module not installed; BIOS version unavailable")
        except Exception as exc:
            logger.debug("WMI BIOS query failed: %s", exc)

        return None

    @staticmethod
    def _bytes_to_human(num_bytes: int) -> str:
        """Convert byte count to human-readable string.

        Args:
            num_bytes: Number of bytes.

        Returns:
            Human-readable string (e.g., '16.00 GB').
        """
        value = float(num_bytes)
        for unit in ("B", "KB", "MB", "GB", "TB"):
            if abs(value) < 1024.0:
                return f"{value:.2f} {unit}"
            value /= 1024.0
        return f"{value:.2f} PB"
