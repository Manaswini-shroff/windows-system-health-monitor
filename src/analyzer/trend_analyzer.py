"""Trend analysis for telemetry time-series data.

Provides Simple Moving Average (SMA), Exponential Moving Average (EMA),
and linear regression based trend direction detection. Used to identify
whether metrics like CPU usage or temperature are rising, falling, or
remaining stable over time.
"""

import logging
import math
from dataclasses import dataclass
from enum import Enum
from typing import List, Optional, Sequence

logger = logging.getLogger(__name__)


class TrendDirection(Enum):
    """Direction of a detected trend."""
    RISING = "rising"
    FALLING = "falling"
    STABLE = "stable"
    INSUFFICIENT_DATA = "insufficient_data"


@dataclass
class TrendResult:
    """Result of a trend analysis.

    Attributes:
        direction: Detected trend direction.
        slope: Linear regression slope (units per sample).
        r_squared: Coefficient of determination (0-1).
        confidence: Confidence in the trend detection (0-1).
        sma_values: Simple Moving Average values (if computed).
        ema_values: Exponential Moving Average values (if computed).
    """
    direction: TrendDirection
    slope: float
    r_squared: float
    confidence: float
    sma_values: List[float]
    ema_values: List[float]


class TrendAnalyzer:
    """Analyzes trends in metric time-series data.

    Computes moving averages and uses linear regression to determine
    whether a metric is trending up, down, or remaining stable.
    """

    def __init__(
        self,
        sma_window: int = 5,
        ema_span: int = 5,
        slope_threshold: float = 0.5,
        min_r_squared: float = 0.3,
    ) -> None:
        """Initialize the trend analyzer.

        Args:
            sma_window: Window size for Simple Moving Average.
            ema_span: Span for Exponential Moving Average.
            slope_threshold: Minimum absolute slope to classify as
                             rising or falling (vs. stable).
            min_r_squared: Minimum R-squared value to trust the
                           trend direction from regression.
        """
        self._sma_window = sma_window
        self._ema_span = ema_span
        self._slope_threshold = slope_threshold
        self._min_r_squared = min_r_squared

    def calculate_sma(
        self,
        values: Sequence[float],
        window: Optional[int] = None,
    ) -> List[float]:
        """Calculate Simple Moving Average.

        The SMA at each point is the unweighted mean of the previous
        `window` data points. The first (window - 1) values in the
        result are partial averages using available data.

        Args:
            values: Sequence of numeric values.
            window: Override window size (defaults to self._sma_window).

        Returns:
            List of SMA values, same length as input.
        """
        w = window if window is not None else self._sma_window
        if not values:
            return []

        n = len(values)
        result: List[float] = []

        for i in range(n):
            start = max(0, i - w + 1)
            window_values = values[start:i + 1]
            avg = sum(window_values) / len(window_values)
            result.append(round(avg, 4))

        return result

    def calculate_ema(
        self,
        values: Sequence[float],
        span: Optional[int] = None,
    ) -> List[float]:
        """Calculate Exponential Moving Average.

        Uses the formula: EMA_t = alpha * value_t + (1 - alpha) * EMA_{t-1}
        where alpha = 2 / (span + 1).

        Args:
            values: Sequence of numeric values.
            span: Override EMA span (defaults to self._ema_span).

        Returns:
            List of EMA values, same length as input.
        """
        s = span if span is not None else self._ema_span
        if not values:
            return []

        alpha = 2.0 / (s + 1)
        result: List[float] = [float(values[0])]

        for i in range(1, len(values)):
            ema_val = alpha * values[i] + (1 - alpha) * result[-1]
            result.append(round(ema_val, 4))

        return result

    def detect_trend(
        self, values: Sequence[float]
    ) -> TrendResult:
        """Detect the trend direction in a sequence of values.

        Uses ordinary least squares linear regression to fit a line
        through the data points. The slope determines direction:
            - slope > threshold => RISING
            - slope < -threshold => FALLING
            - otherwise => STABLE

        The R-squared value indicates how well a linear model fits.
        Low R-squared means the data is noisy and the trend is uncertain.

        Args:
            values: Sequence of numeric values ordered by time.

        Returns:
            TrendResult with direction, slope, R-squared, confidence,
            and computed SMA/EMA values.
        """
        if len(values) < 3:
            return TrendResult(
                direction=TrendDirection.INSUFFICIENT_DATA,
                slope=0.0,
                r_squared=0.0,
                confidence=0.0,
                sma_values=[],
                ema_values=[],
            )

        # Compute moving averages
        sma_values = self.calculate_sma(values)
        ema_values = self.calculate_ema(values)

        # Linear regression: y = mx + b
        slope, intercept, r_squared = self._linear_regression(values)

        # Determine direction
        direction = self._classify_direction(slope, r_squared)

        # Confidence combines R-squared and number of data points
        confidence = self._calculate_confidence(r_squared, len(values))

        return TrendResult(
            direction=direction,
            slope=round(slope, 6),
            r_squared=round(r_squared, 4),
            confidence=round(confidence, 4),
            sma_values=sma_values,
            ema_values=ema_values,
        )

    def _classify_direction(
        self, slope: float, r_squared: float
    ) -> TrendDirection:
        """Classify the trend direction based on slope and R-squared.

        Args:
            slope: Linear regression slope.
            r_squared: Coefficient of determination.

        Returns:
            TrendDirection enum value.
        """
        # If R-squared is too low, the linear fit is unreliable
        if r_squared < self._min_r_squared:
            return TrendDirection.STABLE

        if slope > self._slope_threshold:
            return TrendDirection.RISING
        elif slope < -self._slope_threshold:
            return TrendDirection.FALLING
        else:
            return TrendDirection.STABLE

    @staticmethod
    def _linear_regression(
        values: Sequence[float],
    ) -> tuple:
        """Perform ordinary least squares linear regression.

        Fits y = mx + b where x is the sample index (0, 1, 2, ...).

        Args:
            values: Sequence of y-values.

        Returns:
            Tuple of (slope, intercept, r_squared).
        """
        n = len(values)
        if n < 2:
            return (0.0, 0.0, 0.0)

        # x values are indices: 0, 1, 2, ...
        sum_x = n * (n - 1) / 2.0
        sum_y = sum(values)
        sum_x2 = n * (n - 1) * (2 * n - 1) / 6.0
        sum_xy = sum(i * v for i, v in enumerate(values))

        mean_x = sum_x / n
        mean_y = sum_y / n

        denominator = sum_x2 - (sum_x ** 2) / n
        if denominator == 0:
            return (0.0, mean_y, 0.0)

        slope = (sum_xy - sum_x * sum_y / n) / denominator
        intercept = mean_y - slope * mean_x

        # R-squared calculation
        ss_res = sum((v - (slope * i + intercept)) ** 2 for i, v in enumerate(values))
        ss_tot = sum((v - mean_y) ** 2 for v in values)

        r_squared = 1.0 - (ss_res / ss_tot) if ss_tot > 0 else 0.0
        r_squared = max(0.0, min(1.0, r_squared))  # Clamp to [0, 1]

        return (slope, intercept, r_squared)

    @staticmethod
    def _calculate_confidence(r_squared: float, n: int) -> float:
        """Calculate confidence in the trend detection.

        Combines R-squared with a data-size factor. More data points
        and higher R-squared yield higher confidence.

        Args:
            r_squared: Coefficient of determination.
            n: Number of data points.

        Returns:
            Confidence value between 0.0 and 1.0.
        """
        # Data-size factor: asymptotically approaches 1.0
        size_factor = 1.0 - math.exp(-n / 10.0)
        confidence = r_squared * size_factor
        return max(0.0, min(1.0, confidence))
