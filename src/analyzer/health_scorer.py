"""Composite health scoring engine for system metrics.

Computes a weighted 0-100 health score from CPU, memory, disk, thermal,
and battery metrics. Each component is scored individually and combined
using configurable weights. The final score maps to a categorical
health status: Healthy, Warning, or Critical.
"""

import logging
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Dict, List, Optional

logger = logging.getLogger(__name__)


class HealthStatus(Enum):
    """Overall system health status."""
    HEALTHY = "Healthy"
    WARNING = "Warning"
    CRITICAL = "Critical"
    UNKNOWN = "Unknown"


@dataclass
class ComponentScore:
    """Score for an individual health component.

    Attributes:
        name: Component name (e.g., 'CPU', 'Memory').
        score: Numeric score (0-100).
        weight: Weight in the composite score.
        status: Health status for this component.
        details: Additional information about the scoring.
    """
    name: str
    score: float
    weight: float
    status: HealthStatus
    details: str = ""


@dataclass
class HealthReport:
    """Complete health assessment report.

    Attributes:
        overall_score: Composite health score (0-100).
        overall_status: Categorical health status.
        components: Individual component scores.
        timestamp: When the report was generated.
    """
    overall_score: float
    overall_status: HealthStatus
    components: List[ComponentScore]
    timestamp: str = ""


# Default component weights (must sum to 1.0)
_DEFAULT_WEIGHTS = {
    "cpu": 0.30,
    "memory": 0.25,
    "disk": 0.20,
    "thermal": 0.15,
    "battery": 0.10,
}

# Thresholds for status boundaries
_STATUS_HEALTHY_THRESHOLD = 80.0
_STATUS_WARNING_THRESHOLD = 50.0


class HealthScorer:
    """Calculates composite health scores from system metrics.

    Scoring rules per component:
        - CPU: <50% usage = 100, >90% usage = 0, linear interpolation
        - Memory: <60% usage = 100, >95% usage = 0, linear interpolation
        - Disk: <70% usage = 100, >95% usage = 0, linear interpolation
        - Thermal: <70C = 100, >95C = 0, linear interpolation
        - Battery: >80% charge = 100, <20% = 0, linear interpolation

    Overall status:
        - Score > 80: Healthy
        - Score 50-80: Warning
        - Score < 50: Critical
    """

    def __init__(
        self,
        weights: Optional[Dict[str, float]] = None,
    ) -> None:
        """Initialize the health scorer.

        Args:
            weights: Custom component weights. Keys: 'cpu', 'memory',
                     'disk', 'thermal', 'battery'. Values must sum to 1.0.
                     Defaults to standard weights if not provided.
        """
        self._weights = weights if weights is not None else _DEFAULT_WEIGHTS.copy()

        # Validate weights sum to ~1.0
        total = sum(self._weights.values())
        if abs(total - 1.0) > 0.01:
            logger.warning(
                "Component weights sum to %.4f, expected 1.0. "
                "Normalizing.", total
            )
            for key in self._weights:
                self._weights[key] /= total

    def calculate_score(
        self,
        cpu_percent: Optional[float] = None,
        memory_percent: Optional[float] = None,
        disk_percent: Optional[float] = None,
        temperature_c: Optional[float] = None,
        battery_percent: Optional[float] = None,
        timestamp: str = "",
    ) -> HealthReport:
        """Calculate the composite health score.

        Args:
            cpu_percent: CPU usage percentage (0-100).
            memory_percent: Memory usage percentage (0-100).
            disk_percent: Disk usage percentage (0-100).
            temperature_c: CPU/system temperature in Celsius.
            battery_percent: Battery charge percentage (0-100).
            timestamp: ISO 8601 timestamp for the report.

        Returns:
            HealthReport with overall and per-component scores.
        """
        components: List[ComponentScore] = []

        # --- CPU Score ---
        cpu_score = self._score_cpu(cpu_percent)
        components.append(cpu_score)

        # --- Memory Score ---
        mem_score = self._score_memory(memory_percent)
        components.append(mem_score)

        # --- Disk Score ---
        disk_score = self._score_disk(disk_percent)
        components.append(disk_score)

        # --- Thermal Score ---
        thermal_score = self._score_thermal(temperature_c)
        components.append(thermal_score)

        # --- Battery Score ---
        battery_score = self._score_battery(battery_percent)
        components.append(battery_score)

        # --- Composite Score ---
        overall = self._compute_weighted_score(components)
        overall_status = self._classify_status(overall)

        return HealthReport(
            overall_score=round(overall, 1),
            overall_status=overall_status,
            components=components,
            timestamp=timestamp,
        )

    def _score_cpu(self, cpu_percent: Optional[float]) -> ComponentScore:
        """Score CPU usage.

        <50% = 100, >90% = 0, linear between.

        Args:
            cpu_percent: CPU usage percentage.

        Returns:
            ComponentScore for CPU.
        """
        if cpu_percent is None:
            return ComponentScore(
                name="CPU", score=100.0, weight=self._weights["cpu"],
                status=HealthStatus.UNKNOWN, details="No CPU data"
            )

        score = self._linear_score(cpu_percent, low=50.0, high=90.0, invert=True)
        status = self._classify_status(score)
        details = f"Usage: {cpu_percent:.1f}%"

        return ComponentScore(
            name="CPU", score=score, weight=self._weights["cpu"],
            status=status, details=details
        )

    def _score_memory(self, memory_percent: Optional[float]) -> ComponentScore:
        """Score memory usage.

        <60% = 100, >95% = 0, linear between.

        Args:
            memory_percent: Memory usage percentage.

        Returns:
            ComponentScore for Memory.
        """
        if memory_percent is None:
            return ComponentScore(
                name="Memory", score=100.0, weight=self._weights["memory"],
                status=HealthStatus.UNKNOWN, details="No memory data"
            )

        score = self._linear_score(memory_percent, low=60.0, high=95.0, invert=True)
        status = self._classify_status(score)
        details = f"Usage: {memory_percent:.1f}%"

        return ComponentScore(
            name="Memory", score=score, weight=self._weights["memory"],
            status=status, details=details
        )

    def _score_disk(self, disk_percent: Optional[float]) -> ComponentScore:
        """Score disk usage.

        <70% = 100, >95% = 0, linear between.

        Args:
            disk_percent: Disk usage percentage.

        Returns:
            ComponentScore for Disk.
        """
        if disk_percent is None:
            return ComponentScore(
                name="Disk", score=100.0, weight=self._weights["disk"],
                status=HealthStatus.UNKNOWN, details="No disk data"
            )

        score = self._linear_score(disk_percent, low=70.0, high=95.0, invert=True)
        status = self._classify_status(score)
        details = f"Usage: {disk_percent:.1f}%"

        return ComponentScore(
            name="Disk", score=score, weight=self._weights["disk"],
            status=status, details=details
        )

    def _score_thermal(self, temperature_c: Optional[float]) -> ComponentScore:
        """Score thermal status.

        <70C = 100, >95C = 0, linear between.

        Args:
            temperature_c: Temperature in Celsius.

        Returns:
            ComponentScore for Thermal.
        """
        if temperature_c is None:
            return ComponentScore(
                name="Thermal", score=100.0, weight=self._weights["thermal"],
                status=HealthStatus.UNKNOWN, details="No thermal data"
            )

        score = self._linear_score(temperature_c, low=70.0, high=95.0, invert=True)
        status = self._classify_status(score)
        details = f"Temp: {temperature_c:.1f}C"

        return ComponentScore(
            name="Thermal", score=score, weight=self._weights["thermal"],
            status=status, details=details
        )

    def _score_battery(self, battery_percent: Optional[float]) -> ComponentScore:
        """Score battery level.

        >80% = 100, <20% = 0, linear between.

        Args:
            battery_percent: Battery charge percentage.

        Returns:
            ComponentScore for Battery.
        """
        if battery_percent is None:
            return ComponentScore(
                name="Battery", score=100.0, weight=self._weights["battery"],
                status=HealthStatus.UNKNOWN, details="No battery / AC power"
            )

        score = self._linear_score(battery_percent, low=20.0, high=80.0, invert=False)
        status = self._classify_status(score)
        details = f"Charge: {battery_percent:.1f}%"

        return ComponentScore(
            name="Battery", score=score, weight=self._weights["battery"],
            status=status, details=details
        )

    def _compute_weighted_score(
        self, components: List[ComponentScore]
    ) -> float:
        """Compute the weighted average of component scores.

        Args:
            components: List of scored components.

        Returns:
            Weighted composite score (0-100).
        """
        total_score = 0.0
        total_weight = 0.0

        for comp in components:
            total_score += comp.score * comp.weight
            total_weight += comp.weight

        if total_weight == 0:
            return 0.0

        return total_score / total_weight

    @staticmethod
    def _linear_score(
        value: float, low: float, high: float, invert: bool = False
    ) -> float:
        """Compute a linear score between two thresholds.

        When invert=True (for metrics where lower is better, like usage):
            value <= low  => 100
            value >= high => 0
            Linear interpolation between.

        When invert=False (for metrics where higher is better, like battery):
            value >= high => 100
            value <= low  => 0
            Linear interpolation between.

        Args:
            value: Metric value.
            low: Lower threshold.
            high: Upper threshold.
            invert: If True, lower values score higher.

        Returns:
            Score between 0.0 and 100.0.
        """
        if high == low:
            return 50.0

        if invert:
            # Lower values are better
            if value <= low:
                return 100.0
            elif value >= high:
                return 0.0
            else:
                return round(100.0 * (high - value) / (high - low), 1)
        else:
            # Higher values are better
            if value >= high:
                return 100.0
            elif value <= low:
                return 0.0
            else:
                return round(100.0 * (value - low) / (high - low), 1)

    @staticmethod
    def _classify_status(score: float) -> HealthStatus:
        """Classify a numeric score into a health status.

        Args:
            score: Numeric health score (0-100).

        Returns:
            HealthStatus enum value.
        """
        if score >= _STATUS_HEALTHY_THRESHOLD:
            return HealthStatus.HEALTHY
        elif score >= _STATUS_WARNING_THRESHOLD:
            return HealthStatus.WARNING
        else:
            return HealthStatus.CRITICAL
