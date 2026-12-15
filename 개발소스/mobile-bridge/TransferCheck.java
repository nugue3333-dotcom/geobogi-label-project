package com.geoboki.labeldesigner;
import java.net.Socket;
import java.nio.file.*;
public class TransferCheck {
    public static void main(String[] args) throws Exception {
        try (Socket peer = new Socket("127.0.0.1", Integer.parseInt(args[0]))) {
            peer.setSoTimeout(8000);
            PcTransfer.exchange(peer, args[1], Files.readString(Path.of(args[2])));
        }
    }
}
