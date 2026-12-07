package local.aero.labusb;

import java.util.Arrays;

public final class UdpPacketTest {
    public static void main(String[] args) {
        UdpPacket request = new UdpPacket(0xc0a80415, UdpPacket.T6, 41230, 8080, new byte[]{0x42, 0x76});
        byte[] wire = request.reply(new byte[]{0x55, 0x00});
        UdpPacket reply = UdpPacket.parse(wire, wire.length);
        if (reply == null || reply.sourcePort != 8080 || reply.destinationPort != 41230 ||
                reply.source != UdpPacket.T6 || reply.destination != request.source ||
                !Arrays.equals(reply.payload, new byte[]{0x55, 0x00}))
            throw new AssertionError("Invalid UDP/IP reply");
        int checksum = 0;
        for (int i = 0; i < 20; i += 2) checksum += ((wire[i] & 255) << 8) | (wire[i + 1] & 255);
        while (checksum > 65535) checksum = (checksum & 65535) + (checksum >>> 16);
        if (checksum != 65535 || UdpPacket.parse(wire, wire.length - 1) != null)
            throw new AssertionError("Invalid checksum or length validation");
        wire[6] = 0x20;
        if (UdpPacket.parse(wire, wire.length) != null) throw new AssertionError("Fragment accepted");
        System.out.println("OK: synthetic ports, addresses, body, IPv4 checksum and input validation.");
    }
}
