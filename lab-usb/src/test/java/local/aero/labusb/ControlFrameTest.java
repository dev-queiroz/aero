package local.aero.labusb;

import java.io.File;

public final class ControlFrameTest {
    public static void main(String[] args) {
        byte[] packet = ControlFrame.testPulse();
        if (packet.length != 20 || (packet[0] & 255) != 0x66 ||
                (packet[1] & 255) != 0x14 || (packet[4] & 255) != 0x26 ||
                (packet[6] & 255) != 0 || (packet[18] & 255) != 0xa6 ||
                (packet[19] & 255) != 0x99) throw new AssertionError("unexpected command");
        int xor = 0;
        for (int i = 2; i <= 17; i++) xor ^= packet[i] & 255;
        if (xor != 0xa6) throw new AssertionError("checksum mismatch");
        byte[] neutral = ControlFrame.neutralStartup();
        if ((neutral[4] & 255) != 0x80 || (neutral[18] & 255) != 0 ||
                (neutral[6] & 255) != 0) throw new AssertionError("startup must remain neutral");
        byte[] oneKeyFly = ControlFrame.oneKeyFlyFlag();
        if ((oneKeyFly[2] & 255) != 0x80 || (oneKeyFly[3] & 255) != 0x80 ||
                (oneKeyFly[4] & 255) != 0x80 || (oneKeyFly[5] & 255) != 0x80 ||
                (oneKeyFly[6] & 255) != 1 || (oneKeyFly[18] & 255) != 1)
            throw new AssertionError("one-key flight flag/checksum mismatch");
        if (ControlFrame.ONE_KEY_FLAG_FRAMES != 51)
            throw new AssertionError("vendor one-key action should remain flagged for 51 frames");
        try {
            File dir = new File(System.getProperty("java.io.tmpdir"), "aero-one-shot-test-" + System.nanoTime());
            File marker = new File(dir, "consumed");
            if (!OneShotGate.claim(marker)) throw new AssertionError("first one-shot claim should succeed");
            if (OneShotGate.claim(marker)) throw new AssertionError("repeated one-shot claim must fail");
            if (!marker.exists()) throw new AssertionError("one-shot marker must persist");
            marker.delete();
            dir.delete();
        } catch (java.io.IOException error) { throw new AssertionError(error); }
    }
}
