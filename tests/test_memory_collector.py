"""Tests for the Memory telemetry collector."""

from collections import namedtuple
from unittest.mock import patch

import pytest

from src.collector.memory_collector import MemoryCollector


# Named tuples mimicking psutil return types
_VirtualMemory = namedtuple(
    "svmem", ["total", "available", "percent", "used", "free"]
)
_SwapMemory = namedtuple(
    "sswap", ["total", "used", "free", "percent", "sin", "sout"]
)


class TestMemoryCollector:
    """Tests for MemoryCollector."""

    @patch("src.collector.memory_collector.psutil")
    def test_collect_returns_expected_structure(self, mock_psutil):
        """Verify that collect() returns all expected keys."""
        mock_psutil.virtual_memory.return_value = _VirtualMemory(
            total=17179869184,         # 16 GB
            available=8589934592,      # 8 GB
            percent=50.0,
            used=8589934592,           # 8 GB
            free=4294967296,           # 4 GB
        )
        mock_psutil.swap_memory.return_value = _SwapMemory(
            total=8589934592,          # 8 GB
            used=1073741824,           # 1 GB
            free=7516192768,           # ~7 GB
            percent=12.5,
            sin=0,
            sout=0,
        )

        collector = MemoryCollector()
        result = collector.collect()

        assert "timestamp" in result
        assert result["virtual_total_bytes"] == 17179869184
        assert result["virtual_available_bytes"] == 8589934592
        assert result["virtual_used_bytes"] == 8589934592
        assert result["virtual_percent"] == 50.0
        assert result["swap_total_bytes"] == 8589934592
        assert result["swap_used_bytes"] == 1073741824
        assert result["swap_percent"] == 12.5
        assert result["memory_pressure"] == "low"

    @patch("src.collector.memory_collector.psutil")
    def test_memory_pressure_low(self, mock_psutil):
        """Verify low pressure when memory usage is under 60%."""
        mock_psutil.virtual_memory.return_value = _VirtualMemory(
            total=16000000000, available=10000000000,
            percent=37.5, used=6000000000, free=5000000000,
        )
        mock_psutil.swap_memory.return_value = _SwapMemory(
            total=8000000000, used=0, free=8000000000,
            percent=0.0, sin=0, sout=0,
        )

        collector = MemoryCollector()
        result = collector.collect()

        assert result["memory_pressure"] == "low"
        # 37.5 * 0.70 + 0.0 * 0.30 = 26.25
        assert result["memory_pressure_score"] == 26.25

    @patch("src.collector.memory_collector.psutil")
    def test_memory_pressure_critical(self, mock_psutil):
        """Verify critical pressure when memory usage is very high."""
        mock_psutil.virtual_memory.return_value = _VirtualMemory(
            total=16000000000, available=800000000,
            percent=95.0, used=15200000000, free=400000000,
        )
        mock_psutil.swap_memory.return_value = _SwapMemory(
            total=8000000000, used=6400000000, free=1600000000,
            percent=80.0, sin=1000000, sout=5000000,
        )

        collector = MemoryCollector()
        result = collector.collect()

        assert result["memory_pressure"] == "critical"
        # 95.0 * 0.70 + 80.0 * 0.30 = 66.5 + 24.0 = 90.5
        assert result["memory_pressure_score"] == 90.5

    @patch("src.collector.memory_collector.psutil")
    def test_swap_delta_calculation(self, mock_psutil):
        """Verify swap usage delta between successive calls."""
        mock_psutil.virtual_memory.return_value = _VirtualMemory(
            total=16000000000, available=8000000000,
            percent=50.0, used=8000000000, free=4000000000,
        )
        mock_psutil.swap_memory.side_effect = [
            _SwapMemory(
                total=8000000000, used=1000000000, free=7000000000,
                percent=12.5, sin=0, sout=0,
            ),
            _SwapMemory(
                total=8000000000, used=1500000000, free=6500000000,
                percent=18.75, sin=100000, sout=200000,
            ),
        ]

        collector = MemoryCollector()

        result1 = collector.collect()
        assert result1["swap_delta_bytes"] == 0  # No previous sample

        result2 = collector.collect()
        assert result2["swap_delta_bytes"] == 500000000  # 1.5G - 1.0G

    @patch("src.collector.memory_collector.psutil")
    def test_handles_virtual_memory_exception(self, mock_psutil):
        """Verify graceful handling when virtual_memory fails."""
        mock_psutil.virtual_memory.side_effect = RuntimeError("access denied")
        mock_psutil.swap_memory.return_value = _SwapMemory(
            total=8000000000, used=0, free=8000000000,
            percent=0.0, sin=0, sout=0,
        )

        collector = MemoryCollector()
        result = collector.collect()

        assert result["virtual_total_bytes"] is None
        assert result["virtual_percent"] is None
        assert result["memory_pressure"] == "unknown"

    def test_bytes_to_human(self):
        """Verify byte conversion to human-readable strings."""
        assert MemoryCollector.bytes_to_human(0) == "0.00 B"
        assert MemoryCollector.bytes_to_human(1024) == "1.00 KB"
        assert MemoryCollector.bytes_to_human(1073741824) == "1.00 GB"
        assert MemoryCollector.bytes_to_human(17179869184) == "16.00 GB"
        assert MemoryCollector.bytes_to_human(None) == "N/A"

    def test_pressure_calculation_static(self):
        """Test the static pressure calculation method directly."""
        result = MemoryCollector._calculate_pressure(50.0, 10.0)
        # 50*0.7 + 10*0.3 = 38.0
        assert result["level"] == "low"
        assert result["score"] == 38.0

        result = MemoryCollector._calculate_pressure(85.0, 70.0)
        # 85*0.7 + 70*0.3 = 59.5 + 21 = 80.5
        assert result["level"] == "high"
        assert result["score"] == 80.5

        result = MemoryCollector._calculate_pressure(None, None)
        assert result["level"] == "unknown"
