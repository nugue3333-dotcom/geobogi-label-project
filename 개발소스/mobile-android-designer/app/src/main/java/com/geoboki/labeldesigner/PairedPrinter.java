package com.geoboki.labeldesigner;

import android.bluetooth.BluetoothAdapter;
import android.bluetooth.BluetoothDevice;
import android.bluetooth.BluetoothSocket;
import java.io.IOException;
import java.io.OutputStream;
import java.nio.charset.Charset;
import java.util.*;
import java.util.concurrent.*;

/** Only bonded Classic serial printers. No discovery or silent network fallback. */
final class PairedPrinter {
    static final String PERMISSION = "android.permission.BLUETOOTH_CONNECT";
    private static final UUID SPP = UUID.fromString("00001101-0000-1000-8000-00805f9b34fb");

    static Map<String,String> devices() {
        BluetoothAdapter radio = BluetoothAdapter.getDefaultAdapter();
        if (radio == null || !radio.isEnabled())
            throw new IllegalStateException("블루투스가 지원되는 기기에서 블루투스를 켜세요.");
        Map<String,String> result = new TreeMap<>();
        for (BluetoothDevice device : radio.getBondedDevices()) {
            if (device.getType() != BluetoothDevice.DEVICE_TYPE_LE)
                result.put(device.getAddress(), device.getName() + " · " + device.getAddress());
        }
        if (result.isEmpty()) throw new IllegalStateException("휴대폰 설정에서 블루투스 SPP 프린터와 먼저 페어링하세요.");
        return result;
    }

    static void transfer(String address, RenderedCommand command) throws IOException {
        if (!devices().containsKey(address)) throw new IOException("페어링한 프린터를 다시 선택하세요.");
        BluetoothDevice device = BluetoothAdapter.getDefaultAdapter().getRemoteDevice(address);
        try (BluetoothSocket socket = device.createRfcommSocketToServiceRecord(SPP)) {
            ScheduledExecutorService timer = Executors.newSingleThreadScheduledExecutor();
            try {
                ScheduledFuture<?> deadline = timer.schedule(() -> {
                    socket.close();
                    return null;
                }, 20, TimeUnit.SECONDS);
                socket.connect();
                if (command != null) {
                    OutputStream out = socket.getOutputStream();
                    out.write(command.command.getBytes(Charset.forName(command.charsetName)));
                    out.flush();
                }
                if (!deadline.cancel(false)) throw new IOException("통신 시간이 초과되었습니다. 배출 상태를 확인하세요.");
            } finally { timer.shutdownNow(); }
        }
    }
}
