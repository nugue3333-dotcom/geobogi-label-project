package com.geoboki.labeldesigner;

import com.google.zxing.*;
import com.google.zxing.common.BitMatrix;
import java.util.*;

public final class BarcodePreview {
    private static final Map<String,boolean[][]> cache = new LinkedHashMap<>();

    static BitMatrix matrix(String value, String type) throws WriterException {
        Map<EncodeHintType,Object> hints = new EnumMap<>(EncodeHintType.class);
        hints.put(EncodeHintType.CHARACTER_SET, "UTF-8");
        return new MultiFormatWriter().encode(value, BarcodeFormat.valueOf(type), 1, 1, hints);
    }

    public static boolean[][] modules(String value, String type) throws WriterException {
        String key = type + ":" + value;
        boolean[][] cells = cache.get(key);
        if (cells != null) return cells;
        BitMatrix code = matrix(value,type);
        cells = new boolean[code.getHeight()][code.getWidth()];
        for (int y=0;y<code.getHeight();y++)
            for (int x=0;x<code.getWidth();x++) cells[y][x]=code.get(x,y);
        if (cache.size() >= 16) cache.remove(cache.keySet().iterator().next());
        cache.put(key,cells);
        return cells;
    }
}
