package local.aero.labusb;

import java.io.File;
import java.io.IOException;

/** Atomic local gate for actions that must never repeat after app restart. */
final class OneShotGate {
    private OneShotGate() {}

    static boolean claim(File marker) throws IOException {
        File parent = marker.getParentFile();
        if (parent != null && !parent.exists() && !parent.mkdirs() && !parent.isDirectory())
            throw new IOException("could not create marker directory");
        return marker.createNewFile();
    }
}
