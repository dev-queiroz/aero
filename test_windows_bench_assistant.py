import re
import unittest
from pathlib import Path


ROOT = Path(__file__).parent


def executable_powershell(path):
    source = path.read_text(encoding="utf-8")
    source = re.sub(r"<#.*?#>", "", source, flags=re.S)
    return "\n".join(line.split("#", 1)[0] for line in source.splitlines()).lower()


class WindowsBenchAssistantPolicyTests(unittest.TestCase):
    def test_assistant_is_passive_and_does_not_change_network_state(self):
        source = executable_powershell(ROOT / "assistente_bancada_windows.ps1")
        self.assertNotRegex(source, r"(?im)^\s*(?:set|new|remove)-(?:net|dns|route|firewall)")
        for forbidden in ("set-netadapter", "set-netipaddress", "set-dnsclient",
                          "new-netroute", "remove-netroute", "new-netfirewallrule",
                          "remove-netfirewallrule", "-aovivo", "start-udp", "sendto("):
            self.assertNotIn(forbidden, source)
        self.assertIn("networkconfigurationchanged = $false", source)
        self.assertIn("motorcommandsenabled = $false", source)

    def test_assistant_refuses_existing_evidence_and_only_opens_saved_studio_capture(self):
        source = executable_powershell(ROOT / "assistente_bancada_windows.ps1")
        self.assertIn("pasta de evidências não está vazia", source)
        self.assertIn("studiogravado exige", source)
        self.assertNotRegex(source, r"(?im)^\s*start-process.*-aovivo")


if __name__ == "__main__":
    unittest.main()
