package com.geoboki.labeldesigner;

import java.util.Collection;
import java.util.Map;
import java.util.regex.Matcher;
import java.util.regex.Pattern;

/** Only unambiguous fallbacks are allowed. Never substitute inside cell values. */
final class DataFields {
    private static final Pattern TOKEN = Pattern.compile("\\{\\{([^{}]+)\\}\\}");
    private DataFields() {}

    private static String key(String name) {
        return name.replaceAll("[\\s\\p{Z}\\uFEFF]+", "");
    }

    static String column(Collection<String> headers, String name) {
        if (headers.contains(name)) return name;
        String target = key(name);
        String found = null;
        for (String header : headers) {
            if (key(header).equals(target)) {
                if (found != null) return null;
                found = header;
            }
        }
        if (found != null) return found;
        String alias = "품목명".equals(target) ? "상품명" : "상품명".equals(target) ? "품목명" : null;
        if (alias == null) return null;
        for (String header : headers) {
            if (key(header).equals(alias)) {
                if (found != null) return null;
                found = header;
            }
        }
        return found;
    }

    static String resolve(String value, Map<String,String> row) {
        Matcher m = TOKEN.matcher(value);
        StringBuffer result = new StringBuffer();
        while (m.find()) {
            String header = column(row.keySet(),m.group(1));
            if (header != null) m.appendReplacement(result,Matcher.quoteReplacement(row.get(header)));
        }
        m.appendTail(result);
        return result.toString();
    }

    static String field(String value) {
        Matcher match = TOKEN.matcher(value);
        return match.matches() ? match.group(1) : "";
    }
}
