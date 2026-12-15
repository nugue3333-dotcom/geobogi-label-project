package com.geoboki.labeldesigner;

import android.content.Context;
import android.graphics.Bitmap;
import com.googlecode.tesseract.android.TessBaseAPI;
import java.io.*;

final class RussianOcr {
    private RussianOcr() {}

    static synchronized String read(Context context, Bitmap bitmap, boolean mixed) throws IOException {
        File home = new File(context.getNoBackupFilesDir(), "ocr-fast-4.1.0");
        File folder = new File(home, "tessdata");
        if (!folder.isDirectory() && !folder.mkdirs()) throw new IOException("저장 공간 부족");
        for (String lang : new String[]{"rus","eng"}) {
            String name = lang + ".traineddata";
            File file = new File(folder, name);
            if (file.isFile()) continue;
            File temp = new File(folder,name + ".part");
            try (InputStream input = context.getAssets().open(name);
                 OutputStream out = new FileOutputStream(temp)) {
                byte[] buffer = new byte[32768];
                int n;
                while ((n = input.read(buffer)) != -1) out.write(buffer, 0, n);
            }
            if (!temp.renameTo(file)) throw new IOException("언어 파일 준비 실패");
        }
        TessBaseAPI engine = new TessBaseAPI();
        try {
            if (!engine.init(home.getAbsolutePath(), mixed ? "rus+eng" : "rus", TessBaseAPI.OEM_LSTM_ONLY))
                throw new IOException("러시아어 초기화 실패");
            engine.setImage(bitmap);
            return engine.getUTF8Text();
        } finally {
            engine.recycle();
        }
    }
}
