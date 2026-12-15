package com.geoboki.labeldesigner;

import java.io.*;
import java.util.*;
import java.util.zip.*;
import javax.xml.parsers.SAXParserFactory;
import org.xml.sax.*;
import org.xml.sax.helpers.DefaultHandler;

/** Import a single, plain table. Refuse ambiguous values instead of guessing Excel display formats. */
final class XlsxTable extends DefaultHandler {
    private final List<String> strings = new ArrayList<>();
    private final List<String> row = new ArrayList<>();
    private final StringBuilder value = new StringBuilder();
    private final StringBuilder csv = new StringBuilder();
    private boolean reading, shared;
    private int columns, rows, column;
    private String type, style;

    static CsvTable read(InputStream input) throws Exception {
        if (input == null) throw new IOException("파일을 열 수 없습니다.");
        byte[] sheet = null, dictionary = null;
        int remaining = 8 * 1024 * 1024, count = 0;
        try (ZipInputStream zip = new ZipInputStream(input)) {
            ZipEntry entry;
            byte[] buf = new byte[8192];
            while ((entry = zip.getNextEntry()) != null) {
                if (++count > 500) throw new IOException("파일 구성이 너무 복잡합니다.");
                String name = entry.getName();
                boolean data = name.matches("xl/worksheets/sheet[0-9]+\\.xml");
                boolean dict = name.equals("xl/sharedStrings.xml");
                ByteArrayOutputStream bytes = new ByteArrayOutputStream();
                int n;
                while ((n = zip.read(buf)) != -1) {
                    if ((remaining -= n) < 0) throw new IOException("압축 해제 후 8MB 이하인 파일을 선택하세요.");
                    if (data || dict) bytes.write(buf, 0, n);
                }
                if (data) {
                    if (sheet != null) throw new IOException("출력할 시트 하나만 새 파일에 저장하세요.");
                    sheet = bytes.toByteArray();
                }
                if (dict) dictionary = bytes.toByteArray();
            }
        }
        if (sheet == null) throw new IOException("XLSX 시트를 찾지 못했습니다.");
        XlsxTable handler = new XlsxTable();
        if (dictionary != null) handler.parse(dictionary, true);
        handler.parse(sheet, false);
        return CsvTable.parse(handler.csv.toString());
    }

    private void parse(byte[] bytes, boolean isShared) throws Exception {
        shared = isShared;
        String xml = new String(bytes, "UTF-8");
        if (xml.contains("<!DOCTYPE") || xml.indexOf(0) >= 0 || xml.indexOf('\uFFFD') >= 0)
            throw new IOException("지원하지 않는 XML 형식입니다.");
        SAXParserFactory factory = SAXParserFactory.newInstance();
        factory.setNamespaceAware(true);
        factory.newSAXParser().parse(new InputSource(new StringReader(xml)), this);
    }

    @Override public void startElement(String uri, String name, String q, Attributes a) throws SAXException {
        if (shared && name.equals("si")) value.setLength(0);
        if (name.equals("t") || name.equals("v")) reading = true;
        if (shared) return;
        if (name.equals("f") || name.equals("mergeCell"))
            throw new SAXException("수식과 병합 셀은 일반 텍스트 값으로 바꿔 주세요.");
        if (name.equals("row")) {
            if (++rows > 5001) throw new SAXException("데이터는 5,000행까지 지원합니다.");
            row.clear();
        }
        if (name.equals("c")) {
            type = a.getValue("t");
            style = a.getValue("s");
            value.setLength(0);
            String ref = a.getValue("r");
            if (ref == null || !ref.matches("[A-Z]{1,2}[0-9]+")) throw new SAXException("셀 주소를 확인하세요.");
            column = 0;
            for (int i=0; i<ref.length() && ref.charAt(i)>='A'; i++)
                column = column * 26 + ref.charAt(i) - 'A' + 1;
            if (column > 64 || column <= row.size()) throw new SAXException("열 순서를 확인하세요. 최대 64열입니다.");
        }
    }

    @Override public void characters(char[] data, int start, int length) throws SAXException {
        if (!reading) return;
        if (value.length()+length > 4096) throw new SAXException("셀 내용이 너무 깁니다.");
        value.append(data, start, length);
    }

    @Override public void endElement(String uri, String name, String q) throws SAXException {
        if (name.equals("t") || name.equals("v")) reading = false;
        if (shared) {
            if (name.equals("si")) strings.add(value.toString());
            return;
        }
        if (name.equals("c")) {
            String text = value.toString();
            if ("s".equals(type)) {
                if (!text.matches("[0-9]{1,7}") || Integer.parseInt(text) >= strings.size())
                    throw new SAXException("문자열 참조 오류");
                text = strings.get(Integer.parseInt(text));
            } else if (!text.isEmpty() && !"inlineStr".equals(type) && !"str".equals(type)) {
                if ((type != null && !"n".equals(type)) || (style != null && !"0".equals(style))
                        || !text.matches("-?[0-9]{1,15}(\\.[0-9]+)?"))
                    throw new SAXException(rows + "행의 서식 값은 텍스트로 저장하세요. 바코드는 텍스트로 입력하세요.");
            }
            while (row.size()<column-1) row.add("");
            row.add(text);
        }
        if (name.equals("row") && !row.isEmpty()) {
            if (columns == 0) columns = row.size();
            if (row.size()>columns) throw new SAXException("제목이 없는 열이 있습니다.");
            for (int i=0; i<row.size(); i++) {
                if (i>0) csv.append(',');
                csv.append('"').append(row.get(i).replace("\"","\"\"")).append('"');
                if (csv.length()>1024*1024) throw new SAXException("데이터를 여러 파일로 나눠 주세요.");
            }
            csv.append('\n');
        }
    }
}
