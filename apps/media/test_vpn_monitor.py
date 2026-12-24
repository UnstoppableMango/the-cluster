import importlib.util
import pathlib
import unittest

spec = importlib.util.spec_from_file_location(
	"vpn_monitor", pathlib.Path(__file__).with_name("vpn-monitor.py")
)
monitor = importlib.util.module_from_spec(spec)
spec.loader.exec_module(monitor)

HOME = "203.0.113.7"
QBIT = {"app": "qbittorrent", "country": "Canada", "portForward": True}
PLAIN = {"app": "prowlarr", "country": "Canada"}
EXIT = {"public_ip": "198.51.100.2", "country": "Canada"}


class VerdictTest(unittest.TestCase):
	def test_healthy(self):
		self.assertEqual(monitor.verdict(QBIT, HOME, EXIT, {"port": 5914})[0], "ok")
		self.assertEqual(monitor.verdict(PLAIN, HOME, EXIT, None)[0], "ok")

	def test_home_ip_is_a_leak(self):
		status, reason = monitor.verdict(QBIT, HOME, {**EXIT, "public_ip": HOME}, {"port": 1})
		self.assertEqual(status, "leak")
		self.assertNotIn(HOME, reason)

	def test_down(self):
		cases = {
			"no exit IP": (QBIT, {"public_ip": ""}, {"port": 1}),
			"wrong country": (QBIT, {**EXIT, "country": "Germany"}, {"port": 1}),
			"no forwarded port": (QBIT, EXIT, {"port": 0}),
		}
		for name, (tunnel, public, port) in cases.items():
			with self.subTest(name):
				self.assertEqual(monitor.verdict(tunnel, HOME, public, port)[0], "down")


if __name__ == "__main__":
	unittest.main()
