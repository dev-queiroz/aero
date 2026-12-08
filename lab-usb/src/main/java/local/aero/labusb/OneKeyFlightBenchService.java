package local.aero.labusb;

import android.app.Notification;
import android.app.NotificationChannel;
import android.app.NotificationManager;
import android.app.Service;
import android.content.Intent;
import android.os.IBinder;
import android.os.SystemClock;
import android.util.Log;
import java.io.File;
import java.io.FileOutputStream;
import java.net.DatagramPacket;
import java.net.DatagramSocket;
import java.net.InetAddress;
import java.nio.charset.StandardCharsets;

/** One-shot test of the vendor takeOneKeyFly flag with neutral axes and a hard time bound. */
public final class OneKeyFlightBenchService extends Service {
    private static final String TAG = "AERO-ONEKEY-TEST";
    // WiFi_CAM clears its one-key flag only after its counter becomes > 50.
    private static final int COUNT = ControlFrame.ONE_KEY_FLAG_FRAMES;
    private static final long PERIOD_NS = 20_000_000L;

    @Override public int onStartCommand(Intent intent, int flags, int id) {
        getSystemService(NotificationManager.class).createNotificationChannel(
                new NotificationChannel("aero-onekey", "AERO teste OneKeyFlight",
                        NotificationManager.IMPORTANCE_HIGH));
        startForeground(3, new Notification.Builder(this, "aero-onekey")
                .setSmallIcon(android.R.drawable.stat_sys_warning)
                .setContentTitle("AERO: teste OneKeyFlight limitado a 1 segundo").build());
        new Thread(this::sendOnce, "aero-onekey-bench").start();
        return START_NOT_STICKY;
    }

    private void sendOnce() {
        File consumed = getFileStreamPath("one-key-flight-test-v2-consumed");
        DatagramSocket socket = null;
        int flagged = 0;
        boolean clearSent = false;
        boolean claimed = false;
        long started = SystemClock.elapsedRealtimeNanos();
        String errorText = "";
        try {
            if (!OneShotGate.claim(consumed)) throw new IllegalStateException("one-shot already consumed");
            claimed = true;
            InetAddress drone = InetAddress.getByName("192.168.4.153");
            try {
                socket = new DatagramSocket();
                socket.connect(drone, 8090);
                String local = socket.getLocalAddress().getHostAddress();
                if (!"192.168.4.100".equals(local))
                    throw new IllegalStateException("refusing non-T6 route; local address=" + local);

                byte[] neutral = ControlFrame.neutralStartup();
                socket.send(new DatagramPacket(neutral, neutral.length));
                Thread.sleep(20L);
                long flagStart = SystemClock.elapsedRealtimeNanos();
                byte[] fly = ControlFrame.oneKeyFlyFlag();
                for (int i = 0; i < COUNT; i++) {
                    waitUntil(flagStart + i * PERIOD_NS);
                    socket.send(new DatagramPacket(fly, fly.length));
                    flagged++;
                }
                waitUntil(flagStart + COUNT * PERIOD_NS);
                socket.send(new DatagramPacket(neutral, neutral.length));
                clearSent = true;
            } finally { if (socket != null) socket.close(); }
        } catch (Exception error) {
            errorText = error.toString();
            if (flagged > 0) {
                DatagramSocket clearSocket = null;
                try {
                    clearSocket = new DatagramSocket();
                    clearSocket.connect(InetAddress.getByName("192.168.4.153"), 8090);
                    if (!"192.168.4.100".equals(clearSocket.getLocalAddress().getHostAddress()))
                        throw new IllegalStateException("refusing non-T6 route for neutral clear");
                    byte[] neutral = ControlFrame.neutralStartup();
                    clearSocket.send(new DatagramPacket(neutral, neutral.length));
                    clearSent = true;
                } catch (Exception clearError) {
                    errorText += "; neutral clear failed: " + clearError;
                } finally {
                    if (clearSocket != null) clearSocket.close();
                }
            }
            Log.e(TAG, "one-key test stopped after " + flagged + " flagged frames", error);
        }
        long elapsedMs = (SystemClock.elapsedRealtimeNanos() - started) / 1_000_000L;
        String resultName = claimed ? "one-key-flight-test-v2.json" :
                "one-key-flight-test-v2-blocked-" + System.currentTimeMillis() + ".json";
        File resultFile = getFileStreamPath(resultName);
        if (claimed && resultFile.exists()) resultFile = getFileStreamPath(
                "one-key-flight-test-v2-extra-" + System.currentTimeMillis() + ".json");
        try (FileOutputStream out = new FileOutputStream(resultFile, false)) {
            String record = "{\"flagged_frames\":" + flagged + ",\"clear_frame_sent\":" +
                    clearSent + ",\"elapsed_ms\":" + elapsedMs +
                    ",\"destination\":\"192.168.4.153:8090\",\"flag_byte6\":1,\"error\":\"" +
                    errorText.replace("\\", "\\\\").replace("\"", "\\\"") + "\"}\n";
            out.write(record.getBytes(StandardCharsets.UTF_8));
        } catch (Exception error) { Log.e(TAG, "could not persist test result", error); }
        stopSelf();
    }

    private static void waitUntil(long due) throws InterruptedException {
        long remaining;
        while ((remaining = due - SystemClock.elapsedRealtimeNanos()) > 0) {
            Thread.sleep(remaining / 1_000_000L, (int) (remaining % 1_000_000L));
        }
    }

    @Override public IBinder onBind(Intent intent) { return null; }
}
