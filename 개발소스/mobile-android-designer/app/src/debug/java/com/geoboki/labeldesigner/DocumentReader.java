package com.geoboki.labeldesigner;

import android.content.Context;
import com.chaquo.python.Python;
import com.chaquo.python.android.AndroidPlatform;

public final class DocumentReader {
    public static synchronized String decode(Context context, byte[] bytes, int sample) {
        if (!Python.isStarted()) Python.start(new AndroidPlatform(context.getApplicationContext()));
        Python py = Python.getInstance();
        if (sample != 0) return py.getModule("mobile_examples").callAttr("sample", sample).toString();
        return py.getModule("mobile_reader").callAttr("convert", (Object) bytes).toString();
    }
}
