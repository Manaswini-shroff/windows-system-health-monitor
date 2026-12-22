"""Tests for the CPU telemetry collector."""

from collections import namedtuple
from unittest.mock import MagicMock, patch

import pytest

from src.collector.cpu_collector import CPUCollector


# Named tuples mimicking psutil return types
_CpuFreq = namedtuple("scpufreq", ["current", "min", "max"])
_CpuStats = namedtuple("scpustats", ["ctx_switches", "interrupts", "soft_interrupts", "syscalls"])
_CpuTimes = namedtuple("scputimes", ["user", "system", "idle"])


class TestCPUCollector:
    """Tests for CPUCollector.collect()."""

    @patch("src.collector.cpu_collector.psutil")
    def test_collect_returns_expected_structure(self, mock_psutil):
        """Verify that collect() returns all expected keys."""
        mock_psutil.cpu_percent.side_effect = [45.2, [30.0, 60.0, 50.0, 40.0]]
        mock_psutil.cpu_freq.return_value = _CpuFreq(current=3200.0, min=800.0, max=4500.0)
        mock_psutil.cpu_count.side_effect = [8, 4]
        mock_psutil.cpu_stats.return_value = _CpuStats(
            ctx_switches=1000000, interrupts=500000,
            soft_interrupts=200000, syscalls=300000
        )
        mock_psutil.cpu_times.return_value = _CpuTimes(user=12345.67, system=5678.90, idle=98765.43)
        mock_psutil.getloadavg.side_effect = AttributeError("Not available on Windows")

        collector = CPUCollector(interval=0)
        result = collector.collect()

        assert "timestamp" in result
        assert result["cpu_percent_overall"] == 45.2
        assert result["cpu_percent_per_core"] == [30.0, 60.0, 50.0, 40.0]
        assert result["cpu_freq_current_mhz"] == 3200.0
        assert result["cpu_freq_min_mhz"] == 800.0
        assert result["cpu_freq_max_mhz"] == 4500.0
        assert result["cpu_count_logical"] == 8
        assert result["cpu_count_physical"] == 4
        assert result["context_switches"] == 1000000
        assert result["interrupts"] == 500000
        assert result["cpu_times_user"] == 12345.67
        assert result["cpu_times_system"] == 5678.90
        assert result["cpu_times_idle"] == 98765.43
        assert result["load_avg_1m"] is None  # Not available on Windows

    @patch("src.collector.cpu_collector.psutil")
    def test_collect_handles_unavailable_frequency(self, mock_psutil):
        """Verify graceful handling when cpu_freq returns None."""
        mock_psutil.cpu_percent.side_effect = [25.0, [25.0]]
        mock_psutil.cpu_freq.return_value = None
        mock_psutil.cpu_count.side_effect = [4, 2]
        mock_psutil.cpu_stats.return_value = _CpuStats(
            ctx_switches=100, interrupts=50,
            soft_interrupts=20, syscalls=30
        )
        mock_psutil.cpu_times.return_value = _CpuTimes(user=100.0, system=50.0, idle=500.0)
        mock_psutil.getloadavg.side_effect = AttributeError

        collector = CPUCollector(interval=0)
        result = collector.collect()

        assert result["cpu_freq_current_mhz"] is None
        assert result["cpu_freq_min_mhz"] is None
        assert result["cpu_freq_max_mhz"] is None

    @patch("src.collector.cpu_collector.psutil")
    def test_collect_handles_cpu_percent_exception(self, mock_psutil):
        """Verify graceful handling when cpu_percent raises an exception."""
        mock_psutil.cpu_percent.side_effect = RuntimeError("sensor failure")
        mock_psutil.cpu_freq.return_value = _CpuFreq(current=3000.0, min=800.0, max=4000.0)
        mock_psutil.cpu_count.side_effect = [4, 2]
        mock_psutil.cpu_stats.return_value = _CpuStats(
            ctx_switches=100, interrupts=50,
            soft_interrupts=20, syscalls=30
        )
        mock_psutil.cpu_times.return_value = _CpuTimes(user=100.0, system=50.0, idle=500.0)
        mock_psutil.getloadavg.side_effect = AttributeError

        collector = CPUCollector(interval=0)
        result = collector.collect()

        assert result["cpu_percent_overall"] is None
        assert result["cpu_percent_per_core"] == []

    @patch("src.collector.cpu_collector.psutil")
    def test_context_switch_delta_calculation(self, mock_psutil):
        """Verify context switch deltas between successive calls."""
        mock_psutil.cpu_percent.side_effect = [10.0, [], 20.0, []]
        mock_psutil.cpu_freq.return_value = _CpuFreq(current=3000.0, min=800.0, max=4000.0)
        mock_psutil.cpu_count.side_effect = [4, 2, 4, 2]
        mock_psutil.cpu_stats.side_effect = [
            _CpuStats(ctx_switches=1000, interrupts=500, soft_interrupts=200, syscalls=300),
            _CpuStats(ctx_switches=1500, interrupts=700, soft_interrupts=300, syscalls=400),
        ]
        mock_psutil.cpu_times.return_value = _CpuTimes(user=100.0, system=50.0, idle=500.0)
        mock_psutil.getloadavg.side_effect = AttributeError

        collector = CPUCollector(interval=0)

        # First call: delta should be 0 (no previous sample)
        result1 = collector.collect()
        assert result1["context_switches_delta"] == 0
        assert result1["interrupts_delta"] == 0

        # Second call: delta should reflect the difference
        result2 = collector.collect()
        assert result2["context_switches_delta"] == 500
        assert result2["interrupts_delta"] == 200

    @patch("src.collector.cpu_collector.psutil")
    def test_no_per_cpu_mode(self, mock_psutil):
        """Verify per_cpu=False returns empty per_core list."""
        mock_psutil.cpu_percent.return_value = 33.3
        mock_psutil.cpu_freq.return_value = _CpuFreq(current=2500.0, min=800.0, max=3600.0)
        mock_psutil.cpu_count.side_effect = [4, 2]
        mock_psutil.cpu_stats.return_value = _CpuStats(
            ctx_switches=100, interrupts=50,
            soft_interrupts=20, syscalls=30
        )
        mock_psutil.cpu_times.return_value = _CpuTimes(user=100.0, system=50.0, idle=500.0)
        mock_psutil.getloadavg.side_effect = AttributeError

        collector = CPUCollector(per_cpu=False, interval=0)
        result = collector.collect()

        assert result["cpu_percent_per_core"] == []
