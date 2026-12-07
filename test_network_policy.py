import unittest
from pathlib import Path


ROOT = Path(__file__).parent


class WindowsNetworkPolicyTests(unittest.TestCase):
    def test_diagnostic_script_contains_no_network_mutation_commands(self):
        source = (ROOT / "diagnosticar_rede_windows.ps1").read_text(encoding="utf-8").lower()
        for forbidden in ("set-netip", "set-dnsclient", "new-netroute", "remove-netroute",
                          "netsh.exe interface ipv4 set", "disable-netadapter"):
            self.assertNotIn(forbidden, source)

    def test_restore_script_requires_an_explicit_snapshot(self):
        source = (ROOT / "restaurar_rede_windows.ps1").read_text(encoding="utf-8").lower()
        self.assertIn("mandatory", source)
        self.assertIn("restaurar", source)
        self.assertIn("-estado", source)


if __name__ == "__main__":
    unittest.main()
