"""Tests for the alert notification system."""

import os
import tempfile
import time
import unittest
from datetime import datetime, timedelta, timezone
from unittest.mock import patch, MagicMock

from src.alerts.alert_manager import (
    Alert,
    AlertChannel,
    AlertManager,
    AlertRule,
    AlertSeverity,
)


class TestAlertSeverityAndChannel(unittest.TestCase):
    """Basic enum sanity checks."""

    def test_severity_values(self):
        self.assertEqual(AlertSeverity.INFO.value, "INFO")
        self.assertEqual(AlertSeverity.WARNING.value, "WARNING")
        self.assertEqual(AlertSeverity.CRITICAL.value, "CRITICAL")

    def test_channel_values(self):
        self.assertEqual(AlertChannel.CONSOLE.value, "CONSOLE")
        self.assertEqual(AlertChannel.FILE.value, "FILE")
        self.assertEqual(AlertChannel.TOAST.value, "TOAST")


class TestAlertDataclass(unittest.TestCase):
    """Verify the Alert dataclass behaviour."""

    def test_alert_defaults(self):
        alert = Alert(
            timestamp=datetime.now(timezone.utc),
            severity=AlertSeverity.WARNING,
            metric="cpu_percent_overall",
            message="CPU high",
            value=92.0,
            threshold=90.0,
        )
        self.assertEqual(alert.device_id, "")
        self.assertFalse(alert.acknowledged)

    def test_alert_custom_fields(self):
        alert = Alert(
            timestamp=datetime.now(timezone.utc),
            severity=AlertSeverity.CRITICAL,
            metric="memory_percent",
            message="Memory critical",
            value=95.0,
            threshold=90.0,
            device_id="DEVICE-001",
            acknowledged=True,
        )
        self.assertEqual(alert.device_id, "DEVICE-001")
        self.assertTrue(alert.acknowledged)


class TestAlertRuleDefaults(unittest.TestCase):
    """AlertRule default values."""

    def test_default_cooldown(self):
        rule = AlertRule(
            metric="cpu", condition="above", threshold=90.0,
            severity=AlertSeverity.CRITICAL,
        )
        self.assertEqual(rule.cooldown_seconds, 300)


class TestAlertManagerInit(unittest.TestCase):
    """AlertManager initialisation."""

    def test_default_channels(self):
        mgr = AlertManager()
        self.assertEqual(mgr._channels, [AlertChannel.CONSOLE])

    def test_custom_channels(self):
        mgr = AlertManager(channels=[AlertChannel.FILE, AlertChannel.TOAST])
        self.assertEqual(len(mgr._channels), 2)


class TestAlertManagerRules(unittest.TestCase):
    """Rule add / remove behaviour."""

    def setUp(self):
        self.mgr = AlertManager(channels=[])

    def test_add_rule(self):
        rule = AlertRule("cpu", "above", 90.0, AlertSeverity.CRITICAL)
        self.mgr.add_rule(rule)
        self.assertIn("cpu", self.mgr._rules)

    def test_remove_rule(self):
        rule = AlertRule("cpu", "above", 90.0, AlertSeverity.CRITICAL)
        self.mgr.add_rule(rule)
        self.mgr.remove_rule("cpu")
        self.assertNotIn("cpu", self.mgr._rules)

    def test_remove_nonexistent_rule_raises(self):
        with self.assertRaises(KeyError):
            self.mgr.remove_rule("nonexistent")

    def test_add_rule_replaces_existing(self):
        rule1 = AlertRule("cpu", "above", 90.0, AlertSeverity.CRITICAL)
        rule2 = AlertRule("cpu", "above", 80.0, AlertSeverity.WARNING)
        self.mgr.add_rule(rule1)
        self.mgr.add_rule(rule2)
        self.assertEqual(self.mgr._rules["cpu"].threshold, 80.0)
        self.assertEqual(self.mgr._rules["cpu"].severity, AlertSeverity.WARNING)


class TestCheckMetrics(unittest.TestCase):
    """Core metric-checking and alert-firing logic."""

    def setUp(self):
        # Use no channels to avoid side-effects in tests
        self.mgr = AlertManager(channels=[])

    def test_above_threshold_fires(self):
        self.mgr.add_rule(
            AlertRule("cpu", "above", 90.0, AlertSeverity.CRITICAL, cooldown_seconds=0)
        )
        alerts = self.mgr.check_metrics({"cpu": 95.0})
        self.assertEqual(len(alerts), 1)
        self.assertEqual(alerts[0].severity, AlertSeverity.CRITICAL)
        self.assertIn("exceeded", alerts[0].message)

    def test_below_threshold_fires(self):
        self.mgr.add_rule(
            AlertRule("battery", "below", 20.0, AlertSeverity.WARNING, cooldown_seconds=0)
        )
        alerts = self.mgr.check_metrics({"battery": 15.0})
        self.assertEqual(len(alerts), 1)
        self.assertIn("dropped below", alerts[0].message)

    def test_no_fire_when_within_threshold(self):
        self.mgr.add_rule(
            AlertRule("cpu", "above", 90.0, AlertSeverity.CRITICAL, cooldown_seconds=0)
        )
        alerts = self.mgr.check_metrics({"cpu": 85.0})
        self.assertEqual(len(alerts), 0)

    def test_missing_metric_ignored(self):
        self.mgr.add_rule(
            AlertRule("cpu", "above", 90.0, AlertSeverity.CRITICAL, cooldown_seconds=0)
        )
        alerts = self.mgr.check_metrics({"memory": 50.0})
        self.assertEqual(len(alerts), 0)

    def test_non_numeric_metric_ignored(self):
        self.mgr.add_rule(
            AlertRule("cpu", "above", 90.0, AlertSeverity.CRITICAL, cooldown_seconds=0)
        )
        alerts = self.mgr.check_metrics({"cpu": "not_a_number"})
        self.assertEqual(len(alerts), 0)

    def test_multiple_rules_fire_independently(self):
        self.mgr.add_rule(
            AlertRule("cpu", "above", 90.0, AlertSeverity.CRITICAL, cooldown_seconds=0)
        )
        self.mgr.add_rule(
            AlertRule("memory", "above", 80.0, AlertSeverity.WARNING, cooldown_seconds=0)
        )
        alerts = self.mgr.check_metrics({"cpu": 95.0, "memory": 85.0})
        self.assertEqual(len(alerts), 2)
        metrics_fired = {a.metric for a in alerts}
        self.assertEqual(metrics_fired, {"cpu", "memory"})


class TestCooldown(unittest.TestCase):
    """Cooldown prevents repeated alerts."""

    def test_cooldown_prevents_re_alert(self):
        mgr = AlertManager(channels=[])
        mgr.add_rule(
            AlertRule("cpu", "above", 90.0, AlertSeverity.CRITICAL, cooldown_seconds=600)
        )

        # First check fires
        alerts1 = mgr.check_metrics({"cpu": 95.0})
        self.assertEqual(len(alerts1), 1)

        # Immediate second check should NOT fire (cooldown active)
        alerts2 = mgr.check_metrics({"cpu": 95.0})
        self.assertEqual(len(alerts2), 0)

    def test_cooldown_expired_allows_re_alert(self):
        mgr = AlertManager(channels=[])
        mgr.add_rule(
            AlertRule("cpu", "above", 90.0, AlertSeverity.CRITICAL, cooldown_seconds=0)
        )

        alerts1 = mgr.check_metrics({"cpu": 95.0})
        self.assertEqual(len(alerts1), 1)

        # Cooldown is 0 seconds so it should fire again immediately
        alerts2 = mgr.check_metrics({"cpu": 95.0})
        self.assertEqual(len(alerts2), 1)


class TestAlertHistory(unittest.TestCase):
    """History retrieval and acknowledgement."""

    def setUp(self):
        self.mgr = AlertManager(channels=[])
        self.mgr.add_rule(
            AlertRule("cpu", "above", 90.0, AlertSeverity.CRITICAL, cooldown_seconds=0)
        )
        self.mgr.add_rule(
            AlertRule("mem", "above", 80.0, AlertSeverity.WARNING, cooldown_seconds=0)
        )
        self.mgr.check_metrics({"cpu": 95.0, "mem": 85.0})

    def test_history_returns_all(self):
        history = self.mgr.get_alert_history()
        self.assertEqual(len(history), 2)

    def test_history_filter_by_severity(self):
        critical = self.mgr.get_alert_history(AlertSeverity.CRITICAL)
        self.assertEqual(len(critical), 1)
        self.assertEqual(critical[0].metric, "cpu")

    def test_acknowledge_alert(self):
        self.mgr.acknowledge_alert(0)
        self.assertTrue(self.mgr._alert_history[0].acknowledged)

    def test_acknowledge_out_of_range_raises(self):
        with self.assertRaises(IndexError):
            self.mgr.acknowledge_alert(99)


class TestAlertChannels(unittest.TestCase):
    """Channel dispatch tests."""

    def test_console_alert(self):
        mgr = AlertManager(channels=[AlertChannel.CONSOLE])
        mgr.add_rule(
            AlertRule("cpu", "above", 90.0, AlertSeverity.CRITICAL, cooldown_seconds=0)
        )
        with patch("builtins.print") as mock_print:
            mgr.check_metrics({"cpu": 95.0})
            mock_print.assert_called_once()
            output = mock_print.call_args[0][0]
            self.assertIn("CRIT", output)
            self.assertIn("cpu", output)

    def test_file_alert(self):
        with tempfile.NamedTemporaryFile(
            mode="w", suffix=".log", delete=False
        ) as tmp:
            tmp_path = tmp.name

        try:
            alert = Alert(
                timestamp=datetime.now(timezone.utc),
                severity=AlertSeverity.WARNING,
                metric="memory",
                message="Memory high",
                value=85.0,
                threshold=80.0,
            )
            AlertManager._send_file_alert(alert, filepath=tmp_path)
            with open(tmp_path, "r", encoding="utf-8") as fh:
                content = fh.read()
            self.assertIn("WARNING", content)
            self.assertIn("memory", content)
            self.assertIn("85.00", content)
        finally:
            os.unlink(tmp_path)

    def test_toast_alert_non_windows_logs_warning(self):
        """On non-Windows (or mocked), toast should log a warning."""
        alert = Alert(
            timestamp=datetime.now(timezone.utc),
            severity=AlertSeverity.INFO,
            metric="test",
            message="test toast",
            value=1.0,
            threshold=0.5,
        )
        # Mock ctypes to raise AttributeError (simulating non-Windows)
        with patch.dict("sys.modules", {"ctypes": MagicMock(spec=[])}):
            # Should not raise
            AlertManager._send_toast_alert(alert)


class TestDefaultRules(unittest.TestCase):
    """get_default_rules should return a sensible set."""

    def test_default_rules_count(self):
        rules = AlertManager.get_default_rules()
        self.assertGreaterEqual(len(rules), 6)

    def test_default_rules_have_valid_conditions(self):
        for rule in AlertManager.get_default_rules():
            self.assertIn(rule.condition, ("above", "below"))

    def test_default_rules_contain_cpu_and_battery(self):
        metrics = {r.metric for r in AlertManager.get_default_rules()}
        self.assertTrue(
            any("cpu" in m for m in metrics),
            "Default rules should include a CPU metric",
        )
        self.assertTrue(
            any("battery" in m for m in metrics),
            "Default rules should include a battery metric",
        )


if __name__ == "__main__":
    unittest.main()
