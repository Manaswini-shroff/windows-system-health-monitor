"""Tests for the anomaly detection engine."""

import pytest

from src.analyzer.anomaly_detector import AnomalyDetector, Anomaly, Severity


class TestZScoreDetection:
    """Tests for Z-score based anomaly detection."""

    def test_no_anomalies_in_uniform_data(self):
        """Uniform data should produce no anomalies."""
        detector = AnomalyDetector(zscore_threshold=2.5)
        values = [50.0, 51.0, 49.0, 50.5, 49.5, 50.2, 49.8, 50.1, 49.9, 50.0]
        anomalies = detector.detect_zscore(values)
        assert len(anomalies) == 0

    def test_detects_high_outlier(self):
        """A single high outlier should be flagged."""
        detector = AnomalyDetector(zscore_threshold=2.0)
        values = [10.0, 11.0, 10.5, 10.2, 10.8, 10.1, 10.3, 10.6, 10.4, 50.0]
        anomalies = detector.detect_zscore(values)
        assert len(anomalies) >= 1
        assert any(a.value == 50.0 for a in anomalies)

    def test_detects_low_outlier(self):
        """A single low outlier should be flagged."""
        detector = AnomalyDetector(zscore_threshold=2.0)
        values = [100.0, 99.0, 101.0, 100.5, 99.5, 100.2, 99.8, 100.1, 99.9, 20.0]
        anomalies = detector.detect_zscore(values)
        assert len(anomalies) >= 1
        assert any(a.value == 20.0 for a in anomalies)

    def test_returns_empty_for_insufficient_data(self):
        """Fewer than 3 data points should return no anomalies."""
        detector = AnomalyDetector()
        assert detector.detect_zscore([1.0, 2.0]) == []
        assert detector.detect_zscore([]) == []

    def test_returns_empty_for_zero_std_dev(self):
        """All identical values should return no anomalies."""
        detector = AnomalyDetector()
        values = [5.0, 5.0, 5.0, 5.0, 5.0]
        assert detector.detect_zscore(values) == []

    def test_anomaly_has_correct_method_field(self):
        """Anomalies from zscore should have method='zscore'."""
        detector = AnomalyDetector(zscore_threshold=1.5)
        values = [10.0, 10.0, 10.0, 10.0, 10.0, 10.0, 10.0, 10.0, 10.0, 100.0]
        anomalies = detector.detect_zscore(values)
        for a in anomalies:
            assert a.method == "zscore"

    def test_timestamps_are_attached(self):
        """Anomalies should carry the corresponding timestamp."""
        detector = AnomalyDetector(zscore_threshold=2.0)
        values = [10.0, 10.0, 10.0, 10.0, 10.0, 10.0, 10.0, 10.0, 10.0, 90.0]
        timestamps = [f"2025-01-01T00:00:{i:02d}" for i in range(10)]
        anomalies = detector.detect_zscore(values, timestamps)
        assert len(anomalies) >= 1
        # The outlier at index 9 should have the matching timestamp
        outlier = next(a for a in anomalies if a.value == 90.0)
        assert outlier.timestamp == "2025-01-01T00:00:09"


class TestIQRDetection:
    """Tests for IQR-based anomaly detection."""

    def test_no_anomalies_in_tight_distribution(self):
        """Tightly clustered data should produce no anomalies."""
        detector = AnomalyDetector(iqr_multiplier=1.5)
        values = [50.0, 51.0, 49.0, 50.5, 49.5, 50.2, 49.8, 50.1, 49.9, 50.0]
        anomalies = detector.detect_iqr(values)
        assert len(anomalies) == 0

    def test_detects_outlier(self):
        """An extreme value should be flagged by IQR method."""
        detector = AnomalyDetector(iqr_multiplier=1.5)
        values = [10.0, 11.0, 10.5, 10.2, 10.8, 10.1, 10.3, 10.6, 10.4, 100.0]
        anomalies = detector.detect_iqr(values)
        assert len(anomalies) >= 1
        assert any(a.value == 100.0 for a in anomalies)

    def test_returns_empty_for_insufficient_data(self):
        """Fewer than 4 data points should return no anomalies."""
        detector = AnomalyDetector()
        assert detector.detect_iqr([1.0, 2.0, 3.0]) == []

    def test_returns_empty_for_zero_iqr(self):
        """Identical values (IQR=0) should return no anomalies."""
        detector = AnomalyDetector()
        values = [5.0, 5.0, 5.0, 5.0, 5.0]
        assert detector.detect_iqr(values) == []

    def test_anomaly_has_correct_method_field(self):
        """Anomalies from IQR should have method='iqr'."""
        detector = AnomalyDetector(iqr_multiplier=1.5)
        values = [10.0, 10.0, 10.0, 10.0, 10.0, 10.0, 10.0, 10.0, 10.0, 200.0]
        anomalies = detector.detect_iqr(values)
        for a in anomalies:
            assert a.method == "iqr"


class TestCombinedDetection:
    """Tests for the combined detect() method."""

    def test_combined_merges_results(self):
        """detect() should return union of zscore and IQR results."""
        detector = AnomalyDetector(zscore_threshold=2.0, iqr_multiplier=1.5)
        values = [10.0, 10.0, 10.0, 10.0, 10.0, 10.0, 10.0, 10.0, 10.0, 200.0]
        anomalies = detector.detect(values)
        assert len(anomalies) >= 1
        # The 200.0 outlier should appear exactly once (deduplicated)
        outliers_200 = [a for a in anomalies if a.value == 200.0]
        assert len(outliers_200) == 1

    def test_severity_levels(self):
        """Verify severity classification exists on detected anomalies."""
        detector = AnomalyDetector(zscore_threshold=2.0)
        values = [10.0, 10.0, 10.0, 10.0, 10.0, 10.0, 10.0, 10.0, 10.0, 500.0]
        anomalies = detector.detect(values)
        assert len(anomalies) >= 1
        for a in anomalies:
            assert isinstance(a.severity, Severity)


class TestPercentileCalculation:
    """Tests for the internal percentile function."""

    def test_median_of_odd_list(self):
        """50th percentile of [1,2,3,4,5] should be 3."""
        result = AnomalyDetector._percentile([1, 2, 3, 4, 5], 50)
        assert result == 3.0

    def test_quartiles(self):
        """Q1 and Q3 of a known distribution."""
        data = sorted([1, 2, 3, 4, 5, 6, 7, 8, 9, 10])
        q1 = AnomalyDetector._percentile(data, 25)
        q3 = AnomalyDetector._percentile(data, 75)
        assert 2.0 <= q1 <= 3.5
        assert 7.5 <= q3 <= 9.0

    def test_single_value(self):
        """Percentile of a single-element list returns that element."""
        assert AnomalyDetector._percentile([42.0], 50) == 42.0

    def test_empty_list(self):
        """Percentile of empty list returns 0."""
        assert AnomalyDetector._percentile([], 50) == 0.0
