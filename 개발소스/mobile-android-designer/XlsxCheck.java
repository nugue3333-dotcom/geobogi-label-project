package com.geoboki.labeldesigner;

import java.io.*;
import java.util.zip.*;
import java.nio.charset.StandardCharsets;

class XlsxCheck {
    static CsvTable importCell(String cell) throws Exception {
        ByteArrayOutputStream bytes = new ByteArrayOutputStream();
        try (ZipOutputStream zip = new ZipOutputStream(bytes)) {
            zip.putNextEntry(new ZipEntry("xl/sharedStrings.xml"));
            zip.write("<sst><si><t>품목</t></si><si><t>바코드</t></si></sst>".getBytes(StandardCharsets.UTF_8));
            zip.putNextEntry(new ZipEntry("xl/worksheets/sheet1.xml"));
            String xml = "<worksheet><sheetData><row><c r='A1' t='s'><v>0</v></c><c r='B1' t='s'><v>1</v></c></row>"
                    + "<row><c r='A2' t='inlineStr'><is><t>채움,라벨</t></is></c>" + cell + "</row>"
                    + "</sheetData></worksheet>";
            zip.write(xml.getBytes(StandardCharsets.UTF_8));
        }
        return XlsxTable.read(new ByteArrayInputStream(bytes.toByteArray()));
    }
    public static void main(String[] args) throws Exception {
        CsvTable table = importCell("<c r='B2' t='inlineStr'><is><t>00123</t></is></c>");
        if (!"00123".equals(table.rows.get(0).get("바코드")) || table.search("채움,라벨").size()!=1)
            throw new AssertionError("table import");
        for (String bad : new String[]{"<c r='B2'><f>1+1</f><v>2</v></c>", "<c r='B2' s='3'><v>123</v></c>"}) {
            try {
                importCell(bad);
                throw new AssertionError("ambiguous cell accepted");
            } catch (org.xml.sax.SAXException expected) {
                if (expected.getMessage().isEmpty()) throw expected;
            }
        }
        System.out.println("XLSX_IMPORT_OK");
    }
}
