package local.aero.labusb;

import android.app.Notification;
import android.app.NotificationChannel;
import android.app.NotificationManager;
import android.app.Service;
import android.content.Intent;
import android.net.ConnectivityManager;
import android.net.Network;
import android.net.NetworkCapabilities;
import android.net.LinkProperties;
import android.net.RouteInfo;
import android.os.IBinder;
import android.util.Log;
import java.io.DataInputStream;
import java.io.DataOutputStream;
import java.net.DatagramPacket;
import java.net.DatagramSocket;
import java.net.InetAddress;
import java.net.InetSocketAddress;
import java.net.Socket;
import java.net.SocketTimeoutException;
import java.util.concurrent.atomic.AtomicBoolean;
import java.util.concurrent.atomic.AtomicLong;

/**
 * Android Wi-Fi (T6 UDP/8080) <-> ADB reverse USB TCP relay.
 * Strict command allowlist: Bv, By, Bw. No control/flight port exists here.
 */
public final class UdpBridgeService extends Service {
    private static final String TAG = "AERO-VIDEO-BRIDGE";
    private static final int MAX_DATAGRAM = 65507;
    private final AtomicBoolean active = new AtomicBoolean(false);
    private Thread worker;
    private volatile Socket stream;
    private volatile DatagramSocket video;
    private final AtomicLong udpPackets = new AtomicLong();
    private final AtomicLong udpBytes = new AtomicLong();

    @Override public int onStartCommand(Intent intent, int flags, int startId) {
        if (active.get()) return START_NOT_STICKY;
        int port = intent == null ? 47808 : intent.getIntExtra("port", 47808);
        String drone = intent == null ? "192.168.4.153" :
                intent.getStringExtra("drone");
        if (drone == null) drone = "192.168.4.153";
        if (port < 1024 || port > 65535 || !"192.168.4.153".equals(drone)) {
            Log.e(TAG, "رفض نطاق relay غير مسموح");
            stopSelf();
            return START_NOT_STICKY;
        }
        NotificationManager manager = getSystemService(NotificationManager.class);
        manager.createNotificationChannel(new NotificationChannel("aero-video", "AERO video relay",
                NotificationManager.IMPORTANCE_LOW));
        startForeground(2, new Notification.Builder(this, "aero-video")
                .setSmallIcon(android.R.drawable.stat_sys_upload)
                .setContentTitle("AERO: relay somente de vídeo UDP/8080")
                .setContentText("ADB/USB ⇄ Wi-Fi do T6; comandos de voo bloqueados").build());
        active.set(true);
        final int relayPort = port;
        worker = new Thread(() -> relay(relayPort), "AERO-UDP8080-relay");
        worker.start();
        return START_NOT_STICKY;
    }

    private void relay(int port) {
        try {
            InetAddress drone = InetAddress.getByName("192.168.4.153");
            DatagramSocket udp = new DatagramSocket(null);
            video = udp;
            udp.setReceiveBufferSize(1024 * 1024);
            udp.setSoTimeout(300);
            // Give DatagramSocket a concrete local bind before associating its
            // route with the T6 Wi-Fi Network. Some Android builds otherwise
            // auto-bind on first send after Network.bindSocket and report
            // "already bound" from DatagramSocket.send(). Port 0 is ephemeral
            // and does not modify device-wide routing or expose a listener.
            udp.bind(new InetSocketAddress(0));
            Network wifi = findT6Wifi(drone);
            if (wifi == null) throw new IllegalStateException("Wi-Fi do T6 sem rota local observável");
            wifi.bindSocket(udp); // Per-socket binding only; does not change Android routing.
            Socket tcp = connectToHost(port);
            stream = tcp;
            tcp.setTcpNoDelay(true);
            tcp.setSoTimeout(300);
            DataInputStream input = new DataInputStream(tcp.getInputStream());
            DataOutputStream output = new DataOutputStream(tcp.getOutputStream());
            Log.i(TAG, "relay connected; UDP destination pinned to T6:8080");
            Thread receiver = new Thread(() -> forwardDatagrams(udp, drone, output),
                    "AERO-UDP8080-rx");
            receiver.start();
            while (active.get()) {
                try {
                    int size = input.readUnsignedShort();
                    if (size < 1 || size > 32) throw new IllegalArgumentException("request length out of bounds");
                    byte[] command = new byte[size];
                    input.readFully(command);
                    if (!allowed(command)) {
                        Log.w(TAG, "blocked non-video request length=" + size);
                        continue;
                    }
                    sendUdp(udp, drone, command);
                    Log.i(TAG, "video request forwarded: " + new String(command, "US-ASCII"));
                } catch (SocketTimeoutException ignored) { }
                catch (java.io.EOFException closedByHost) { break; }
            }
            receiver.interrupt();
        } catch (Exception error) {
            if (active.get()) Log.e(TAG, "video relay stopped", error);
        } finally {
            active.set(false);
            closeQuietly(stream);
            closeQuietly(video);
            stopForeground(STOP_FOREGROUND_REMOVE);
            stopSelf();
        }
    }

    private Socket connectToHost(int port) throws Exception {
        Exception last = null;
        for (int attempt = 0; attempt < 60 && active.get(); attempt++) {
            try {
                return new Socket("127.0.0.1", port); // Connected to Linux through adb reverse.
            } catch (java.io.IOException error) {
                last = error;
                Thread.sleep(500);
            }
        }
        throw last == null ? new java.io.IOException("relay stopped before USB connection") : last;
    }

    private Network findT6Wifi(InetAddress drone) {
        ConnectivityManager connectivity = getSystemService(ConnectivityManager.class);
        for (Network network : connectivity.getAllNetworks()) {
            NetworkCapabilities caps = connectivity.getNetworkCapabilities(network);
            if (caps == null || !caps.hasTransport(NetworkCapabilities.TRANSPORT_WIFI)) continue;
            LinkProperties props = connectivity.getLinkProperties(network);
            if (props == null) continue;
            for (RouteInfo route : props.getRoutes()) {
                if (route.getDestination().contains(drone)) return network;
            }
        }
        return null;
    }

    private void forwardDatagrams(DatagramSocket udp, InetAddress drone, DataOutputStream output) {
        byte[] buffer = new byte[MAX_DATAGRAM];
        long windowStart = System.nanoTime();
        long windowPackets = 0, windowBytes = 0, windowMax = 0, windowForwardMs = 0;
        while (active.get() && !Thread.currentThread().isInterrupted()) {
            DatagramPacket packet = new DatagramPacket(buffer, buffer.length);
            try {
                udp.receive(packet);
                if (!drone.equals(packet.getAddress()) || packet.getPort() != 8080) {
                    Log.w(TAG, "discarded UDP source=" + packet.getAddress() + ":" + packet.getPort());
                    continue;
                }
                long writeStart = System.nanoTime();
                synchronized (output) {
                    output.writeShort(packet.getLength());
                    output.write(packet.getData(), packet.getOffset(), packet.getLength());
                    output.flush();
                }
                long writeMs = (System.nanoTime() - writeStart) / 1_000_000;
                udpPackets.incrementAndGet();
                udpBytes.addAndGet(packet.getLength());
                windowPackets++; windowBytes += packet.getLength();
                windowMax = Math.max(windowMax, packet.getLength());
                windowForwardMs = Math.max(windowForwardMs, writeMs);
                long now = System.nanoTime();
                if (now - windowStart >= 5_000_000_000L) {
                    Log.i(TAG, "video stats udp_packets=" + udpPackets.get() +
                            " udp_bytes=" + udpBytes.get() + " window_packets=" + windowPackets +
                            " window_bytes=" + windowBytes + " max_datagram=" + windowMax +
                            " max_tcp_forward_ms=" + windowForwardMs +
                            " socket_rcvbuf=" + udp.getReceiveBufferSize());
                    windowStart = now; windowPackets = windowBytes = windowMax = windowForwardMs = 0;
                }
            } catch (SocketTimeoutException ignored) {
            } catch (Exception error) {
                if (active.get()) Log.e(TAG, "UDP receive/forward error", error);
                active.set(false);
            }
        }
    }

    private static boolean allowed(byte[] data) {
        return data.length == 2 && data[0] == 'B' &&
                (data[1] == 'v' || data[1] == 'y' || data[1] == 'w');
    }

    private static void sendUdp(DatagramSocket socket, InetAddress drone, byte[] data) throws Exception {
        if (!allowed(data)) throw new SecurityException("video request allowlist blocked payload");
        socket.send(new DatagramPacket(data, data.length, drone, 8080));
    }

    private static void closeQuietly(java.io.Closeable closeable) {
        if (closeable != null) try { closeable.close(); } catch (Exception ignored) { }
    }
    private static void closeQuietly(DatagramSocket socket) {
        if (socket != null) socket.close();
    }

    @Override public void onDestroy() {
        active.set(false);
        closeQuietly(stream);
        closeQuietly(video);
        super.onDestroy();
    }

    @Override public IBinder onBind(Intent intent) { return null; }
}
