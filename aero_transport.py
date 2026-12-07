"""Communication boundary. New control code gets only the explicit loopback adapter."""

from collections import deque


class LoopbackTransport:
    source = "SIMULATED_LOOPBACK"

    def __init__(self):
        self.received = deque()

    def send(self, payload):
        data = bytes(payload)
        self.received.append(data)
        return data

    def receive(self):
        return self.received.popleft() if self.received else None


class PhysicalTransport:
    """Intentionally unavailable: the simulator has no physical transport adapter."""

    source = "PHYSICAL_DISABLED"

    def send(self, payload):
        raise RuntimeError("Physical transport is disabled in AERO Control Center")

    def receive(self):
        raise RuntimeError("Physical transport is disabled in AERO Control Center")
