package com.geoboki.labeldesigner;

import java.util.LinkedHashMap;

/** Keep each engine reading intact. Only suggest an extra line for visually
 * equivalent words in aligned results. The user chooses and reviews the line. */
final class OcrChoices {
    private static final String CYR = "АВЕКМНОРСТХаеорсух";
    private static final String LAT = "ABEKMHOPCTXaeopcyx";

    static LinkedHashMap<String,String> build(String mixed, String russian) {
        LinkedHashMap<String,String> options = new LinkedHashMap<>();
        String[] primary = lines(mixed), other = lines(russian);
        for (int i = 0; i < primary.length; i++) {
            String line = primary[i].trim();
            if (line.isEmpty()) continue;
            if (primary.length == other.length) {
                String candidate = suggest(line, other[i].trim());
                if (!candidate.equals(line)) options.put(candidate, "키릴 문자 후보 · 원본 대조 필요");
            }
            options.put(line, "혼합 인식");
        }
        for (String line : other) {
            String clean = line.trim();
            if (!clean.isEmpty() && !options.containsKey(clean)) options.put(clean, "러시아어 단독");
        }
        return options;
    }

    private static String[] lines(String value) {
        return value == null ? new String[0] : value.split("\\r?\\n");
    }

    private static String suggest(String line, String second) {
        String[] original = line.split(" "), alternate = second.split(" ");
        if (original.length != alternate.length) return line;
        StringBuilder out = new StringBuilder();
        for (int i = 0; i < original.length; i++) {
            String a = original[i], b = alternate[i];
            boolean match = a.length() >= 3 && a.length() == b.length();
            for (int j = 0; match && j < a.length(); j++) {
                int index = CYR.indexOf(b.charAt(j));
                match = index >= 0 && LAT.charAt(index) == a.charAt(j);
            }
            if (i > 0) out.append(' ');
            out.append(match ? b : a);
        }
        return out.toString();
    }
}
