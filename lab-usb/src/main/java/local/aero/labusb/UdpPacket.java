package local.aero.labusb;

import java.nio.ByteBuffer;
import java.util.Arrays;

final class UdpPacket {
    static final int T6 = 0xc0a80499;
    final int source, destination, sourcePort, destinationPort;
    final byte[] payload;

    UdpPacket(int source, int destination, int sourcePort, int destinationPort, byte[] payload) {
        this.source = source;
        this.destination = destination;
        this.sourcePort = sourcePort;
        this.destinationPort = destinationPort;
        this.payload = payload;
    }

    static UdpPacket parse(byte[] bytes, int length) {
        if (length < 28 || bytes[0] >>> 4 != 4) return null;
        ByteBuffer buffer = ByteBuffer.wrap(bytes);
        int header = (bytes[0] & 15) * 4;
        int total = buffer.getShort(2) & 65535;
        if (header < 20 || total > length || total < header + 8 ||
                bytes[9] != 17 || (buffer.getShort(6) & 0x3fff) != 0) return null;
        int udpSize = buffer.getShort(header + 4) & 65535;
        if (udpSize < 8 || header + udpSize > total) return null;
        return new UdpPacket(buffer.getInt(12), buffer.getInt(16),
                buffer.getShort(header) & 65535, buffer.getShort(header + 2) & 65535,
                Arrays.copyOfRange(bytes, header + 8, header + udpSize));
    }

    byte[] reply(byte[] data) {
        ByteBuffer buffer = ByteBuffer.allocate(28 + data.length);
        buffer.put((byte) 0x45).put((byte) 0).putShort((short) buffer.capacity());
        buffer.putInt(0).put((byte) 64).put((byte) 17).putShort((short) 0);
        buffer.putInt(destination).putInt(source);
        buffer.putShort((short) destinationPort).putShort((short) sourcePort);
        buffer.putShort((short) (8 + data.length)).putShort((short) 0).put(data);
        int sum = 0;
        for (int offset = 0; offset < 20; offset += 2) sum += buffer.getShort(offset) & 65535;
        while ((sum >>> 16) != 0) sum = (sum & 65535) + (sum >>> 16);
        buffer.putShort(10, (short) ~sum);
        return buffer.array();
    }

    static String address(int value) {
        return (value >>> 24) + "." + ((value >>> 16) & 255) + "." +
                ((value >>> 8) & 255) + "." + (value & 255);
    }
}
