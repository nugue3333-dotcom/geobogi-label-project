package com.geoboki.labeldesigner;

import org.junit.Test;
import static org.junit.Assert.*;
import java.util.Map;

public class DataFieldsTest {
    @Test public void legacyNameInPreviewAndBixolonCommand() {
        CsvTable db = CsvTable.parse("상품명,바코드\n크림 비누,00123\n민트 비누,00456");
        LabelTemplate template = new LabelTemplate();
        template.addText("{{품목명}}");
        template.addBarcode("{{바코드}}");
        PrinterSettings device = new PrinterSettings("bixolon","127.0.0.1",9100,203,1);
        for (Map<String,String> row: db.rows) {
            LabelTemplate preview = TemplateJson.resolve(template,row);
            assertEquals(row.get("상품명"),preview.elements.get(0).value);
            String command = LabelCommandRenderer.render(device,preview).command;
            assertTrue(command.contains(row.get("상품명")));
            assertTrue(command.contains(row.get("바코드")));
            assertFalse(command.contains("{{"));
            assertEquals("{{품목명}}",template.elements.get(0).value);
        }
    }

    @Test public void exactBeforeAliasAndNoRecursiveSubstitution() {
        Map<String,String> row=CsvTable.parse("품목명,상품명,코드\nA,B,{{품목명}}").rows.get(0);
        assertEquals("A B {{품목명}}",DataFields.resolve("{{품목명}} {{상품명}} {{코드}}",row));
        assertEquals("{{미등록}} A",DataFields.resolve("{{미등록}} {{ 품목명 }}",row));
        row.put("품목명","");
        assertEquals("",DataFields.resolve("{{품목명}}",row));
    }

    @Test public void ambiguousNamesStayUnresolved() {
        Map<String,String> row=CsvTable.parse("상품 명,상 품명\nA,B").rows.get(0);
        assertEquals("{{품목명}}",DataFields.resolve("{{품목명}}",row));
        assertEquals("A",DataFields.resolve("{{상품 명}}",row));
    }
}
