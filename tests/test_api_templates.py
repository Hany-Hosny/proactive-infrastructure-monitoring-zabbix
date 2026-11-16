import importlib.util
import pathlib
import unittest

SCRIPT = pathlib.Path(__file__).parents[1] / "scripts" / "configure-zabbix-api.py"
SPEC = importlib.util.spec_from_file_location("configure_zabbix_api", SCRIPT)
MODULE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(MODULE)


class TemplateSpecTests(unittest.TestCase):
    def test_all_lab_roles_have_service_and_heartbeat_triggers(self):
        specs = MODULE.template_specs()
        for role in ("db", "memcached", "rabbitmq", "tomcat", "nginx"):
            template = specs[f"Workshop service {role}"]
            self.assertIn("service_item", template)
            self.assertIn("service_trigger", template)
            self.assertIn("agent_trigger", template)

    def test_time_drift_threshold_is_five_minutes(self):
        self.assertIn("5m", MODULE.template_specs()[MODULE.TIME_TEMPLATE]["trigger"]["expression"])


if __name__ == "__main__":
    unittest.main()
