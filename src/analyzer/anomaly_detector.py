"""Statistical anomaly detection for telemetry metrics.

Provides Z-score and IQR (Interquartile Range) based anomaly detection
methods. Accepts time-series metric values and returns identified
anomalies with timestamps, values, and severity classification.
"""

import logging
import math
from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum
from typing import List, Optional, Sequence, Tuple

logger = logging.getLogger(__name__)


class Severity(Enum):
    """Anomaly severity levels."""
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"
    CRITICAL = "critical"


@dataclass
class Anomaly:
    """Represents a detected anomaly in metric data.

    Attributes:
        timestamp: When the anomalous value was observed.
        value: The anomalous metric value.
        expected_range: Tuple of (lower_bound, upper_bound).
        deviation: How far outside the expected range.
        severity: Severity classification.
        method: Detection method used ('zscore' or 'iqr').
    """
    timestamp: Optional[str]
    value: float
    expected_range: Tuple[float, float]
    deviation: float
    severity: Severity
    method: str
    index: int = 0


class AnomalyDetector:
    """Detects anomalies in metric time-series data.

    Supports Z-score and IQR-based detection methods. Each method can
    be used independently or combined via the detect() method which
    returns anomalies found by either approach.
    """

    def __init__(
        self,
        zscore_threshold: float = 2.5,
        iqr_multiplier: float = 1.5,
    ) -> None:
        """Initialize the anomaly detector.

        Args:
            zscore_threshold: Number of standard deviations from the mean
                              to consider a value anomalous (default 2.5).
            iqr_multiplier: Multiplier for IQR to define outlier fences
                            (default 1.5; use 3.0 for extreme outliers).
        """
        self._zscore_threshold = zscore_threshold
        self._iqr_multiplier = iqr_multiplier

    @property
    def zscore_threshold(self) -> float:
        """Return the configured Z-score threshold."""
        return self._zscore_threshold

    @property
    def iqr_multiplier(self) -> float:
        """Return the configured IQR multiplier."""
        return self._iqr_multiplier

    def detect_zscore(
        self,
        values: Sequence[float],
        timestamps: Optional[Sequence[str]] = None,
    ) -> List[Anomaly]:
        """Detect anomalies using Z-score method.

        A value is anomalous if its Z-score exceeds the configured
        threshold. Z-score = (value - mean) / std_dev.

        Args:
            values: Sequence of numeric metric values.
            timestamps: Optional sequence of ISO 8601 timestamps
                        corresponding to each value.

        Returns:
            List of Anomaly objects for detected outliers.
        """
        if len(values) < 3:
            logger.debug("Not enough data points for Z-score detection")
            return []

        mean = sum(values) / len(values)
        variance = sum((x - mean) ** 2 for x in values) / len(values)
        std_dev = math.sqrt(variance)

        if std_dev == 0:
            return []

        anomalies: List[Anomaly] = []
        lower_bound = mean - (self._zscore_threshold * std_dev)
        upper_bound = mean + (self._zscore_threshold * std_dev)

        for idx, val in enumerate(values):
            zscore = (val - mean) / std_dev
            abs_zscore = abs(zscore)

            if abs_zscore > self._zscore_threshold:
                severity = self._classify_severity_zscore(abs_zscore)
                ts = timestamps[idx] if timestamps and idx < len(timestamps) else None
                anomalies.append(Anomaly(
                    timestamp=ts,
                    value=val,
                    expected_range=(round(lower_bound, 4), round(upper_bound, 4)),
                    deviation=round(abs_zscore, 4),
                    severity=severity,
                    method="zscore",
                    index=idx,
                ))

        return anomalies

    def detect_iqr(
        self,
        values: Sequence[float],
        timestamps: Optional[Sequence[str]] = None,
    ) -> List[Anomaly]:
        """Detect anomalies using IQR (Interquartile Range) method.

        Values outside [Q1 - k*IQR, Q3 + k*IQR] are flagged as anomalies,
        where k is the configured IQR multiplier.

        Args:
            values: Sequence of numeric metric values.
            timestamps: Optional sequence of ISO 8601 timestamps.

        Returns:
            List of Anomaly objects for detected outliers.
        """
        if len(values) < 4:
            logger.debug("Not enough data points for IQR detection")
            return []

        sorted_vals = sorted(values)
        n = len(sorted_vals)
        q1 = self._percentile(sorted_vals, 25)
        q3 = self._percentile(sorted_vals, 75)
        iqr = q3 - q1

        if iqr == 0:
            return []

        lower_fence = q1 - (self._iqr_multiplier * iqr)
        upper_fence = q3 + (self._iqr_multiplier * iqr)

        anomalies: List[Anomaly] = []

        for idx, val in enumerate(values):
            if val < lower_fence or val > upper_fence:
                if val < lower_fence:
                    deviation = round(lower_fence - val, 4)
                else:
                    deviation = round(val - upper_fence, 4)

                severity = self._classify_severity_iqr(val, q1, q3, iqr)
                ts = timestamps[idx] if timestamps and idx < len(timestamps) else None
                anomalies.append(Anomaly(
                    timestamp=ts,
                    value=val,
                    expected_range=(round(lower_fence, 4), round(upper_fence, 4)),
                    deviation=deviation,
                    severity=severity,
                    method="iqr",
                    index=idx,
                ))

        return anomalies

    def detect(
        self,
        values: Sequence[float],
        timestamps: Optional[Sequence[str]] = None,
    ) -> List[Anomaly]:
        """Detect anomalies using both Z-score and IQR methods.

        Returns the union of anomalies found by both methods, with
        duplicates removed (keeping the higher severity).

        Args:
            values: Sequence of numeric metric values.
            timestamps: Optional sequence of ISO 8601 timestamps.

        Returns:
            Deduplicated list of Anomaly objects.
        """
        zscore_anomalies = self.detect_zscore(values, timestamps)
        iqr_anomalies = self.detect_iqr(values, timestamps)

        # Merge by index, keeping higher severity
        anomaly_map: dict[int, Anomaly] = {}

        severity_rank = {
            Severity.LOW: 0,
            Severity.MEDIUM: 1,
            Severity.HIGH: 2,
            Severity.CRITICAL: 3,
        }

        for anomaly in zscore_anomalies + iqr_anomalies:
            existing = anomaly_map.get(anomaly.index)
            if existing is None:
                anomaly_map[anomaly.index] = anomaly
            elif severity_rank[anomaly.severity] > severity_rank[existing.severity]:
                anomaly_map[anomaly.index] = anomaly

        return sorted(anomaly_map.values(), key=lambda a: a.index)

    def _classify_severity_zscore(self, abs_zscore: float) -> Severity:
        """Classify severity based on Z-score magnitude.

        Args:
            abs_zscore: Absolute Z-score value.

        Returns:
            Severity level.
        """
        if abs_zscore >= 4.0:
            return Severity.CRITICAL
        elif abs_zscore >= 3.5:
            return Severity.HIGH
        elif abs_zscore >= 3.0:
            return Severity.MEDIUM
        else:
            return Severity.LOW

    def _classify_severity_iqr(
        self, value: float, q1: float, q3: float, iqr: float
    ) -> Severity:
        """Classify severity based on distance from IQR fences.

        Args:
            value: The anomalous value.
            q1: First quartile.
            q3: Third quartile.
            iqr: Interquartile range.

        Returns:
            Severity level.
        """
        if iqr == 0:
            return Severity.LOW

        # Calculate how many IQRs outside the fence
        if value < q1:
            distance = (q1 - value) / iqr
        else:
            distance = (value - q3) / iqr

        if distance >= 3.0 * self._iqr_multiplier:
            return Severity.CRITICAL
        elif distance >= 2.0 * self._iqr_multiplier:
            return Severity.HIGH
        elif distance >= 1.5 * self._iqr_multiplier:
            return Severity.MEDIUM
        else:
            return Severity.LOW

    @staticmethod
    def _percentile(sorted_data: List[float], pct: float) -> float:
        """Calculate a percentile value from sorted data.

        Uses linear interpolation between data points.

        Args:
            sorted_data: Sorted list of values.
            pct: Percentile to compute (0-100).

        Returns:
            Interpolated percentile value.
        """
        n = len(sorted_data)
        if n == 0:
            return 0.0
        if n == 1:
            return sorted_data[0]

        k = (pct / 100.0) * (n - 1)
        f = math.floor(k)
        c = math.ceil(k)

        if f == c:
            return sorted_data[int(k)]

        lower = sorted_data[int(f)]
        upper = sorted_data[int(c)]
        return lower + (upper - lower) * (k - f)
