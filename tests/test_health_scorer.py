"""Tests for the composite health scoring engine."""

import pytest

from src.analyzer.health_scorer import HealthScorer, HealthStatus, HealthReport


class TestHealthySystem:
    """Tests with healthy metric values."""

    def test_all_healthy_values(self):
        """Perfect system should score near 100."""
        scorer = HealthScorer()
        report = scorer.calculate_score(
            cpu_percent=20.0,
            memory_percent=40.0,
            disk_percent=50.0,
            temperature_c=55.0,
            battery_percent=95.0,
        )
        assert report.overall_score >= 90.0
        assert report.overall_status == HealthStatus.HEALTHY

    def test_low_cpu_scores_100(self):
        """CPU below 50% should score 100."""
        scorer = HealthScorer()
        report = scorer.calculate_score(cpu_percent=30.0)
        cpu_comp = next(c for c in report.components if c.name == "CPU")
        assert cpu_comp.score == 100.0

    def test_low_memory_scores_100(self):
        """Memory below 60% should score 100."""
        scorer = HealthScorer()
        report = scorer.calculate_score(memory_percent=45.0)
        mem_comp = next(c for c in report.components if c.name == "Memory")
        assert mem_comp.score == 100.0

    def test_low_temp_scores_100(self):
        """Temperature below 70C should score 100."""
        scorer = HealthScorer()
        report = scorer.calculate_score(temperature_c=55.0)
        thermal_comp = next(c for c in report.components if c.name == "Thermal")
        assert thermal_comp.score == 100.0

    def test_high_battery_scores_100(self):
        """Battery above 80% should score 100."""
        scorer = HealthScorer()
        report = scorer.calculate_score(battery_percent=90.0)
        batt_comp = next(c for c in report.components if c.name == "Battery")
        assert batt_comp.score == 100.0


class TestWarningSystem:
    """Tests with warning-level metric values."""

    def test_moderate_cpu_warning(self):
        """CPU at 70% should produce a middling score."""
        scorer = HealthScorer()
        report = scorer.calculate_score(cpu_percent=70.0)
        cpu_comp = next(c for c in report.components if c.name == "CPU")
        assert 40.0 <= cpu_comp.score <= 60.0
        assert cpu_comp.status == HealthStatus.WARNING

    def test_moderate_memory_warning(self):
        """Memory at 80% should produce a warning score."""
        scorer = HealthScorer()
        report = scorer.calculate_score(memory_percent=80.0)
        mem_comp = next(c for c in report.components if c.name == "Memory")
        assert 30.0 <= mem_comp.score <= 60.0
        assert mem_comp.status == HealthStatus.WARNING

    def test_warm_temperature(self):
        """Temperature at 82.5C should be in warning range."""
        scorer = HealthScorer()
        report = scorer.calculate_score(temperature_c=82.5)
        thermal_comp = next(c for c in report.components if c.name == "Thermal")
        assert 40.0 <= thermal_comp.score <= 60.0
        assert thermal_comp.status == HealthStatus.WARNING


class TestCriticalSystem:
    """Tests with critical metric values."""

    def test_maxed_cpu(self):
        """CPU at 95% should score near 0."""
        scorer = HealthScorer()
        report = scorer.calculate_score(cpu_percent=95.0)
        cpu_comp = next(c for c in report.components if c.name == "CPU")
        assert cpu_comp.score == 0.0
        assert cpu_comp.status == HealthStatus.CRITICAL

    def test_maxed_memory(self):
        """Memory at 98% should score 0."""
        scorer = HealthScorer()
        report = scorer.calculate_score(memory_percent=98.0)
        mem_comp = next(c for c in report.components if c.name == "Memory")
        assert mem_comp.score == 0.0
        assert mem_comp.status == HealthStatus.CRITICAL

    def test_overheating(self):
        """Temperature at 100C should score 0."""
        scorer = HealthScorer()
        report = scorer.calculate_score(temperature_c=100.0)
        thermal_comp = next(c for c in report.components if c.name == "Thermal")
        assert thermal_comp.score == 0.0

    def test_dead_battery(self):
        """Battery at 10% should score near 0."""
        scorer = HealthScorer()
        report = scorer.calculate_score(battery_percent=10.0)
        batt_comp = next(c for c in report.components if c.name == "Battery")
        assert batt_comp.score == 0.0
        assert batt_comp.status == HealthStatus.CRITICAL

    def test_all_critical_values(self):
        """All metrics in critical range should produce low overall score."""
        scorer = HealthScorer()
        report = scorer.calculate_score(
            cpu_percent=95.0,
            memory_percent=98.0,
            disk_percent=98.0,
            temperature_c=100.0,
            battery_percent=5.0,
        )
        assert report.overall_score < 10.0
        assert report.overall_status == HealthStatus.CRITICAL


class TestEdgeCases:
    """Tests for edge cases and None handling."""

    def test_all_none_values(self):
        """All None inputs should still produce a valid report."""
        scorer = HealthScorer()
        report = scorer.calculate_score()
        assert isinstance(report, HealthReport)
        assert report.overall_score == 100.0  # All unknowns default to 100
        assert len(report.components) == 5

    def test_partial_data(self):
        """Some None, some real values should work correctly."""
        scorer = HealthScorer()
        report = scorer.calculate_score(
            cpu_percent=50.0,
            memory_percent=None,
            disk_percent=60.0,
        )
        assert isinstance(report, HealthReport)
        assert len(report.components) == 5

    def test_custom_weights(self):
        """Custom weights should affect the final score."""
        weights = {
            "cpu": 0.80,
            "memory": 0.05,
            "disk": 0.05,
            "thermal": 0.05,
            "battery": 0.05,
        }
        scorer = HealthScorer(weights=weights)
        report = scorer.calculate_score(
            cpu_percent=95.0,  # Critical CPU
            memory_percent=20.0,  # Perfect memory
        )
        # With heavy CPU weight, score should be very low
        assert report.overall_score < 20.0

    def test_report_has_timestamp(self):
        """Report should carry the provided timestamp."""
        scorer = HealthScorer()
        ts = "2025-01-15T12:00:00Z"
        report = scorer.calculate_score(cpu_percent=50.0, timestamp=ts)
        assert report.timestamp == ts

    def test_linear_score_boundary_values(self):
        """Test exact boundary values for the linear scorer."""
        scorer = HealthScorer()
        # CPU exactly at 50% should score 100
        report = scorer.calculate_score(cpu_percent=50.0)
        cpu_comp = next(c for c in report.components if c.name == "CPU")
        assert cpu_comp.score == 100.0

        # CPU exactly at 90% should score 0
        report = scorer.calculate_score(cpu_percent=90.0)
        cpu_comp = next(c for c in report.components if c.name == "CPU")
        assert cpu_comp.score == 0.0

    def test_status_boundaries(self):
        """Test that status boundaries are correct."""
        scorer = HealthScorer()

        # Score exactly 80 -> Healthy
        assert scorer._classify_status(80.0) == HealthStatus.HEALTHY

        # Score exactly 50 -> Warning
        assert scorer._classify_status(50.0) == HealthStatus.WARNING

        # Score 49.9 -> Critical
        assert scorer._classify_status(49.9) == HealthStatus.CRITICAL
