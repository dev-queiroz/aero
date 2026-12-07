package local.aero.labusb;

import android.app.Notification;
import android.app.NotificationChannel;
import android.app.NotificationManager;
import android.content.Intent;
import android.net.VpnService;
import android.os.ParcelFileDescriptor;
import android.provider.Settings;
import android.util.Log;
import java.io.File;
import java.io.FileInputStream;
import java.io.FileOutputStream;
import java.io.PrintWriter;
import java.nio.ByteBuffer;
import java.util.Arrays;
import java.util.concurrent.Executors;
import java.util.concurrent.ScheduledExecutorService;
import java.util.concurrent.TimeUnit;
import org.json.JSONObject;

public final class LabVpn extends VpnService {
    private static final String APP = "com.tzh.wifi.wificam.activity";
    private static final byte[] PROFILE = {0x55, 0, 2, 0, 0, 0, 2, (byte) 0x99};
    private final ScheduledExecutorService clock = Executors.newSingleThreadScheduledExecutor();
    private ParcelFileDescriptor tunnel;
    private PrintWriter log;
    private FileOutputStream output;
    private UdpPacket active;
    private byte[][] images;
    private int frame, camera;

    @Override public int onStartCommand(Intent intent, int flags, int id) {
        if (tunnel != null) return START_NOT_STICKY;
        getSystemService(NotificationManager.class).createNotificationChannel(
                new NotificationChannel("aero", "AERO USB", NotificationManager.IMPORTANCE_LOW));
        startForeground(1, new Notification.Builder(this, "aero")
                .setSmallIcon(android.R.drawable.stat_sys_warning)
                .setContentTitle("AERO USB: tráfego descartado ou simulado localmente").build());
        try {
            if (Settings.Global.getInt(getContentResolver(), Settings.Global.AIRPLANE_MODE_ON, 0) != 1)
                throw new IllegalStateException("Modo avião obrigatório");
            try (var first = getAssets().open("camera1.jpg"); var second = getAssets().open("camera2.jpg")) {
                images = new byte[][] {first.readAllBytes(), second.readAllBytes()};
            }
            log = new PrintWriter(new File(getFilesDir(), "servidor.jsonl"), "UTF-8");
            tunnel = new Builder().setSession("AERO USB isolado").setMtu(1500).setBlocking(true)
                    .addAddress("192.168.4.21", 32).addAddress("fd42:4145:524f::21", 128)
                    .addRoute("0.0.0.0", 0).addRoute("::", 0)
                    .addAllowedApplication(APP).setUnderlyingNetworks(new android.net.Network[0])
                    .establish();
            if (tunnel == null) throw new IllegalStateException("VPN sem consentimento");
            output = new FileOutputStream(tunnel.getFileDescriptor());
            try (var ready = new PrintWriter(new File(getFilesDir(), "pronto"))) { ready.println("ready"); }
            new Thread(this::receive, "aero-tun").start();
            clock.scheduleAtFixedRate(this::video, 0, 100, TimeUnit.MILLISECONDS);
            clock.schedule(() -> { stopSelf(); }, 150, TimeUnit.SECONDS);
        } catch (Exception error) {
            Log.e("AERO-LAB", "VPN preparation failed", error);
            stopSelf();
        }
        return START_NOT_STICKY;
    }

    private void receive() {
        try (var input = new FileInputStream(tunnel.getFileDescriptor())) {
            byte[] bytes = new byte[65535];
            for (int length; (length = input.read(bytes)) >= 0;) {
                if (length == 0) continue;
                UdpPacket packet = UdpPacket.parse(bytes, length);
                if (packet == null) record("blocked_ip", null, Arrays.copyOf(bytes, length));
                else accept(packet);
            }
        } catch (Exception error) {
            if (tunnel != null) Log.e("AERO-LAB", "TUN read ended", error);
        }
        stopSelf();
    }

    private synchronized void accept(UdpPacket packet) throws Exception {
        boolean expected = packet.destination == UdpPacket.T6 &&
                (packet.destinationPort == 8080 || packet.destinationPort == 8090);
        record(expected ? "rx" : "blocked_udp", packet, packet.payload);
        if (!expected || packet.destinationPort != 8080 || packet.payload.length != 2 ||
                packet.payload[0] != 0x42) return;
        if (packet.payload[1] == 0x76 && (active == null || active.sourcePort == packet.sourcePort)) {
            active = packet;
            emit(PROFILE);
        } else if (active != null && active.sourcePort == packet.sourcePort) {
            if (packet.payload[1] == 0x79) camera = 1 - camera;
            if (packet.payload[1] == 0x77) active = null;
        }
    }

    private synchronized void video() {
        if (active == null) return;
        try {
            byte[] jpeg = images[camera];
            int count = (jpeg.length + 1099) / 1100;
            frame++;
            for (int i = 0; i < count; i++) {
                int length = Math.min(1100, jpeg.length - i * 1100);
                byte[] body = ByteBuffer.allocate(length + 8).putShort((short) frame)
                        .put((byte) 0).put((byte) (camera + 1)).putShort((short) i)
                        .putShort((short) count).put(jpeg, i * 1100, length).array();
                emit(body);
            }
        } catch (Exception error) {
            Log.e("AERO-LAB", "Video fixture ended", error);
            stopSelf();
        }
    }

    private void emit(byte[] payload) throws Exception {
        output.write(active.reply(payload));
        record("tx", active, payload);
    }

    private synchronized void record(String direction, UdpPacket packet, byte[] payload) throws Exception {
        if (log == null) return;
        StringBuilder hex = new StringBuilder(payload.length * 2);
        char[] digits = "0123456789abcdef".toCharArray();
        for (byte b : payload) hex.append(digits[(b & 255) >>> 4]).append(digits[b & 15]);
        JSONObject row = new JSONObject().put("unix", System.currentTimeMillis() / 1000.0)
                .put("direction", direction).put("hex", hex.toString()).put("size", payload.length);
        row.put("server_ip", packet == null ? "" : UdpPacket.address(packet.destination))
                .put("server_port", packet == null ? 0 : packet.destinationPort)
                .put("peer_ip", packet == null ? "" : UdpPacket.address(packet.source))
                .put("peer_port", packet == null ? 0 : packet.sourcePort);
        log.println(row);
        log.flush();
    }

    @Override public void onRevoke() { stopSelf(); }

    @Override public synchronized void onDestroy() {
        clock.shutdownNow();
        active = null;
        try { if (tunnel != null) tunnel.close(); } catch (Exception ignored) {}
        tunnel = null;
        new File(getFilesDir(), "pronto").delete();
        if (log != null) log.close();
        log = null;
        super.onDestroy();
    }
}
