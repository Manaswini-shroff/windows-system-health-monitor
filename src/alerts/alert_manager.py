"""Alert notification system for health monitoring.

Sends alerts when device health metrics cross critical thresholds.
Supports console, file logging, and Windows toast notification alerts.
"""

from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from typing import Dict, List, Optional
import logging
import os

logger = logging.getLogger(__name__)


class AlertSeverity(str, Enum):
    """Severity levels for alerts."""

    INFO = "INFO"
    WARNING = "WARNING"
    CRITICAL = "CRITICAL"


class AlertChannel(str, Enum):
    """Notification delivery channels."""

    CONSOLE = "CONSOLE"
    FILE = "FILE"
    TOAST = "TOAST"  # Windows toast notification


@dataclass
class Alert:
    """Represents a single triggered alert.

    Attributes:
        timestamp: When the alert was triggered.
        severity: Alert severity level.
        metric: Name of the metric that triggered the alert.
        message: Human-readable alert message.
        value: The metric value that triggered the alert.
        threshold: The threshold that was crossed.
        device_id: Optional identifier for the device.
        acknowledged: Whether the alert has been acknowledged.
    """

    timestamp: datetime
    severity: AlertSeverity
    metric: str
    message: str
    value: float
    threshold: float
    device_id: str = ""
    acknowledged: bool = False


@dataclass
class AlertRule:
    """Defines a condition under which an alert should fire.

    Attributes:
        metric: Name of the metric to monitor (e.g. ``"cpu_percent"``).
        condition: ``"above"`` or ``"below"`` — comparison direction.
        threshold: Numeric threshold to compare against.
        severity: Severity of the alert when this rule fires.
        cooldown_seconds: Minimum seconds between consecutive alerts
            for the same rule (prevents alert fatigue).
    """

    metric: str
    condition: str  # "above" or "below"
    threshold: float
    severity: AlertSeverity
    cooldown_seconds: int = 300  # 5-minute default cooldown


class AlertManager:
    """Manages alert rules, evaluates metrics, and dispatches notifications.

    The manager holds a set of :class:`AlertRule` objects and, on each
    call to :meth:`check_metrics`, evaluates the incoming metrics dict
    against those rules.  When a rule fires, an :class:`Alert` is created
    and dispatched through the configured :class:`AlertChannel` list.

    A per-rule cooldown prevents the same alert from firing repeatedly
    within a short window.

    Example::

        mgr = AlertManager(channels=[AlertChannel.CONSOLE, AlertChannel.FILE])
        for rule in AlertManager.get_default_rules():
            mgr.add_rule(rule)
        alerts = mgr.check_metrics({"cpu_percent_overall": 95.0})
    """

    def __init__(self, channels: Optional[List[AlertChannel]] = None) -> None:
        """Initialise the alert manager.

        Args:
            channels: Delivery channels to use.  Defaults to
                ``[AlertChannel.CONSOLE]`` if *None*.
        """
        self._channels: List[AlertChannel] = channels or [AlertChannel.CONSOLE]
        self._rules: Dict[str, AlertRule] = {}
        self._alert_history: List[Alert] = []
        self._last_alert_times: Dict[str, datetime] = {}

    # ------------------------------------------------------------------ #
    #  Rule management                                                     #
    # ------------------------------------------------------------------ #

    def add_rule(self, rule: AlertRule) -> None:
        """Register an alert rule.

        If a rule for the same metric already exists it is replaced.

        Args:
            rule: The :class:`AlertRule` to add.
        """
        self._rules[rule.metric] = rule
        logger.info(
            "Added alert rule: %s %s %.1f (severity=%s)",
            rule.metric,
            rule.condition,
            rule.threshold,
            rule.severity.value,
        )

    def remove_rule(self, metric: str) -> None:
        """Remove the alert rule for *metric*.

        Args:
            metric: The metric key whose rule should be removed.

        Raises:
            KeyError: If no rule exists for *metric*.
        """
        if metric not in self._rules:
            raise KeyError(f"No alert rule registered for metric '{metric}'")
        del self._rules[metric]
        self._last_alert_times.pop(metric, None)
        logger.info("Removed alert rule for metric '%s'", metric)

    # ------------------------------------------------------------------ #
    #  Metric evaluation                                                   #
    # ------------------------------------------------------------------ #

    def check_metrics(self, metrics: dict) -> List[Alert]:
        """Evaluate *metrics* against all registered rules.

        For every rule whose condition is met **and** whose cooldown has
        elapsed, an :class:`Alert` is created, dispatched, and recorded.

        Args:
            metrics: Flat dictionary mapping metric names to numeric
                values (e.g. ``{"cpu_percent_overall": 85.3}``).

        Returns:
            List of newly fired :class:`Alert` objects (may be empty).
        """
        fired: List[Alert] = []

        for metric_key, rule in self._rules.items():
            value = metrics.get(metric_key)
            if value is None:
                continue

            try:
                value = float(value)
            except (TypeError, ValueError):
                continue

            triggered = False
            if rule.condition == "above" and value > rule.threshold:
                triggered = True
            elif rule.condition == "below" and value < rule.threshold:
                triggered = True

            if triggered and self._should_alert(rule):
                direction = "exceeded" if rule.condition == "above" else "dropped below"
                message = (
                    f"{metric_key} {direction} threshold: "
                    f"{value:.1f} (threshold: {rule.threshold:.1f})"
                )

                alert = Alert(
                    timestamp=datetime.now(timezone.utc),
                    severity=rule.severity,
                    metric=metric_key,
                    message=message,
                    value=value,
                    threshold=rule.threshold,
                )

                self._alert_history.append(alert)
                self._last_alert_times[metric_key] = alert.timestamp
                self._send_alert(alert)
                fired.append(alert)

        return fired

    # ------------------------------------------------------------------ #
    #  Cooldown logic                                                      #
    # ------------------------------------------------------------------ #

    def _should_alert(self, rule: AlertRule) -> bool:
        """Return *True* if the cooldown for *rule* has elapsed.

        Args:
            rule: The rule to check.

        Returns:
            Whether enough time has passed since the last alert for
            this rule's metric.
        """
        last = self._last_alert_times.get(rule.metric)
        if last is None:
            return True
        elapsed = (datetime.now(timezone.utc) - last).total_seconds()
        return elapsed >= rule.cooldown_seconds

    # ------------------------------------------------------------------ #
    #  Dispatch                                                            #
    # ------------------------------------------------------------------ #

    def _send_alert(self, alert: Alert) -> None:
        """Dispatch *alert* through every configured channel.

        Exceptions in individual channels are logged but do not
        prevent delivery through the remaining channels.
        """
        for channel in self._channels:
            try:
                if channel == AlertChannel.CONSOLE:
                    self._send_console_alert(alert)
                elif channel == AlertChannel.FILE:
                    self._send_file_alert(alert)
                elif channel == AlertChannel.TOAST:
                    self._send_toast_alert(alert)
            except Exception as exc:
                logger.error(
                    "Failed to send alert via %s: %s", channel.value, exc
                )

    @staticmethod
    def _send_console_alert(alert: Alert) -> None:
        """Print a formatted alert to the console (stderr via logger)."""
        prefix = {
            AlertSeverity.INFO: "INFO",
            AlertSeverity.WARNING: "WARN",
            AlertSeverity.CRITICAL: "CRIT",
        }.get(alert.severity, "ALERT")

        line = (
            f"[{prefix}] {alert.timestamp.strftime('%Y-%m-%d %H:%M:%S')} "
            f"| {alert.metric}: {alert.message}"
        )
        # Use print for console channel so it always appears on stdout
        print(line)
        logger.info("Console alert sent: %s", alert.metric)

    @staticmethod
    def _send_file_alert(
        alert: Alert, filepath: str = "alerts.log"
    ) -> None:
        """Append a formatted alert line to *filepath*.

        Args:
            alert: The alert to log.
            filepath: Path to the log file (default ``alerts.log``).
        """
        line = (
            f"{alert.timestamp.isoformat()} | "
            f"{alert.severity.value} | "
            f"{alert.metric} | "
            f"{alert.message} | "
            f"value={alert.value:.2f} threshold={alert.threshold:.2f}"
        )
        with open(filepath, "a", encoding="utf-8") as fh:
            fh.write(line + "\n")
        logger.info("File alert written to %s", filepath)

    @staticmethod
    def _send_toast_alert(alert: Alert) -> None:
        """Show a simple Windows message-box notification.

        Uses ``ctypes.windll.user32.MessageBoxW`` as a lightweight
        Windows notification mechanism.  On non-Windows platforms
        this is a no-op with a logged warning.
        """
        try:
            import ctypes

            icon_flags = {
                AlertSeverity.INFO: 0x40,       # MB_ICONINFORMATION
                AlertSeverity.WARNING: 0x30,     # MB_ICONWARNING
                AlertSeverity.CRITICAL: 0x10,    # MB_ICONERROR
            }
            flag = icon_flags.get(alert.severity, 0x40)

            ctypes.windll.user32.MessageBoxW(  # type: ignore[attr-defined]
                0,
                alert.message,
                f"Health Monitor Alert - {alert.severity.value}",
                flag,
            )
            logger.info("Toast alert displayed for %s", alert.metric)
        except AttributeError:
            # Not on Windows (no windll)
            logger.warning(
                "Toast notifications are only supported on Windows. "
                "Alert for '%s' was not displayed.",
                alert.metric,
            )
        except Exception as exc:
            logger.error("Toast alert failed: %s", exc)

    # ------------------------------------------------------------------ #
    #  History & acknowledgement                                           #
    # ------------------------------------------------------------------ #

    def get_alert_history(
        self, severity: Optional[AlertSeverity] = None
    ) -> List[Alert]:
        """Return alert history, optionally filtered by severity.

        Args:
            severity: If provided, only return alerts with this severity.

        Returns:
            List of :class:`Alert` objects in chronological order.
        """
        if severity is None:
            return list(self._alert_history)
        return [a for a in self._alert_history if a.severity == severity]

    def acknowledge_alert(self, index: int) -> None:
        """Mark the alert at *index* in the history as acknowledged.

        Args:
            index: Zero-based index into the alert history.

        Raises:
            IndexError: If *index* is out of range.
        """
        if index < 0 or index >= len(self._alert_history):
            raise IndexError(
                f"Alert index {index} out of range "
                f"(history has {len(self._alert_history)} alerts)"
            )
        self._alert_history[index].acknowledged = True
        logger.info("Alert %d acknowledged", index)

    # ------------------------------------------------------------------ #
    #  Default rules                                                       #
    # ------------------------------------------------------------------ #

    @classmethod
    def get_default_rules(cls) -> List[AlertRule]:
        """Return a sensible set of default alert rules.

        Covers CPU usage, memory usage, thermal, and battery level
        with WARNING and CRITICAL thresholds.

        Returns:
            List of pre-configured :class:`AlertRule` objects.
        """
        return [
            # CPU
            AlertRule(
                metric="cpu_percent_overall",
                condition="above",
                threshold=90.0,
                severity=AlertSeverity.CRITICAL,
                cooldown_seconds=300,
            ),
            AlertRule(
                metric="cpu_percent_warning",
                condition="above",
                threshold=80.0,
                severity=AlertSeverity.WARNING,
                cooldown_seconds=600,
            ),
            # Memory
            AlertRule(
                metric="memory_percent",
                condition="above",
                threshold=90.0,
                severity=AlertSeverity.CRITICAL,
                cooldown_seconds=300,
            ),
            AlertRule(
                metric="memory_percent_warning",
                condition="above",
                threshold=80.0,
                severity=AlertSeverity.WARNING,
                cooldown_seconds=600,
            ),
            # Thermal
            AlertRule(
                metric="cpu_temperature_celsius",
                condition="above",
                threshold=90.0,
                severity=AlertSeverity.CRITICAL,
                cooldown_seconds=120,
            ),
            AlertRule(
                metric="cpu_temperature_warning",
                condition="above",
                threshold=80.0,
                severity=AlertSeverity.WARNING,
                cooldown_seconds=300,
            ),
            # Battery
            AlertRule(
                metric="battery_percent",
                condition="below",
                threshold=20.0,
                severity=AlertSeverity.WARNING,
                cooldown_seconds=600,
            ),
            AlertRule(
                metric="battery_percent_critical",
                condition="below",
                threshold=10.0,
                severity=AlertSeverity.CRITICAL,
                cooldown_seconds=300,
            ),
        ]
