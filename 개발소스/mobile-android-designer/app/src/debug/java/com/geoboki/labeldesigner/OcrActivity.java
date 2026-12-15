package com.geoboki.labeldesigner;

import android.app.Activity;
import android.app.AlertDialog;
import android.content.Intent;
import android.graphics.Bitmap;
import android.graphics.Canvas;
import android.graphics.Color;
import android.graphics.Paint;
import android.net.Uri;
import android.os.Bundle;
import android.provider.MediaStore;
import android.widget.TextView;
import androidx.core.content.FileProvider;
import com.google.mlkit.vision.common.InputImage;
import com.google.mlkit.vision.text.TextRecognition;
import com.google.mlkit.vision.text.TextRecognizer;
import com.google.mlkit.vision.text.korean.KoreanTextRecognizerOptions;
import java.io.File;
import java.util.ArrayList;

/** Local recognition. Return one line for user correction. No printer or template access. */
public final class OcrActivity extends Activity {
    private static final String[] LANGS = {"한국어 / 영어", "일본어", "중국어", "러시아어", "러시아어 / 영어"};
    private static final String[] EXAMPLES = {"채움 LAB 00123", "商品 東京 00123", "商品 北京 00123", "Масса 00123", "Масса LAB 00123"};
    private int language;
    private TextView status;
    private Uri photo;
    private File capture;
    private static final int CAMERA = 1, PICK = 2;

    @Override protected void onCreate(Bundle state) {
        super.onCreate(state);
        status = new TextView(this);
        status.setGravity(android.view.Gravity.CENTER);
        status.setText("문자 인식 준비 중…");
        setContentView(status);
        language = state == null ? 0 : state.getInt("language");
        if (state != null && state.containsKey("request")) {
            if (state.containsKey("capture")) prepareCapture(new File(state.getString("capture")));
            waiting = true;
            return;
        }
        pickSource();
    }

    private void pickSource() {
        new AlertDialog.Builder(this).setTitle("문자 인식 · " + LANGS[language])
                .setItems(new String[]{"카메라로 촬영", "사진 선택", "예제 인식", "언어 변경"}, (d, index) -> {
                    if (index < 3) { begin(index); return; }
                    new AlertDialog.Builder(this).setTitle("인식 언어").setItems(LANGS, (dialog, choice) -> {
                        language = choice;
                        pickSource();
                    }).setOnCancelListener(dialog -> pickSource()).show();
                })
                .setNegativeButton("취소", (d,w) -> finish()).setOnCancelListener(d -> finish()).show();
    }

    private boolean waiting;
    @Override protected void onSaveInstanceState(Bundle out) {
        super.onSaveInstanceState(out);
        out.putInt("language", language);
        if (waiting) {
            out.putBoolean("request", true);
            if (capture != null) out.putString("capture", capture.getAbsolutePath());
        }
    }

    private void prepareCapture(File file) {
        capture = file;
        photo = FileProvider.getUriForFile(this, getPackageName()+".ocr", file);
    }

    private void begin(int index) {
        try {
            if (index == 0) {
                File folder = new File(getCacheDir(),"ocr");
                if (!folder.isDirectory() && !folder.mkdirs()) throw new java.io.IOException();
                prepareCapture(File.createTempFile("label-", ".jpg", folder));
                Intent camera = new Intent(MediaStore.ACTION_IMAGE_CAPTURE)
                        .putExtra(MediaStore.EXTRA_OUTPUT, photo)
                        .addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION | Intent.FLAG_GRANT_WRITE_URI_PERMISSION);
                camera.setClipData(android.content.ClipData.newRawUri("photo", photo));
                startActivityForResult(camera, CAMERA);
                waiting = true;
            } else if (index == 1) {
                startActivityForResult(new Intent(Intent.ACTION_OPEN_DOCUMENT)
                        .addCategory(Intent.CATEGORY_OPENABLE).setType("image/*"), PICK);
                waiting = true;
            } else {
                Bitmap demo = Bitmap.createBitmap(1000,220,Bitmap.Config.ARGB_8888);
                Canvas canvas = new Canvas(demo);
                canvas.drawColor(Color.WHITE);
                Paint paint = new Paint(Paint.ANTI_ALIAS_FLAG);
                paint.setTextSize(84);
                canvas.drawText(EXAMPLES[language], 48, 138, paint);
                recognize(InputImage.fromBitmap(demo,0));
            }
        } catch (Exception e) { fail("카메라나 사진 앱을 열 수 없습니다. 사진 선택을 이용해 주세요."); }
    }

    @Override protected void onActivityResult(int request, int result, Intent data) {
        super.onActivityResult(request,result,data);
        waiting = false;
        if (result != RESULT_OK) { finish(); return; }
        Uri uri = request == CAMERA ? photo : data == null ? null : data.getData();
        if (uri == null || !"content".equals(uri.getScheme())) { fail("사진을 다시 선택하세요."); return; }
        status.setText("사진 불러오는 중…");
        new Thread(() -> {
            try {
                InputImage image = InputImage.fromFilePath(this,uri);
                runOnUiThread(() -> { if (!isDestroyed() && !isFinishing()) recognize(image); });
            } catch (Exception e) {
                runOnUiThread(() -> fail("사진을 읽지 못했습니다. 다른 사진을 선택하세요."));
            }
        }).start();
    }

    private void recognize(InputImage image) {
        status.setText(LANGS[language] + " 인식 중…");
        if (language >= 3) {
            new Thread(() -> {
                try {
                    Bitmap bitmap = image.getBitmapInternal();
                    if (bitmap == null) throw new java.io.IOException("사진 오류");
                    String text = RussianOcr.read(getApplicationContext(), bitmap, language == 4);
                    String alternative = language == 4 ? RussianOcr.read(getApplicationContext(), bitmap, false) : null;
                    runOnUiThread(() -> showLines(text, alternative));
                } catch (Exception | LinkageError ex) {
                    runOnUiThread(() -> fail("러시아어 인식에 실패했습니다. 기기 저장 공간과 사진을 확인하세요."));
                }
            }).start();
            return;
        }
        TextRecognizer client;
        if (language == 1) client = TextRecognition.getClient(new com.google.mlkit.vision.text.japanese.JapaneseTextRecognizerOptions.Builder().build());
        else if (language == 2) client = TextRecognition.getClient(new com.google.mlkit.vision.text.chinese.ChineseTextRecognizerOptions.Builder().build());
        else client = TextRecognition.getClient(new KoreanTextRecognizerOptions.Builder().build());
        client.process(image).addOnCompleteListener(task -> {
            client.close();
            if (isFinishing() || isDestroyed()) return;
            if (!task.isSuccessful()) { fail("문자 인식에 실패했습니다. 더 선명한 사진으로 시도하세요."); return; }
            showLines(task.getResult().getText(), null);
        });
    }

    private void showLines(String result, String alternative) {
        if (isFinishing() || isDestroyed()) return;
        java.util.LinkedHashMap<String,String> choices = OcrChoices.build(result, alternative);
        if (choices.isEmpty()) { fail("글자를 찾지 못했습니다. 가까이에서 다시 촬영하세요."); return; }
        String[] values = choices.keySet().toArray(new String[0]);
        String[] labels = new String[values.length];
        for (int i=0; i<values.length; i++) {
            labels[i] = (language == 4 ? choices.get(values[i]) + "\n" : "") + values[i];
        }
        new AlertDialog.Builder(this).setTitle("라벨에 넣을 한 줄 선택")
                .setItems(labels, (d,i) -> {
                    setResult(RESULT_OK,new Intent().putExtra("line",values[i]));
                    finish();
                }).setNegativeButton("취소",(d,w) -> finish()).setOnCancelListener(d -> finish()).show();
    }

    private void fail(String message) {
        if (isFinishing() || isDestroyed()) return;
        new AlertDialog.Builder(this).setMessage(message).setPositiveButton("확인",(d,w)->finish())
                .setOnCancelListener(d->finish()).show();
    }

    @Override protected void onDestroy() {
        if (isFinishing() && capture != null) {
            if (photo != null) revokeUriPermission(photo,Intent.FLAG_GRANT_READ_URI_PERMISSION | Intent.FLAG_GRANT_WRITE_URI_PERMISSION);
            if (capture.exists() && !capture.delete()) capture.deleteOnExit();
        }
        super.onDestroy();
    }
}
