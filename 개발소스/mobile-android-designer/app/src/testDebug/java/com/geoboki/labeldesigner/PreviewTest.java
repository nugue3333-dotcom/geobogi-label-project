package com.geoboki.labeldesigner;

import com.google.zxing.*;
import com.google.zxing.common.*;
import org.junit.Test;
import static org.junit.Assert.*;

public class PreviewTest {
    @Test public void roundTripSymbols() throws Exception {
        for (String type : new String[]{"CODE_128","CODE_39","QR_CODE"}) {
            String expected = type.equals("QR_CODE") ? "채움-00123" : "00123AB";
            BitMatrix bits = BarcodePreview.matrix(expected,type);
            int width = bits.getWidth()*4, height = Math.max(100,bits.getHeight()*4);
            int[] pixels = new int[width*height];
            for (int y=0;y<height;y++) for (int x=0;x<width;x++)
                pixels[y*width+x] = bits.get(x/4,y*bits.getHeight()/height) ? 0xff000000 : 0xffffffff;
            BinaryBitmap image = new BinaryBitmap(new HybridBinarizer(new RGBLuminanceSource(width,height,pixels)));
            Result result = new MultiFormatReader().decode(image);
            assertEquals(expected,result.getText());
            assertEquals(type,result.getBarcodeFormat().name());
        }
    }
}
