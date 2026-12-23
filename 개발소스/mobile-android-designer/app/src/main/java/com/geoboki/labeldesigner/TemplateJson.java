package com.geoboki.labeldesigner;

import org.json.JSONArray;
import org.json.JSONException;
import org.json.JSONObject;

import java.util.Map;

final class TemplateJson {
    private TemplateJson() {}

    static String forPc(LabelTemplate template) throws JSONException {
        LabelTemplate doc = template.forOutput();
        for (LabelElement item : doc.elements) {
            if (item.locked) throw new IllegalArgumentException("잠금 객체는 PC 원본을 사용하세요.");
            if (item.value.contains("{{") || item.value.contains("}}"))
                throw new IllegalArgumentException("데이터 행과 연결할 열을 확인하세요.");
        }
        return encode(doc, true);
    }

    static String encode(LabelTemplate template) throws JSONException {
        return encode(template, false);
    }

    private static String encode(LabelTemplate template, boolean forPc) throws JSONException {
        JSONObject root = new JSONObject();
        root.put("format", "chaeumlab-label-template");
        root.put("version", 1);
        root.put("width_mm", template.widthMm);
        root.put("height_mm", template.heightMm);
        JSONObject label = new JSONObject();
        label.put("width_mm", template.widthMm);
        label.put("height_mm", template.heightMm);
        root.put("label", label);
        JSONArray elements = new JSONArray();
        for (LabelElement item : template.elements) {
            JSONObject value = new JSONObject();
            value.put("id", item.id);
            if (!item.printable) value.put("printable", false);
            if (item.locked) value.put("locked", true);
            value.put("type", forPc || item.sourceType == null ? item.type : item.sourceType);
            if (item.code39) value.put("barcode_type", "code39");
            else if (LabelElement.TYPE_BARCODE.equals(item.type)) value.put("barcode_type", "code128");
            if (LabelElement.TYPE_QR.equals(item.type)) value.put("barcode_type", "qr");
            value.put("value", item.value);
            value.put("text", item.value);
            value.put("field", item.field);
            value.put("x_mm", item.xMm);
            value.put("y_mm", item.yMm);
            value.put("width_mm", item.widthMm);
            value.put("height_mm", item.heightMm);
            value.put("x", item.xMm);
            value.put("y", item.yMm);
            value.put("width", item.widthMm);
            value.put("height", item.heightMm);
            value.put("text_size_mm", item.textSizeMm);
            value.put("rotation", item.rotation);
            value.put("stroke_mm", item.strokeMm);
            elements.put(value);
        }
        root.put("elements", elements);
        return root.toString(2);
    }

    static LabelTemplate decode(String json) throws JSONException {
        return decode(json, false);
    }

    // Only the built-in offline converter enters the separate foreign-copy confirmation flow.
    static LabelTemplate decode(String json, boolean convertedCopy) throws JSONException {
        JSONObject root = new JSONObject(json);
        LabelTemplate template = new LabelTemplate();
        JSONObject label = root.optJSONObject("label");
        template.widthMm = (float) (label == null ? root.optDouble("width_mm", 58) : label.optDouble("width_mm", 58));
        template.heightMm = (float) (label == null ? root.optDouble("height_mm", 40) : label.optDouble("height_mm", 40));
        JSONArray elements = root.optJSONArray("elements");
        java.util.Set<String> ids = new java.util.HashSet<>();
        if (elements == null || elements.length() > 500 || root.optInt("version",1) != 1)
            throw new JSONException("버전 1의 라벨 파일을 선택하세요. 객체는 최대 500개입니다.");
        if (!(template.widthMm >= 10 && template.widthMm <= 300 && template.heightMm >= 10 && template.heightMm <= 300))
            throw new JSONException("라벨 크기는 10~300mm 범위여야 합니다.");
        if (elements != null) {
            for (int i = 0; i < elements.length(); i++) {
                JSONObject item = elements.getJSONObject(i);
                String sourceType = item.optString("type", "text");
                String type = normalizeType(sourceType, item.optString("barcode_type"));
                boolean code39 = LabelElement.TYPE_BARCODE.equals(type) && item.optString("barcode_type").equalsIgnoreCase("code39");
                if (LabelElement.TYPE_BARCODE.equals(type) && !code39 && !item.optString("barcode_type","code128").equalsIgnoreCase("code128"))
                    throw new JSONException("지원하지 않는 바코드입니다. Code128, Code39, QR만 지원합니다.");
                if (item.optBoolean("reverse",false)) throw new JSONException("반전 객체는 PC에서 확인하세요.");
                String text = item.has("text") ? item.optString("text") : item.optString("value");
                String field = item.optString("field");
                if (text.isEmpty() && !field.isEmpty()) text = "{{" + field + "}}";
                LabelElement element = new LabelElement(
                        item.optString("id"), type, text,
                        number(item, "x_mm", "x", 5), number(item, "y_mm", "y", 5),
                        number(item, "width_mm", "width", 20), number(item, "height_mm", "height", 5),
                        (float) item.optDouble("text_size_mm", Math.max(1.5, item.optDouble("font_size", 10) * 0.35)),
                        item.optInt("rotation", 0),
                        (float) item.optDouble("stroke_mm", item.optDouble("stroke_width", 0.4))
                );
                if (!ids.add(element.id)) throw new JSONException("객체 ID 중복을 PC에서 확인하세요.");
                element.printable = flag(item, "printable", true);
                element.locked = flag(item, "locked", false);
                if (!convertedCopy && !item.optString("review_source").isEmpty()
                        && !flag(item, "review_confirmed", false))
                    throw new JSONException("미검수 객체가 있습니다. PC에서 검수 후 저장하세요.");
                if (item.has("serialization") || !item.optString("prefix").isEmpty() || !item.optString("suffix").isEmpty())
                    throw new JSONException("일련번호·접두어·접미어가 있는 도안은 PC에서 출력하세요.");
                if (!element.editable() && !(element.xMm >= 0 && element.yMm >= 0
                        && element.widthMm > 0 && element.heightMm > 0
                        && element.xMm + element.widthMm <= template.widthMm + 0.001f
                        && element.yMm + element.heightMm <= template.heightMm + 0.001f))
                    throw new JSONException("보호된 객체의 위치와 용지 크기를 PC에서 확인하세요.");
                element.sourceType = sourceType;
                element.field = field;
                element.code39 = code39;
                template.elements.add(element);
            }
        }
        template.normalize();
        return template;
    }

    static LabelTemplate resolve(LabelTemplate source, Map<String, String> row) {
        LabelTemplate resolved = new LabelTemplate();
        resolved.widthMm = source.widthMm;
        resolved.heightMm = source.heightMm;
        for (LabelElement item : source.elements) {
            String value = item.value;
            if (value.isEmpty() && !item.field.isEmpty()) value = "{{" + item.field + "}}";
            value = DataFields.resolve(value, row);
            LabelElement copy = new LabelElement(item.id, item.type, value, item.xMm, item.yMm,
                    item.widthMm, item.heightMm, item.textSizeMm, item.rotation, item.strokeMm);
            copy.sourceType = item.sourceType;
            copy.field = ""; // A resolved copy contains values, never a stale PC field binding.
            copy.code39 = item.code39;
            copy.locked = item.locked;
            copy.printable = item.printable;
            resolved.elements.add(copy);
        }
        resolved.normalize();
        return resolved;
    }

    private static boolean flag(JSONObject item, String key, boolean fallback) throws JSONException {
        if (!item.has(key)) return fallback;
        if (!(item.get(key) instanceof Boolean)) throw new JSONException("도안의 보호 설정을 확인하세요.");
        return item.getBoolean(key);
    }

    private static float number(JSONObject value, String mobileKey, String pcKey, double fallback) {
        return (float) (value.has(mobileKey) ? value.optDouble(mobileKey, fallback) : value.optDouble(pcKey, fallback));
    }

    private static String normalizeType(String type, String barcodeType) {
        String normalizedBarcodeType = barcodeType == null ? "" : barcodeType.toLowerCase(java.util.Locale.US);
        if ("barcode".equals(type) && ("qr".equals(normalizedBarcodeType) || "qrcode".equals(normalizedBarcodeType))) {
            return LabelElement.TYPE_QR;
        }
        if ("qrcode".equals(type) || "qr_code".equals(type) || "barcode_2d".equals(type)) {
            return LabelElement.TYPE_QR;
        }
        if ("field".equals(type) || "multiline_text".equals(type)) return LabelElement.TYPE_TEXT;
        if (LabelElement.TYPE_TEXT.equals(type) || LabelElement.TYPE_BARCODE.equals(type)
                || LabelElement.TYPE_QR.equals(type) || LabelElement.TYPE_BOX.equals(type)
                || LabelElement.TYPE_LINE.equals(type)) return type;
        throw new IllegalArgumentException("모바일에서 지원하지 않는 객체입니다: " + type);
    }
}
