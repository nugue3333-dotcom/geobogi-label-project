package com.geoboki.labeldesigner;

import java.io.*;
import java.net.*;
import java.nio.charset.StandardCharsets;
import java.security.*;
import java.util.Locale;
import javax.crypto.*;
import javax.crypto.spec.*;

final class PcTransfer {
    static final int PORT = 49173;
    static final int MAX = 512 * 1024;

    static String normalize(String input) {
        String code = input.replace("-", "").replace(" ", "").toUpperCase(Locale.ROOT);
        if (!code.matches("[A-Z2-7]{16}")) throw new IllegalArgumentException("PC의 16자리 연결 코드를 확인하세요.");
        return code;
    }

    static void send(String host, String code, String content) throws Exception {
        if (!host.matches("[0-9]{1,3}(\\.[0-9]{1,3}){3}") || !InetAddress.getByName(host).isSiteLocalAddress())
            throw new IllegalArgumentException("PC의 사설 IPv4 주소를 입력하세요.");
        try (Socket socket = new Socket()) {
            socket.connect(new InetSocketAddress(host, PORT), 6000);
            socket.setSoTimeout(10000);
            exchange(socket, code, content);
        }
    }

    static void exchange(Socket socket, String code, String content) throws Exception {
        SecretKeySpec key = new SecretKeySpec(MessageDigest.getInstance("SHA-256")
                .digest(normalize(code).getBytes(StandardCharsets.US_ASCII)), "AES");
        Cipher cipher = Cipher.getInstance("AES/GCM/NoPadding");
        cipher.init(Cipher.ENCRYPT_MODE, key);
        byte[] nonce = cipher.getIV();
        if (nonce.length != 12) throw new IOException("암호화 초기화 오류");
        byte[] ciphertext = cipher.doFinal(content.getBytes(StandardCharsets.UTF_8));
        if (ciphertext.length + 12 > MAX) throw new IOException("전송할 도안이 너무 큽니다.");
        DataOutputStream out = new DataOutputStream(socket.getOutputStream());
        out.writeInt(ciphertext.length + 12);
        out.write(nonce);
        out.write(ciphertext);
        out.flush();
        byte[] proof = new byte[32];
        new DataInputStream(socket.getInputStream()).readFully(proof);
        Mac mac = Mac.getInstance("HmacSHA256");
        mac.init(new SecretKeySpec(key.getEncoded(), "HmacSHA256"));
        mac.update(nonce);
        if (!MessageDigest.isEqual(proof, mac.doFinal(ciphertext))) throw new IOException("PC 수신 확인 실패");
    }
}
