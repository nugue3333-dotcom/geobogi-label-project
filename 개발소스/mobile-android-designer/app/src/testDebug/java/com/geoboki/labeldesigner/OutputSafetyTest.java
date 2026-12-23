package com.geoboki.labeldesigner;

import org.json.JSONException;
import org.junit.Test;
import static org.junit.Assert.*;
import java.util.Collections;

public class OutputSafetyTest {
    private static LabelTemplate read(String fields) throws Exception {
        return TemplateJson.decode("{\"elements\":[{\"text\":\"DO_NOT_PRINT\"," + fields + "}]}");
    }

    @Test public void preserveAndFilterAfterSaveAndDbSwitch() throws Exception {
        LabelTemplate t = read("\"printable\":false,\"locked\":true");
        t.addText("{{품목명}}");
        t = TemplateJson.decode(TemplateJson.encode(t));
        assertEquals(2, t.elements.size());
        assertFalse(t.elements.get(0).copyOffset().printable);
        assertTrue(t.elements.get(0).copyOffset().locked);
        for (String value : new String[]{"ITEM00123","ITEM00456"}) {
            LabelTemplate doc = TemplateJson.resolve(t, Collections.singletonMap("상품명",value));
            assertTrue(doc.elements.get(0).locked);
            String transfer = TemplateJson.forPc(doc);
            assertFalse(transfer.contains("DO_NOT_PRINT"));
            assertEquals(value, TemplateJson.decode(transfer).elements.get(0).value);
            for (String brand : new String[]{"tsc","bixolon","zebra"}) {
                String cmd = LabelCommandRenderer.render(new PrinterSettings(brand,"",9100,203,1),doc).command;
                assertFalse(cmd.contains("DO_NOT_PRINT"));
                assertTrue(cmd.contains(value));
                assertEquals(cmd.indexOf(value),cmd.lastIndexOf(value));
            }
        }
        assertEquals("{{품목명}}",t.elements.get(1).value);
    }

    @Test public void allExcludedAndCorruptFlagsCannotPrint() throws Exception {
        LabelTemplate t = read("\"printable\":false");
        assertThrows(IllegalArgumentException.class, () -> TemplateJson.forPc(t));
        assertThrows(IllegalArgumentException.class, () -> LabelCommandRenderer.render(
                new PrinterSettings("tsc","",9100,203,1),t));
        for (String field : new String[]{"\"printable\":0","\"locked\":null","\"review_source\":\"ocr_estimate\"",
                "\"review_source\":\"lafx\",\"review_confirmed\":false","\"serialization\":{\"mode\":\"increase\"}"})
            assertThrows(JSONException.class, () -> read(field));
    }

    @Test public void lockedIsStillPrintedButNotEdited() throws Exception {
        LabelTemplate t = read("\"locked\":true");
        t.selectedId = t.elements.get(0).id;
        t.centerSelected();
        t.duplicateSelected();
        t.deleteSelected();
        assertEquals(1,t.forOutput().elements.size());
        assertEquals(5f,t.selected().xMm,0f);
        assertThrows(IllegalArgumentException.class, () -> TemplateJson.forPc(t));
    }
}
