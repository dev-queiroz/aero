package local.aero.labusb;

/** One captured T6-vendor control frame, with only its tested low-throttle field set. */
final class ControlFrame {
    static final int ONE_KEY_FLAG_FRAMES = 51;
    private ControlFrame() {}

    static byte[] testPulse() {
        return frame((byte) 0x26);
    }

    static byte[] neutralStartup() {
        return frame((byte) 0x80, (byte) 0);
    }

    static byte[] oneKeyFlyFlag() {
        return frame((byte) 0x80, (byte) 1);
    }

    private static byte[] frame(byte throttle) {
        return frame(throttle, (byte) 0);
    }

    private static byte[] frame(byte throttle, byte flags) {
        byte[] frame = new byte[20];
        frame[0] = 0x66;
        frame[1] = 0x14;
        frame[2] = (byte) 0x80; // roll neutral
        frame[3] = (byte) 0x80; // pitch neutral
        frame[4] = throttle;
        frame[5] = (byte) 0x80; // yaw neutral
        frame[6] = flags;
        int xor = 0;
        for (int i = 2; i <= 17; i++) xor ^= frame[i] & 0xff;
        frame[18] = (byte) xor;
        frame[19] = (byte) 0x99;
        return frame;
    }
}
