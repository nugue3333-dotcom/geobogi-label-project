package com.geoboki.labeldesigner;

import android.app.Activity;
import android.app.AlertDialog;
import android.content.Intent;
import android.content.SharedPreferences;
import android.graphics.Color;
import android.graphics.Typeface;
import android.graphics.drawable.GradientDrawable;
import android.net.Uri;
import android.os.Build;
import android.os.Bundle;
import android.text.Editable;
import android.text.InputType;
import android.text.TextWatcher;
import android.view.Gravity;
import android.view.View;
import android.view.animation.DecelerateInterpolator;
import android.widget.ArrayAdapter;
import android.widget.Button;
import android.widget.EditText;
import android.widget.LinearLayout;
import android.widget.ScrollView;
import android.widget.Spinner;
import android.widget.TextView;

import java.io.BufferedReader;
import java.io.IOException;
import java.io.InputStream;
import java.io.InputStreamReader;
import java.io.OutputStream;
import java.nio.charset.StandardCharsets;
import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;

public class MainActivity extends Activity {
    private static final int OPEN_FOREIGN = 1006;
    private static final int OPEN_OCR = 1005;
    private static final int OPEN_TEMPLATE = 1001;
    private static final int SAVE_TEMPLATE = 1002;
    private static final int OPEN_XLSX = 1004;
    private String sourceName = "CSV";
    private static final int OPEN_CSV = 1003;
    private static final int COLOR_PRIMARY = Color.rgb(18, 45, 52);
    private static final int COLOR_ACCENT = Color.rgb(115, 166, 57);
    private static final int COLOR_SURFACE = Color.rgb(246, 248, 247);
    private static final int COLOR_CARD = Color.WHITE;
    private static final int COLOR_LINE = Color.rgb(215, 224, 220);
    private static final int COLOR_TEXT = Color.rgb(31, 41, 55);
    private static final int COLOR_MUTED = Color.rgb(100, 116, 113);
    private static final int COLOR_DANGER = Color.rgb(180, 35, 24);

    private static final String[] BRAND_LABELS = {"TSC", "BIXOLON / 빅솔론", "Zebra / 제브라", "SEWOO / 세우테크"};
    private static final String[] BRAND_VALUES = {PrinterSettings.BRAND_TSC, PrinterSettings.BRAND_BIXOLON, PrinterSettings.BRAND_ZEBRA, PrinterSettings.BRAND_SEWOO};
    private static final String[] DPI_LABELS = {"203 dpi", "300 dpi", "600 dpi"};
    private static final int[] DPI_VALUES = {203, 300, 600};
    private static final String[] MEDIA_LABELS = {"갭 용지", "블랙마크 용지", "연속 용지"};
    private static final String[] MEDIA_VALUES = {PrinterSettings.MEDIA_GAP, PrinterSettings.MEDIA_BLACK_MARK, PrinterSettings.MEDIA_CONTINUOUS};
    private static final String[] AFTER_LABELS = {"뜯어내기", "커터", "필러"};
    private static final String[] AFTER_VALUES = {PrinterSettings.ACTION_TEAR, PrinterSettings.ACTION_CUT, PrinterSettings.ACTION_PEEL};
    private static final String[] ROTATION_LABELS = {"0도", "90도", "180도", "270도"};
    private static final int[] ROTATION_VALUES = {0, 90, 180, 270};

    private LinearLayout root;
    private DesignerCanvasView canvasView;
    private TextView selectedTitle;
    private TextView statusText;
    private TextView dataStatus;
    private Button sendButton;
    private Button connectionButton;
    private CsvTable csvTable;
    private Map<String, String> selectedRow = new LinkedHashMap<>();
    private String pairedAddress = "";
    private String printerIp = "";
    private int printerPort = 9100;
    private int dpi = 203;
    private int printQty = 1;
    private int brandIndex = 0;
    private int mediaIndex = 0;
    private int afterIndex = 0;

    @Override
    protected void onCreate(Bundle state) {
        super.onCreate(state);
        loadSettings();
        buildUi();
        canvasView.newBlankTemplate();
        animateEntrance();
    }

    private void buildUi() {
        root = new LinearLayout(this);
        root.setOrientation(LinearLayout.VERTICAL);
        root.setPadding(dp(10), dp(10), dp(10), dp(10));
        root.setBackgroundColor(COLOR_SURFACE);
        root.addView(hero());
        root.addView(toolbarCard());
        root.addView(selectionBar());
        root.addView(canvasCard(), new LinearLayout.LayoutParams(LinearLayout.LayoutParams.MATCH_PARENT, 0, 1));
        if (Build.VERSION.SDK_INT >= 35) {
            root.setOnApplyWindowInsetsListener((view, insets) -> {
                android.graphics.Insets edges = insets.getInsets(android.view.WindowInsets.Type.systemBars()
                        | android.view.WindowInsets.Type.displayCutout());
                view.setPadding(dp(10) + edges.left, dp(10) + edges.top,
                        dp(10) + edges.right, dp(10) + edges.bottom);
                return insets;
            });
        }
        setContentView(root);
    }

    private View hero() {
        LinearLayout hero = new LinearLayout(this);
        hero.setOrientation(LinearLayout.VERTICAL);
        hero.setPadding(dp(14), dp(11), dp(14), dp(11));
        hero.setLayoutParams(bottomMargin(dp(8)));
        hero.setBackground(gradient(COLOR_PRIMARY, Color.rgb(45, 91, 72), dp(10)));
        if (Build.VERSION.SDK_INT >= 21) hero.setElevation(dp(2));
        TextView title = text("채움LAB 모바일 라벨", 20, Color.WHITE, true);
        Intent ocr = new Intent().setClassName(this, "com.geoboki.labeldesigner.OcrActivity");
        if (ocr.resolveActivityInfo(getPackageManager(), 0) != null) {
            LinearLayout header = new LinearLayout(this);
            header.setGravity(Gravity.CENTER_VERTICAL);
            header.addView(title, new LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1));
            header.addView(actionButton("사진 OCR", false, v -> startActivityForResult(ocr, OPEN_OCR)));
            hero.addView(header);
        } else {
            hero.addView(title);
        }
        statusText = text("빈 템플릿입니다. 객체를 추가하거나 파일을 불러오세요.", 11, Color.rgb(226, 245, 232), false);
        statusText.setPadding(0, dp(5), 0, 0);
        hero.addView(statusText);
        return hero;
    }

    private View toolbarCard() {
        LinearLayout card = card(null);
        card.setPadding(dp(9), dp(7), dp(9), dp(9));
        card.addView(buttonRow(
                actionButton("파일", false, v -> showFileMenu()),
                actionButton("객체 추가", false, v -> showObjectMenu()),
                actionButton("DB / CSV", false, v -> showDataMenu())
        ));
        connectionButton = actionButton("연결 확인", false, v -> checkConnection());
        sendButton = actionButton("출력", false, v -> showPrintDialog());
        card.addView(buttonRow(
                actionButton("프린터 설정", false, v -> showSettingsDialog()),
                connectionButton,
                sendButton
        ));
        return card;
    }

    private View selectionBar() {
        LinearLayout bar = new LinearLayout(this);
        bar.setOrientation(LinearLayout.VERTICAL);
        bar.setPadding(dp(12), dp(7), dp(12), dp(7));
        bar.setLayoutParams(bottomMargin(dp(8)));
        bar.setBackground(rounded(Color.WHITE, COLOR_LINE, dp(10)));
        selectedTitle = text("선택된 객체 없음", 13, COLOR_PRIMARY, true);
        selectedTitle.setOnClickListener(v -> showPropertyDialog());
        bar.addView(selectedTitle);
        dataStatus = text("DB 연결 안 됨", 11, COLOR_MUTED, false);
        dataStatus.setPadding(0, dp(3), 0, 0);
        bar.addView(dataStatus);
        return bar;
    }

    private View canvasCard() {
        LinearLayout card = card("편집 캔버스");
        canvasView = new DesignerCanvasView(this);
        canvasView.setSelectionListener(this::updateSelection);
        canvasView.setBackground(rounded(Color.rgb(230, 237, 234), Color.rgb(190, 204, 198), dp(10)));
        card.addView(canvasView, new LinearLayout.LayoutParams(LinearLayout.LayoutParams.MATCH_PARENT, 0, 1));
        return card;
    }

    private void showFileMenu() {
        String[] items = {"새 빈 템플릿", "JSON 템플릿 저장", "PC 도안 열기 (.cllabel / .json)", "PC 예제 열기"};
        if (getPackageName().endsWith(".preview")) {
            items = new String[]{items[0], items[1], items[2], items[3],
                    "BarTender / Label Artist 열기", "BTW 예제", "LAFX 예제", "PC로 보내기 (USB 프린터)"};
        }
        new AlertDialog.Builder(this).setTitle("파일")
                .setItems(items, (d, which) -> {
                    if (which == 0) confirmNewTemplate();
                    else if (which == 1) createDocument("application/json", "chaeumlab-label.json", SAVE_TEMPLATE);
                    else if (which == 2) openDocument("*/*", OPEN_TEMPLATE);
                    else if (which == 4) openDocument("*/*", OPEN_FOREIGN);
                    else if (which == 7) showPcTransfer();
                    else if (which >= 5) openForeign(null, which - 4);
                    else {
                        try (InputStream sample = getResources().openRawResource(
                                getResources().getIdentifier("pc_sample", "raw", getPackageName()))) {
                            previewImport(TemplateJson.decode(readStream(sample)));
                        } catch (Exception ex) { showError("예제 불러오기 실패: " + safeMessage(ex)); }
                    }
                }).show();
    }

    private void confirmNewTemplate() {
        new AlertDialog.Builder(this).setTitle("새 빈 템플릿")
                .setMessage("현재 편집 내용을 지우고 빈 템플릿으로 시작할까요?")
                .setNegativeButton("취소", null)
                .setPositiveButton("새로 만들기", (d, w) -> {
                    canvasView.newBlankTemplate();
                    selectedRow.clear(); canvasView.previewRow(selectedRow);
                    dataStatus.setText(csvTable == null ? "DB 연결 안 됨" : sourceName + " 연결됨 | 출력 행 미선택");
                    setStatus("빈 템플릿을 만들었습니다.", false);
                }).show();
    }

    private void showObjectMenu() {
        String[] items = {"텍스트", "1D 바코드", "QR 코드", "박스", "선"};
        new AlertDialog.Builder(this).setTitle("객체 추가")
                .setItems(items, (d, which) -> {
                    if (which == 0) showInputDialog("텍스트 추가", "{{품목명}}", value -> canvasView.addText(value));
                    else if (which == 1) showInputDialog("1D 바코드 추가", "{{바코드}}", value -> canvasView.addBarcode(value));
                    else if (which == 2) showInputDialog("QR 코드 추가", "{{QR}}", value -> canvasView.addQr(value));
                    else if (which == 3) canvasView.addBox();
                    else canvasView.addLine();
                    if (which >= 3) setStatus("객체를 추가했습니다.", false);
                }).show();
    }

    private void showDataMenu() {
        String[] items = csvTable == null
                ? new String[]{"CSV 가져오기", "엑셀 가져오기 (.xlsx)"}
                : new String[]{"CSV 다시 가져오기", "엑셀 가져오기 (.xlsx)", "전체 열 검색 및 행 선택", "DB 연결 해제"};
        new AlertDialog.Builder(this).setTitle("데이터 소스")
                .setItems(items, (d, which) -> {
                    if (which == 0) openDocument("text/*", OPEN_CSV);
                    else if (which == 1) openDocument("application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", OPEN_XLSX);
                    else if (which == 2) showRowPicker();
                    else {
                        csvTable = null;
                        selectedRow.clear(); canvasView.previewRow(selectedRow);
                        dataStatus.setText("DB 연결 안 됨");
                        setStatus(sourceName + " 연결을 해제했습니다.", false);
                    }
                }).show();
    }

    private void showRowPicker() {
        if (csvTable == null) { showError("CSV 파일을 먼저 가져오세요."); return; }
        LinearLayout box = dialogBox();
        EditText search = edit("", InputType.TYPE_CLASS_TEXT);
        search.setHint("모든 열에서 검색");
        TextView count = text("", 11, COLOR_MUTED, false);
        LinearLayout rows = new LinearLayout(this);
        rows.setOrientation(LinearLayout.VERTICAL);
        box.addView(inputGroup("검색", search));
        box.addView(count);
        box.addView(rows);
        Runnable refresh = () -> populateRows(rows, count, csvTable.search(search.getText().toString()));
        search.addTextChangedListener(new TextWatcher() {
            public void beforeTextChanged(CharSequence s, int start, int count, int after) {}
            public void onTextChanged(CharSequence s, int start, int before, int count) { refresh.run(); }
            public void afterTextChanged(Editable s) {}
        });
        refresh.run();
        new AlertDialog.Builder(this).setTitle("CSV".equals(sourceName) ? "CSV 행 선택" : "엑셀 행 선택")
                .setView(dialogScroll(box)).setNegativeButton("닫기", null).show();
    }

    private void populateRows(LinearLayout holder, TextView count, List<Integer> indexes) {
        holder.removeAllViews();
        count.setText("검색 결과 " + indexes.size() + "건");
        int limit = Math.min(indexes.size(), 100);
        for (int i = 0; i < limit; i++) {
            int rowIndex = indexes.get(i);
            Button row = actionButton(csvTable.summary(rowIndex), false, v -> {
                selectedRow = new LinkedHashMap<>(csvTable.rows.get(rowIndex));
                canvasView.previewRow(selectedRow);
                dataStatus.setText("선택 행 | " + csvTable.summary(rowIndex));
                setStatus(sourceName + " 행을 선택했습니다. {{열이름}} 객체가 선택 값으로 출력됩니다.", false);
            });
            row.setGravity(Gravity.LEFT | Gravity.CENTER_VERTICAL);
            row.setTextSize(11);
            holder.addView(row, bottomMargin(dp(4)));
        }
        if (indexes.size() > limit) holder.addView(note("검색 결과가 많아 처음 100건만 표시합니다. 검색어를 더 입력하세요."));
    }

    private void showPcTransfer() {
        if (!sendButton.isEnabled()) { showError("진행 중인 작업을 먼저 확인하세요."); return; }
        final String payload;
        final LabelTemplate doc = resolvedTemplate();
        try {
            if (doc.elements.isEmpty()) throw new IllegalArgumentException("먼저 도안을 여세요.");
            for (LabelElement item : doc.elements) {
                if (item.value.contains("{{") || item.value.contains("}}"))
                    throw new IllegalArgumentException("데이터 행과 연결할 열을 확인하세요.");
            }
            payload = TemplateJson.encode(doc);
        } catch (Exception ex) { showError(safeMessage(ex)); return; }
        EditText host = edit("", InputType.TYPE_CLASS_TEXT);
        EditText code = edit("", InputType.TYPE_CLASS_TEXT | InputType.TYPE_TEXT_VARIATION_PASSWORD);
        LinearLayout fields = dialogBox();
        fields.addView(note("PC에서 ChaeumReceiver를 열고 수신 시작을 누르세요. 선택한 행의 값만 도안에 반영됩니다. 출력은 PC에서 직접 진행하세요."));
        fields.addView(inputGroup("PC IP 주소", host));
        fields.addView(inputGroup("일회용 연결 코드", code));
        AlertDialog dialog = new AlertDialog.Builder(this).setTitle("PC로 보내기")
                .setView(dialogScroll(fields)).setPositiveButton("전송 확인", null).setNegativeButton("취소", null).create();
        dialog.setOnShowListener(x -> dialog.getButton(-1).setOnClickListener(v -> {
            String ip = host.getText().toString().trim();
            String pin;
            try {
                if (ip.isEmpty()) throw new IllegalArgumentException("PC IP를 입력하세요.");
                pin = PcTransfer.normalize(code.getText().toString());
            } catch (IllegalArgumentException e) { showError(e.getMessage()); return; }
            new AlertDialog.Builder(this).setTitle("PC로 도안 전송")
                .setMessage(ip + "에 객체 " + doc.elements.size() + "개를 보냅니다. 수신 후 PC에서 저장해야 합니다.")
                .setNegativeButton("취소", null).setPositiveButton("보내기", (d,w) -> {
                    dialog.dismiss();
                    setBusy(true,"전송 중");
                    new Thread(() -> {
                        try {
                            PcTransfer.send(ip, pin, payload);
                            runOnUiThread(() -> { setBusy(false,"연결 확인"); setStatus("PC 수신 완료 · PC에서 저장 및 출력하세요.", false); });
                        } catch (Exception e) {
                            runOnUiThread(() -> { setBusy(false,"연결 확인"); showError("PC 수신을 확인하지 못했습니다. PC에서 저장 여부와 연결 코드를 확인하세요."); });
                        }
                    }).start();
                }).show();
        }));
        dialog.show();
    }

    private void showSettingsDialog() {
        EditText width = edit(format(canvasView.template().widthMm), decimalType());
        EditText height = edit(format(canvasView.template().heightMm), decimalType());
        EditText ip = edit(printerIp, InputType.TYPE_CLASS_TEXT);
        EditText port = edit(String.valueOf(printerPort), InputType.TYPE_CLASS_NUMBER);
        Spinner brand = spinner(BRAND_LABELS); brand.setSelection(brandIndex);
        Spinner dpiSpinner = spinner(DPI_LABELS); dpiSpinner.setSelection(indexOf(DPI_VALUES, dpi));
        Spinner media = spinner(MEDIA_LABELS); media.setSelection(mediaIndex);
        Spinner after = spinner(AFTER_LABELS); after.setSelection(afterIndex);
        LinearLayout box = dialogBox();
        box.addView(twoColumn(inputGroup("라벨 가로(mm)", width), inputGroup("라벨 세로(mm)", height)));
        View network = twoColumn(inputGroup("프린터 IP", ip), inputGroup("포트", port));
        String[] chosen = {pairedAddress};
        android.widget.CheckBox radio = new android.widget.CheckBox(this);
        radio.setText("블루투스 프린터 (SPP)");
        radio.setChecked(!pairedAddress.isEmpty());
        Button choose = actionButton(pairedAddress.isEmpty() ? "페어링 기기 선택" : pairedAddress, false, v -> {
            if (Build.VERSION.SDK_INT >= 31 && checkSelfPermission(PairedPrinter.PERMISSION) != 0) {
                requestPermissions(new String[]{PairedPrinter.PERMISSION}, 227);
                android.widget.Toast.makeText(this, "권한 허용 후 기기 선택을 다시 누르세요.", android.widget.Toast.LENGTH_LONG).show();
                return;
            }
            try {
                Map<String,String> paired = PairedPrinter.devices();
                String[] addresses = paired.keySet().toArray(new String[0]);
                new AlertDialog.Builder(this).setTitle("페어링 기기 선택")
                    .setItems(paired.values().toArray(new String[0]), (d,i) -> {
                        chosen[0] = addresses[i];
                        ((Button)v).setText(paired.get(chosen[0]));
                    }).show();
            } catch (RuntimeException ex) { showError(safeMessage(ex)); }
        });
        Runnable refresh = () -> {
            network.setVisibility(radio.isChecked() ? View.GONE : View.VISIBLE);
            choose.setVisibility(radio.isChecked() ? View.VISIBLE : View.GONE);
        };
        radio.setOnCheckedChangeListener((v,on) -> refresh.run());
        refresh.run();
        if (getPackageName().endsWith(".preview")) box.addView(radio);
        box.addView(choose);
        box.addView(network);
        box.addView(twoColumn(inputGroup("브랜드", brand), inputGroup("해상도", dpiSpinner)));
        box.addView(twoColumn(inputGroup("용지 유형", media), inputGroup("인쇄 후 작업", after)));
        box.addView(note("LAN은 같은 네트워크에서, 블루투스는 이미 페어링한 SPP 장비에서 사용하세요. BLE 전용 장비는 지원하지 않습니다."));
        AlertDialog dialog = new AlertDialog.Builder(this).setTitle("프린터 설정")
                .setView(dialogScroll(box)).setNegativeButton("취소", null)
                .setPositiveButton("저장", null).create();
        dialog.setOnShowListener(x -> dialog.getButton(AlertDialog.BUTTON_POSITIVE).setOnClickListener(v -> {
            try {
                float w = parseFloat(width, "라벨 가로");
                float h = parseFloat(height, "라벨 세로");
                int p = radio.isChecked() ? printerPort : parseInt(port, "포트");
                if (w < 10 || h < 10 || w > 300 || h > 300) throw new IllegalArgumentException("라벨 크기는 10~300mm 범위로 입력하세요.");
                if (p < 1 || p > 65535) throw new IllegalArgumentException("포트는 1~65535 범위로 입력하세요.");
                if (radio.isChecked() && chosen[0].isEmpty()) throw new IllegalArgumentException("블루투스 장비를 선택하세요.");
                if (!radio.isChecked() && ip.getText().toString().trim().isEmpty()) throw new IllegalArgumentException("프린터 IP를 입력하세요.");
                PrinterSettings candidate = new PrinterSettings(BRAND_VALUES[brand.getSelectedItemPosition()],
                        ip.getText().toString().trim(), p, DPI_VALUES[dpiSpinner.getSelectedItemPosition()], printQty,
                        MEDIA_VALUES[media.getSelectedItemPosition()], AFTER_VALUES[after.getSelectedItemPosition()]);
                LabelCommandRenderer.render(candidate, sampleTemplateForValidation());
                pairedAddress = radio.isChecked() ? chosen[0] : "";
                if (!radio.isChecked()) printerIp = ip.getText().toString().trim();
                printerPort = p;
                brandIndex = brand.getSelectedItemPosition();
                dpi = DPI_VALUES[dpiSpinner.getSelectedItemPosition()];
                mediaIndex = media.getSelectedItemPosition();
                afterIndex = after.getSelectedItemPosition();
                canvasView.resizeTemplate(w, h);
                saveSettings();
                setStatus("프린터 설정을 저장했습니다.", false);
                dialog.dismiss();
            } catch (RuntimeException ex) { showError(ex.getMessage()); }
        }));
        dialog.show();
    }

    private LabelTemplate sampleTemplateForValidation() {
        LabelTemplate sample = new LabelTemplate();
        sample.addText("설정 확인");
        return sample;
    }

    private void showPropertyDialog() {
        LabelElement selected = canvasView.template().selected();
        if (selected == null) { showError("먼저 캔버스에서 객체를 선택하세요."); return; }
        EditText value = edit(selected.value, InputType.TYPE_CLASS_TEXT | InputType.TYPE_TEXT_FLAG_MULTI_LINE);
        value.setSingleLine(false); value.setMinLines(2);
        EditText x = edit(format(selected.xMm), decimalType());
        EditText y = edit(format(selected.yMm), decimalType());
        EditText w = edit(format(selected.widthMm), decimalType());
        EditText h = edit(format(selected.heightMm), decimalType());
        EditText textSize = edit(format(selected.textSizeMm), decimalType());
        EditText stroke = edit(format(selected.strokeMm), decimalType());
        Spinner rotation = spinner(ROTATION_LABELS); rotation.setSelection(indexOf(ROTATION_VALUES, selected.rotation));
        LinearLayout box = dialogBox();
        if (!LabelElement.TYPE_BOX.equals(selected.type) && !LabelElement.TYPE_LINE.equals(selected.type)) box.addView(inputGroup("값 / {{열이름}}", value));
        box.addView(twoColumn(inputGroup("X(mm)", x), inputGroup("Y(mm)", y)));
        box.addView(twoColumn(inputGroup("W(mm)", w), inputGroup("H(mm)", h)));
        box.addView(twoColumn(inputGroup("글자 크기(mm)", textSize), inputGroup("선 두께(mm)", stroke)));
        box.addView(inputGroup("방향", rotation));
        box.addView(twoColumn(actionButton("복제", false, v -> { canvasView.duplicateSelected(); setStatus("객체를 복제했습니다.", false); }),
                actionButton("삭제", true, v -> { canvasView.deleteSelected(); setStatus("객체를 삭제했습니다.", false); })));
        AlertDialog dialog = new AlertDialog.Builder(this).setTitle((selected.code39 ? "Code39" : typeLabel(selected.type)) + " 속성")
                .setView(dialogScroll(box)).setNegativeButton("취소", null).setPositiveButton("적용", null).create();
        dialog.setOnShowListener(ignore -> dialog.getButton(AlertDialog.BUTTON_POSITIVE).setOnClickListener(v -> {
            try {
                float nextX = parseFloat(x, "X"), nextY = parseFloat(y, "Y");
                float nextW = parseFloat(w, "W"), nextH = parseFloat(h, "H");
                float nextSize = parseFloat(textSize, "글자 크기"), nextStroke = parseFloat(stroke, "선 두께");
                if (!(nextW > 0 && nextH > 0 && nextSize > 0 && nextStroke > 0))
                    throw new IllegalArgumentException("크기와 두께는 0보다 커야 합니다.");
                selected.value = value.getText().toString().trim();
                selected.xMm = nextX; selected.yMm = nextY;
                selected.widthMm = nextW; selected.heightMm = nextH;
                selected.textSizeMm = nextSize; selected.strokeMm = nextStroke;
                int nextRotation = ROTATION_VALUES[rotation.getSelectedItemPosition()];
                if (LabelElement.TYPE_LINE.equals(selected.type) && nextRotation % 180 != selected.rotation % 180) {
                    selected.widthMm = nextH;
                    selected.heightMm = nextW;
                }
                selected.rotation = nextRotation;
                selected.clamp(canvasView.template().widthMm, canvasView.template().heightMm);
                canvasView.refresh(); updateSelection(selected); setStatus("객체 속성을 적용했습니다.", false); dialog.dismiss();
            } catch (RuntimeException ex) { showError(ex.getMessage()); }
        }));
        dialog.show();
    }

    private void showPrintDialog() {
        EditText qty = edit(String.valueOf(printQty), InputType.TYPE_CLASS_NUMBER);
        LinearLayout box = dialogBox();
        box.addView(inputGroup("출력 매수 (1~100)", qty));
        box.addView(note(selectedRow.isEmpty() ? "템플릿의 현재 값을 출력합니다." : "선택한 데이터 행의 값으로 출력합니다."));
        AlertDialog dialog = new AlertDialog.Builder(this).setTitle("출력")
                .setView(box).setNegativeButton("취소", null).setPositiveButton("내용 확인", null).create();
        dialog.setOnShowListener(ignore -> dialog.getButton(AlertDialog.BUTTON_POSITIVE).setOnClickListener(v -> {
            try {
                int parsed = parseInt(qty, "출력 매수");
                if (parsed < 1 || parsed > 100) throw new IllegalArgumentException("출력 매수는 1~100 사이여야 합니다.");
                PrinterSettings settings = collectPrinterSettings(parsed);
                LabelTemplate template = resolvedTemplate();
                RenderedCommand command = LabelCommandRenderer.render(settings, template);
                String device = pairedAddress;
                StringBuilder summary = new StringBuilder(BRAND_LABELS[brandIndex])
                        .append(" · ").append(device.isEmpty() ? settings.ipAddress + ":" + settings.port : "SPP " + device)
                        .append("\n").append(format(template.widthMm)).append(" × ").append(format(template.heightMm))
                        .append(" mm · ").append(settings.dpi).append(" dpi · ").append(parsed).append("장")
                        .append("\n").append(MEDIA_LABELS[mediaIndex]).append(" · ").append(AFTER_LABELS[afterIndex]);
                for (LabelElement item : template.elements) {
                    if (item.value != null && !item.value.isEmpty()) summary.append("\n").append(item.value);
                }
                new AlertDialog.Builder(this).setTitle("전송 전 확인").setMessage(summary)
                        .setNegativeButton("돌아가기", null)
                        .setPositiveButton("프린터로 전송", (d, w) -> {
                            printQty = parsed;
                            saveSettings();
                            dialog.dismiss();
                            sendLabel(settings, command, device);
                        }).show();
            } catch (RuntimeException ex) { showError(ex.getMessage()); }
        }));
        dialog.show();
    }

    private void checkConnection() {
        PrinterSettings settings;
        try { settings = collectPrinterSettings(printQty); }
        catch (RuntimeException ex) { showError(ex.getMessage()); return; }
        String device = pairedAddress;
        setBusy(true, "연결 확인 중...");
        new Thread(() -> {
            try {
                if (device.isEmpty()) PrinterSender.checkConnection(settings);
                else PairedPrinter.transfer(device, null);
                runOnUiThread(() -> { setBusy(false, "연결됨"); setStatus("프린터 연결을 확인했습니다.", false); });
            } catch (Exception ex) {
                runOnUiThread(() -> { setBusy(false, "연결 확인"); showError("프린터 연결 실패: " + safeMessage(ex)); });
            }
        }).start();
    }

    private void sendLabel(PrinterSettings settings, RenderedCommand command, String device) {
        setBusy(true, "전송 중...");
        new Thread(() -> {
            try {
                if (device.isEmpty()) PrinterSender.send(settings, command);
                else PairedPrinter.transfer(device, command);
                runOnUiThread(() -> { setBusy(false, "연결 확인"); setStatus("명령 전송 완료. 실제 라벨 배출 상태를 확인하세요.", false); });
            } catch (Exception ex) {
                runOnUiThread(() -> {
                    setBusy(false, "연결 확인");
                    showError("출력 전송 실패: " + safeMessage(ex) + "\n중복 출력을 막기 위해 실제 배출 여부를 먼저 확인하세요. 미출력 시 다시 시도할 수 있습니다.");
                });
            }
        }).start();
    }

    private LabelTemplate resolvedTemplate() {
        return selectedRow.isEmpty() ? canvasView.template() : TemplateJson.resolve(canvasView.template(), selectedRow);
    }

    private PrinterSettings collectPrinterSettings(int qty) {
        if (pairedAddress.isEmpty() && printerIp.trim().isEmpty()) throw new IllegalArgumentException("프린터 IP를 설정하세요.");
        return new PrinterSettings(BRAND_VALUES[brandIndex], printerIp, printerPort, dpi, qty,
                MEDIA_VALUES[mediaIndex], AFTER_VALUES[afterIndex]);
    }

    private void showInputDialog(String title, String initial, ValueCallback callback) {
        EditText input = edit(initial, InputType.TYPE_CLASS_TEXT);
        input.setSelectAllOnFocus(true);
        AlertDialog dialog = new AlertDialog.Builder(this).setTitle(title).setView(input)
                .setNegativeButton("취소", null).setPositiveButton("추가", null).create();
        dialog.setOnShowListener(ignore -> dialog.getButton(AlertDialog.BUTTON_POSITIVE).setOnClickListener(v -> {
            String value = input.getText().toString().trim();
            if (value.isEmpty()) showError("값을 입력하세요.");
            else { callback.apply(value); setStatus("객체를 추가했습니다.", false); dialog.dismiss(); }
        }));
        dialog.show();
    }

    @Override
    protected void onActivityResult(int requestCode, int resultCode, Intent data) {
        super.onActivityResult(requestCode, resultCode, data);
        if (requestCode == OPEN_OCR) {
            if (resultCode == RESULT_OK && data != null && data.getStringExtra("line") != null) {
                showInputDialog("원본과 글자·숫자를 확인하세요", data.getStringExtra("line"), canvasView::addText);
            }
            return;
        }
        if (resultCode != RESULT_OK || data == null || data.getData() == null) return;
        Uri uri = data.getData();
        try {
            if (requestCode == SAVE_TEMPLATE) {
                writeText(uri, TemplateJson.encode(canvasView.template()));
                setStatus("JSON 템플릿을 저장했습니다.", false);
            } else if (requestCode == OPEN_FOREIGN) {
                openForeign(uri, 0);
            } else if (requestCode == OPEN_TEMPLATE) {
                previewImport(TemplateJson.decode(readText(uri)));
            } else if (requestCode == OPEN_XLSX) {
                openWorkbook(uri);
            } else if (requestCode == OPEN_CSV) {
                csvTable = CsvTable.parse(readText(uri));
                sourceName = "CSV";
                selectedRow.clear(); canvasView.previewRow(selectedRow);
                dataStatus.setText("CSV 연결됨 | " + csvTable.rows.size() + "행 | 출력 행 미선택");
                setStatus("CSV를 가져왔습니다. DB 메뉴에서 행을 선택하세요.", false);
                showRowPicker();
            }
        } catch (Exception ex) { showError("파일 처리 실패: " + safeMessage(ex)); }
    }

    private void openForeign(Uri uri, int sample) {
        AlertDialog loading = new AlertDialog.Builder(this).setMessage("도안 구조 확인 중…").setCancelable(false).show();
        new Thread(() -> {
            try {
                java.io.ByteArrayOutputStream buffer = new java.io.ByteArrayOutputStream();
                if (sample == 0) {
                    try (InputStream input = getContentResolver().openInputStream(uri)) {
                        if (input == null) throw new IOException("파일을 열 수 없습니다.");
                        byte[] block = new byte[8192];
                        int n;
                        while ((n = input.read(block)) != -1) {
                            if (buffer.size() + n > 16 * 1024 * 1024) throw new IOException("16MB를 초과했습니다.");
                            buffer.write(block, 0, n);
                        }
                    }
                }
                Class<?> reader = Class.forName("com.geoboki.labeldesigner.DocumentReader");
                String json = (String) reader.getMethod("decode", android.content.Context.class, byte[].class, int.class)
                        .invoke(null, this, buffer.toByteArray(), sample);
                LabelTemplate imported = TemplateJson.decode(json);
                runOnUiThread(() -> {
                    if (isFinishing() || isDestroyed()) return;
                    loading.dismiss();
                    previewImport(imported, true);
                });
            } catch (Exception ex) {
                runOnUiThread(() -> {
                    if (isFinishing() || isDestroyed()) return;
                    loading.dismiss();
                    Throwable cause = ex.getCause();
                    String msg = cause == null ? ex.getMessage() : cause.getMessage();
                    if (msg == null || !msg.startsWith("ValueError: ")) msg = "지원 범위와 파일 상태를 확인하세요.";
                    showError("도안을 열지 못했습니다. 기존 작업을 유지합니다.\\n" + msg.replace("ValueError: ", ""));
                });
            }
        }).start();
    }

    private void previewImport(LabelTemplate imported) { previewImport(imported, false); }

    private void previewImport(LabelTemplate imported, boolean foreign) {
        String summary = format(imported.widthMm) + " × " + format(imported.heightMm) + " mm · 객체 "
                + imported.elements.size() + "개";
        new AlertDialog.Builder(this).setTitle("도안 불러오기")
                .setMessage(summary + (foreign ? "\n편집용 사본입니다. DB 연결은 옮겨지지 않습니다. 인쇄 전 값과 위치를 확인하세요." : "") + "\n현재 편집 내용과 선택 행이 초기화됩니다. PC 글꼴·정렬은 달라질 수 있습니다. 원본은 유지됩니다.")
                .setNegativeButton("취소", null).setPositiveButton("불러오기", (d,w) -> {
                    canvasView.loadTemplate(imported);
                    selectedRow.clear(); canvasView.previewRow(selectedRow);
                    dataStatus.setText(csvTable == null ? "DB 연결 안 됨" : sourceName + " 연결됨 | 출력 행 미선택");
                    setStatus("도안을 불러왔습니다. " + summary, false);
                }).show();
    }

    private void openWorkbook(Uri uri) {
        AlertDialog loading = new AlertDialog.Builder(this).setMessage("엑셀을 읽고 있습니다…")
                .setCancelable(false).show();
        new Thread(() -> {
            try {
                CsvTable imported = XlsxTable.read(getContentResolver().openInputStream(uri));
                runOnUiThread(() -> {
                    if (isFinishing() || isDestroyed()) return;
                    loading.dismiss();
                    csvTable = imported;
                    sourceName = "엑셀";
                    selectedRow.clear(); canvasView.previewRow(selectedRow);
                    dataStatus.setText("엑셀 연결됨 | " + imported.rows.size() + "행 | 출력 행 미선택");
                    setStatus("출력할 행을 선택하세요.", false);
                    showRowPicker();
                });
            } catch (Exception ex) {
                runOnUiThread(() -> {
                    if (isFinishing() || isDestroyed()) return;
                    loading.dismiss();
                    showError("엑셀 가져오기 실패. 기존 데이터를 유지합니다. " + safeMessage(ex));
                });
            }
        }).start();
    }

    private void openDocument(String type, int code) {
        Intent intent = new Intent(Intent.ACTION_OPEN_DOCUMENT);
        intent.addCategory(Intent.CATEGORY_OPENABLE); intent.setType(type); startActivityForResult(intent, code);
    }

    private void createDocument(String type, String name, int code) {
        Intent intent = new Intent(Intent.ACTION_CREATE_DOCUMENT);
        intent.addCategory(Intent.CATEGORY_OPENABLE); intent.setType(type); intent.putExtra(Intent.EXTRA_TITLE, name); startActivityForResult(intent, code);
    }

    private String readText(Uri uri) throws IOException {
        try (InputStream stream = getContentResolver().openInputStream(uri)) {
            return readStream(stream);
        }
    }

    private String readStream(InputStream stream) throws IOException {
        if (stream == null) throw new IOException("파일을 열 수 없습니다.");
        InputStreamReader reader = new InputStreamReader(stream, StandardCharsets.UTF_8.newDecoder());
        char[] chunk = new char[4096];
        int count;
        StringBuilder result = new StringBuilder();
        while ((count = reader.read(chunk)) != -1) {
            if (result.length() + count > 1024 * 1024) throw new IOException("100만 자 이내의 파일을 선택하세요.");
            result.append(chunk, 0, count);
        }
        return result.toString();
    }

    private void writeText(Uri uri, String content) throws IOException {
        try (OutputStream stream = getContentResolver().openOutputStream(uri, "wt")) {
            if (stream == null) throw new IOException("저장 위치를 열 수 없습니다.");
            stream.write(content.getBytes(StandardCharsets.UTF_8)); stream.flush();
        }
    }

    private void loadSettings() {
        SharedPreferences p = getSharedPreferences("chaeumlab_printer", MODE_PRIVATE);
        pairedAddress = p.getString("paired", "");
        printerIp = p.getString("ip", printerIp); printerPort = p.getInt("port", printerPort);
        dpi = p.getInt("dpi", dpi); printQty = p.getInt("qty", printQty);
        brandIndex = clampIndex(p.getInt("brand", 0), BRAND_VALUES.length);
        mediaIndex = clampIndex(p.getInt("media", 0), MEDIA_VALUES.length);
        afterIndex = clampIndex(p.getInt("after", 0), AFTER_VALUES.length);
    }

    private void saveSettings() {
        getSharedPreferences("chaeumlab_printer", MODE_PRIVATE).edit()
                .putString("paired", pairedAddress).putString("ip", printerIp).putInt("port", printerPort).putInt("dpi", dpi).putInt("qty", printQty)
                .putInt("brand", brandIndex).putInt("media", mediaIndex).putInt("after", afterIndex).apply();
    }

    private void updateSelection(LabelElement element) {
        if (selectedTitle == null) return;
        selectedTitle.setText(element == null ? "선택된 객체 없음 | 캔버스를 터치하세요"
                : (element.code39 ? "Code39" : typeLabel(element.type)) + " 선택 | X " + format(element.xMm) + " / Y " + format(element.yMm) + " / " + element.rotation + "도 | 눌러서 편집");
    }

    private String typeLabel(String type) {
        if (LabelElement.TYPE_BARCODE.equals(type)) return "1D 바코드";
        if (LabelElement.TYPE_QR.equals(type)) return "QR 코드";
        if (LabelElement.TYPE_BOX.equals(type)) return "박스";
        if (LabelElement.TYPE_LINE.equals(type)) return "선";
        return "텍스트";
    }

    private void setBusy(boolean busy, String connectionText) {
        sendButton.setEnabled(!busy); connectionButton.setEnabled(!busy);
        sendButton.setText(busy ? "처리 중" : "출력"); connectionButton.setText(busy ? connectionText : "연결 확인");
    }

    private void setStatus(String message, boolean error) {
        statusText.setText(message); statusText.setTextColor(error ? Color.rgb(254, 226, 226) : Color.rgb(226, 245, 232));
    }

    private void showError(String message) {
        setStatus(message, true);
        new AlertDialog.Builder(this).setTitle("확인 필요").setMessage(message).setPositiveButton("확인", null).show();
    }

    private LinearLayout card(String titleValue) {
        LinearLayout card = new LinearLayout(this); card.setOrientation(LinearLayout.VERTICAL);
        card.setPadding(dp(11), dp(9), dp(11), dp(11)); card.setLayoutParams(bottomMargin(dp(8)));
        card.setBackground(rounded(COLOR_CARD, COLOR_LINE, dp(10)));
        if (Build.VERSION.SDK_INT >= 21) card.setElevation(dp(1));
        if (titleValue != null) { TextView title = text(titleValue, 15, COLOR_PRIMARY, true); title.setPadding(0, 0, 0, dp(7)); card.addView(title); }
        return card;
    }

    private LinearLayout dialogBox() { LinearLayout box = new LinearLayout(this); box.setOrientation(LinearLayout.VERTICAL); box.setPadding(dp(18), dp(8), dp(18), dp(6)); return box; }
    private ScrollView dialogScroll(View child) { ScrollView scroll = new ScrollView(this); scroll.addView(child); return scroll; }
    private LinearLayout inputGroup(String labelValue, View input) { LinearLayout g = new LinearLayout(this); g.setOrientation(LinearLayout.VERTICAL); g.setPadding(0, dp(5), 0, dp(4)); TextView label = text(labelValue, 12, COLOR_TEXT, true); label.setPadding(0, 0, 0, dp(3)); g.addView(label); g.addView(input); return g; }
    private LinearLayout twoColumn(View left, View right) { LinearLayout row = new LinearLayout(this); row.setOrientation(LinearLayout.HORIZONTAL); row.setBaselineAligned(false); LinearLayout.LayoutParams lp = new LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1); lp.setMargins(0, 0, dp(5), 0); row.addView(left, lp); LinearLayout.LayoutParams rp = new LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1); rp.setMargins(dp(5), 0, 0, 0); row.addView(right, rp); return row; }
    private LinearLayout buttonRow(View a, View b, View c) { LinearLayout row = new LinearLayout(this); row.setOrientation(LinearLayout.HORIZONTAL); row.addView(a, buttonParams(0, 3)); row.addView(b, buttonParams(3, 3)); row.addView(c, buttonParams(3, 0)); return row; }
    private LinearLayout.LayoutParams buttonParams(int l, int r) { LinearLayout.LayoutParams p = new LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1); p.setMargins(dp(l), dp(3), dp(r), dp(3)); return p; }
    private EditText edit(String value, int type) { EditText f = new EditText(this); f.setSingleLine(true); f.setText(value); f.setInputType(type); f.setTextSize(14); f.setTextColor(COLOR_TEXT); f.setPadding(dp(10), 0, dp(10), 0); f.setMinHeight(dp(42)); f.setBackground(rounded(Color.WHITE, COLOR_LINE, dp(8))); return f; }
    private Spinner spinner(String[] values) { Spinner s = new Spinner(this); ArrayAdapter<String> a = new ArrayAdapter<>(this, android.R.layout.simple_spinner_item, values); a.setDropDownViewResource(android.R.layout.simple_spinner_dropdown_item); s.setAdapter(a); s.setMinimumHeight(dp(42)); s.setBackground(rounded(Color.WHITE, COLOR_LINE, dp(8))); return s; }
    private Button actionButton(String value, boolean danger, View.OnClickListener listener) { Button b = new Button(this); b.setText(value); b.setAllCaps(false); b.setTextSize(11); b.setTypeface(Typeface.DEFAULT_BOLD); b.setMinHeight(dp(40)); b.setTextColor(danger ? COLOR_DANGER : COLOR_PRIMARY); b.setBackground(rounded(Color.WHITE, danger ? Color.rgb(252, 165, 165) : COLOR_LINE, dp(8))); b.setOnClickListener(listener); return b; }
    private TextView text(String value, int size, int color, boolean bold) { TextView t = new TextView(this); t.setText(value); t.setTextSize(size); t.setTextColor(color); if (bold) t.setTypeface(Typeface.DEFAULT_BOLD); return t; }
    private TextView note(String value) { TextView t = text(value, 11, COLOR_MUTED, false); t.setPadding(0, dp(6), 0, dp(3)); return t; }
    private GradientDrawable rounded(int fill, int stroke, int radius) { GradientDrawable d = new GradientDrawable(); d.setColor(fill); d.setCornerRadius(radius); d.setStroke(1, stroke); return d; }
    private GradientDrawable gradient(int start, int end, int radius) { GradientDrawable d = new GradientDrawable(GradientDrawable.Orientation.LEFT_RIGHT, new int[]{start, end}); d.setCornerRadius(radius); return d; }
    private LinearLayout.LayoutParams bottomMargin(int bottom) { LinearLayout.LayoutParams p = new LinearLayout.LayoutParams(LinearLayout.LayoutParams.MATCH_PARENT, LinearLayout.LayoutParams.WRAP_CONTENT); p.setMargins(0, 0, 0, bottom); return p; }
    private int parseInt(EditText field, String label) { try { return Integer.parseInt(field.getText().toString().trim()); } catch (NumberFormatException ex) { throw new IllegalArgumentException(label + " 값을 숫자로 입력하세요."); } }
    private float parseFloat(EditText field, String label) { try { return Float.parseFloat(field.getText().toString().trim()); } catch (NumberFormatException ex) { throw new IllegalArgumentException(label + " 값을 숫자로 입력하세요."); } }
    private int decimalType() { return InputType.TYPE_CLASS_NUMBER | InputType.TYPE_NUMBER_FLAG_DECIMAL | InputType.TYPE_NUMBER_FLAG_SIGNED; }
    private String format(float value) { return value == Math.round(value) ? String.valueOf(Math.round(value)) : String.format(java.util.Locale.US, "%.1f", value); }
    private int indexOf(int[] values, int target) { for (int i = 0; i < values.length; i++) if (values[i] == target) return i; return 0; }
    private int clampIndex(int value, int length) { return Math.max(0, Math.min(value, length - 1)); }
    private String safeMessage(Exception ex) { return ex.getMessage() == null ? ex.getClass().getSimpleName() : ex.getMessage(); }
    private int dp(int value) { return Math.round(value * getResources().getDisplayMetrics().density); }
    private void animateEntrance() { for (int i = 0; i < root.getChildCount(); i++) { View child = root.getChildAt(i); child.setAlpha(0f); child.setTranslationY(dp(8)); child.animate().alpha(1f).translationY(0f).setStartDelay(i * 35L).setDuration(180).setInterpolator(new DecelerateInterpolator()).start(); } }

    private interface ValueCallback { void apply(String value); }
}
