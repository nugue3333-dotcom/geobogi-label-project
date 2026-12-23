package com.geoboki.labeldesigner;

import android.content.Context;
import android.graphics.Canvas;
import android.graphics.Color;

import android.graphics.Paint;
import android.graphics.RectF;
import android.util.AttributeSet;
import android.view.MotionEvent;
import android.view.View;

final class DesignerCanvasView extends View {
    interface SelectionListener {
        void onSelectionChanged(LabelElement element);
    }

    private final Paint paint = new Paint(Paint.ANTI_ALIAS_FLAG);
    private final Paint textPaint = new Paint(Paint.ANTI_ALIAS_FLAG);
    private final RectF labelRect = new RectF();
    private final LabelTemplate template = new LabelTemplate();
    private SelectionListener listener;
    private java.util.Map<String,String> row = java.util.Collections.emptyMap();

    void previewRow(java.util.Map<String,String> values) {
        row = new java.util.LinkedHashMap<>(values);
        invalidate();
    }
    private float scale = 1f;
    DesignerCanvasView(Context context) {
        super(context);
        init();
    }

    DesignerCanvasView(Context context, AttributeSet attrs) {
        super(context, attrs);
        init();
    }

    LabelTemplate template() {
        return template;
    }

    void setSelectionListener(SelectionListener listener) {
        this.listener = listener;
    }

    void addText(String value) {
        checkpoint();
        notifySelection(template.addText(value));
        invalidate();
    }

    void addBarcode(String value) {
        checkpoint();
        notifySelection(template.addBarcode(value));
        invalidate();
    }

    void addQr(String value) {
        checkpoint();
        notifySelection(template.addQr(value));
        invalidate();
    }

    void addBox() {
        checkpoint();
        notifySelection(template.addBox());
        invalidate();
    }

    void addLine() {
        checkpoint();
        notifySelection(template.addLine());
        invalidate();
    }

    void newBlankTemplate() {
        template.clear();
        resetHistory();
        notifySelection(null);
        invalidate();
    }

    void loadTemplate(LabelTemplate loaded) {
        template.replaceWith(loaded);
        resetHistory();
        notifySelection(null);
        invalidate();
    }

    void deleteSelected() {
        checkpoint();
        template.deleteSelected();
        notifySelection(null);
        invalidate();
    }

    void duplicateSelected() {
        checkpoint();
        template.duplicateSelected();
        notifySelection(template.selected());
        invalidate();
    }

    void centerSelected() {
        checkpoint();
        template.centerSelected();
        notifySelection(template.selected());
        invalidate();
    }

    void resizeTemplate(float widthMm, float heightMm) {
        if(template.widthMm!=widthMm || template.heightMm!=heightMm) {
            checkpoint();
            template.resize(widthMm, heightMm);
            fit();
        }
        notifySelection(template.selected());
        invalidate();
    }

    void refresh() {
        template.normalize();
        invalidate();
    }

    private void init() {
        setLayerType(View.LAYER_TYPE_SOFTWARE, null);
        setBackgroundColor(Color.rgb(232, 238, 245));
        textPaint.setColor(Color.rgb(17, 24, 39));
        textPaint.setSubpixelText(true);
    }

    @Override
    protected void onDraw(Canvas canvas) {
        super.onDraw(canvas);
        computeLabelRect();
        drawWorkspace(canvas);
        canvas.save();
        canvas.clipRect(labelRect);
        if (grid) drawGrid(canvas);
        drawElements(canvas);
        canvas.restore();
        rulers(canvas);
        if(template.selected()!=null) drawSelection(canvas,elementRect(template.selected()));
    }

    private static final class State {
        final LabelTemplate data = new LabelTemplate();
        final long revision;
        State(LabelTemplate t, long revision) {
            this.revision = revision;
            data.widthMm = t.widthMm;
            data.heightMm = t.heightMm;
            data.selectedId = t.selectedId;
            for (LabelElement e : t.elements) {
                LabelElement copy = e.copyOffset();
                copy.id = e.id;
                copy.xMm = e.xMm;
                copy.yMm = e.yMm;
                data.elements.add(copy);
            }
        }
    }
    private final java.util.ArrayDeque<State> past = new java.util.ArrayDeque<>();
    private final java.util.ArrayDeque<State> future = new java.util.ArrayDeque<>();
    private long revision, nextRevision, savedRevision;
    private State gesture;
    private int corner;
    private float downX, downY, panX, panY, startPanX, startPanY;
    private boolean moved, multiple;
    private long lastTap;
    private String tapped;
    private float pinchDistance, initialZoom, focusX, focusY;
    float zoom = 1;
    boolean grid = true;
    Runnable editor;
    boolean changed() { return revision != savedRevision; }
    boolean canUndo() { return !past.isEmpty(); }
    boolean canRedo() { return !future.isEmpty(); }
    void saved() { savedRevision = revision; notifySelection(template.selected()); }
    private void resetHistory() {
        past.clear();
        future.clear();
        savedRevision = revision = ++nextRevision;
        fit();
    }
    void checkpoint() { record(new State(template,revision)); }
    private void record(State previous) {
        if (past.size() >= 40) past.removeLast();
        past.push(previous);
        future.clear();
        revision = ++nextRevision;
    }
    void history(boolean redo) {
        java.util.ArrayDeque<State> from = redo ? future : past;
        if (from.isEmpty()) return;
        (redo ? past : future).push(new State(template,revision));
        State s = from.pop();
        boolean resize = template.widthMm != s.data.widthMm || template.heightMm != s.data.heightMm;
        restore(s);
        if (resize) fit();
    }
    private void restore(State s) {
        template.replaceWith(s.data);
        template.selectedId = s.data.selectedId;
        revision = s.revision;
        notifySelection(template.selected());
        invalidate();
    }
    void fit() {
        zoom = 1;
        panX = panY = 0;
        notifySelection(template.selected());
        invalidate();
    }
    private int handle(float x,float y) {
        if(template.selected()==null) return 0;
        RectF r = elementRect(template.selected());
        float dx = x-r.centerX(), dy = y-r.centerY();
        if (Math.abs(dx)<r.width()*.25f && Math.abs(dy)<r.height()*.25f) return 0;
        if(Math.abs(Math.abs(dx)-r.width()/2)>dp(16) || Math.abs(Math.abs(dy)-r.height()/2)>dp(16)) return 0;
        return (dx<0?1:2) | (dy<0?4:8);
    }
    private float distance(MotionEvent e) {
        return Math.max(1,(float)Math.hypot(e.getX(0)-e.getX(1),e.getY(0)-e.getY(1)));
    }

    @Override public boolean onTouchEvent(MotionEvent event) {
        int action = event.getActionMasked();
        float x = event.getX(), y = event.getY();
        if(action==MotionEvent.ACTION_DOWN) {
            getParent().requestDisallowInterceptTouchEvent(true);
            moved = multiple = false;
            downX = x;
            downY = y;
            startPanX = panX;
            startPanY = panY;
            corner = handle(x,y);
            LabelElement hit = corner==0 ? hitTest(x,y) : template.selected();
            template.selectedId = hit==null ? null : hit.id;
            gesture = hit==null || !hit.editable() ? null : new State(template,revision);
            notifySelection(hit);
            invalidate();
        } else if(action==MotionEvent.ACTION_POINTER_DOWN && event.getPointerCount()==2) {
            if(gesture!=null) restore(gesture);
            gesture = null;
            multiple = true;
            tapped = null;
            pinchDistance = distance(event);
            initialZoom = zoom;
            focusX = ((x+event.getX(1))/2-labelRect.centerX())/zoom;
            focusY = ((y+event.getY(1))/2-labelRect.centerY())/zoom;
        } else if(action==MotionEvent.ACTION_MOVE && multiple && event.getPointerCount()==2) {
            zoom = Math.min(5, Math.max(1, initialZoom*distance(event)/pinchDistance));
            panX = (x+event.getX(1))/2-getWidth()/2f-dp(9)-focusX*zoom;
            panY = (y+event.getY(1))/2-getHeight()/2f-dp(9)-focusY*zoom;
            notifySelection(template.selected());
            invalidate();
        } else if(action==MotionEvent.ACTION_MOVE && !multiple) {
            float dx = x-downX, dy = y-downY;
            if(!moved && Math.hypot(dx,dy)<android.view.ViewConfiguration.get(getContext()).getScaledTouchSlop()) return true;
            moved = true;
            tapped = null;
            if(gesture!=null) {
                LabelElement e = template.selected(), before = gesture.data.selected();
                if(e==null || before==null) return true;
                if(corner==0) {
                    e.xMm = before.xMm + dx/scale;
                    e.yMm = before.yMm + dy/scale;
                } else {
                    resize(e,before,dx/scale,dy/scale);
                }
                e.clamp(template.widthMm,template.heightMm);
                notifySelection(e);
            } else {
                panX = startPanX+dx;
                panY = startPanY+dy;
            }
            invalidate();
        } else if(action==MotionEvent.ACTION_UP || action==MotionEvent.ACTION_CANCEL) {
            getParent().requestDisallowInterceptTouchEvent(false);
            if(gesture!=null) {
                if(action==MotionEvent.ACTION_CANCEL) restore(gesture);
                else if(moved) record(gesture);
                else if(template.selectedId!=null && template.selectedId.equals(tapped)
                        && event.getEventTime()-lastTap < android.view.ViewConfiguration.getDoubleTapTimeout()) {
                    tapped = null;
                    if(editor!=null) editor.run();
                } else {
                    tapped = template.selectedId;
                    lastTap = event.getEventTime();
                }
            } else tapped = null;
            gesture = null;
            notifySelection(template.selected());
            invalidate();
        }
        return true;
    }

    private void resize(LabelElement e, LabelElement original,float dx,float dy) {
        boolean left = (corner&1)!=0, top = (corner&4)!=0;
        float anchorX = original.xMm+(left?original.widthMm:0);
        float anchorY = original.yMm+(top?original.heightMm:0);
        float maxW = left?anchorX:template.widthMm-anchorX;
        float maxH = top?anchorY:template.heightMm-anchorY;
        e.widthMm = Math.min(maxW,original.widthMm+(left?-dx:dx));
        e.heightMm = Math.min(maxH,original.heightMm+(top?-dy:dy));
        if(LabelElement.TYPE_QR.equals(e.type)) {
            float side = Math.abs(dx)>Math.abs(dy)?e.widthMm:e.heightMm;
            e.widthMm = e.heightMm = Math.min(side,Math.min(maxW,maxH));
        } else if(LabelElement.TYPE_LINE.equals(e.type)) {
            if(e.rotation%180==0) e.heightMm = original.heightMm;
            else e.widthMm = original.widthMm;
        }
        e.clamp(template.widthMm,template.heightMm);
        e.xMm = anchorX-(left?e.widthMm:0);
        e.yMm = anchorY-(top?e.heightMm:0);
        if(LabelElement.TYPE_TEXT.equals(e.type))
            e.textSizeMm = original.textSizeMm*e.heightMm/original.heightMm;
    }

    private void computeLabelRect() {
        float availableW = Math.max(1,getWidth()-dp(54)), availableH = Math.max(1,getHeight()-dp(54));
        scale = zoom*Math.min(availableW/template.widthMm,availableH/template.heightMm);
        float w = template.widthMm*scale, h = template.heightMm*scale;
        float limitX = Math.max(0,(w-availableW)/2), limitY = Math.max(0,(h-availableH)/2);
        panX = Math.max(-limitX,Math.min(limitX,panX));
        panY = Math.max(-limitY,Math.min(limitY,panY));
        float left = (getWidth()-w)/2+dp(9)+panX, top = (getHeight()-h)/2+dp(9)+panY;
        labelRect.set(left,top,left+w,top+h);
    }

    private void drawWorkspace(Canvas c) {
        paint.setStyle(Paint.Style.FILL);
        paint.setShader(new android.graphics.LinearGradient(0,0,0,getHeight(),0xffcedff4,0xff91afce,android.graphics.Shader.TileMode.CLAMP));
        c.drawPaint(paint);
        paint.setShader(null);
        RectF r = labelRect;
        paint.setColor(0x60315178);
        c.drawRoundRect(r.left+dp(4),r.top+dp(5),r.right+dp(4),r.bottom+dp(5),dp(9),dp(9),paint);
        paint.setColor(Color.WHITE);
        c.drawRoundRect(r,dp(9),dp(9),paint);
    }

    private void rulers(Canvas c) {
        float l = labelRect.left, t = labelRect.top;
        float x = Math.max(dp(21),l-dp(3)), y = Math.max(dp(21),t-dp(3));
        paint.setStyle(Paint.Style.FILL);
        paint.setColor(0xffe5f0ff);
        c.drawRect(x-dp(20),y-dp(20),labelRect.right,y,paint);
        c.drawRect(x-dp(20),y,x,labelRect.bottom,paint);
        paint.setColor(0xff385574);
        paint.setTextSize(dp(9));
        paint.setStrokeWidth(Math.max(1,dp(1)*.6f));
        paint.setTextAlign(Paint.Align.CENTER);
        c.drawText("mm",x-dp(10),y-dp(7),paint);
        int major = scale*10<dp(23)?(scale*20<dp(23)?50:20):10;
        for(int i=0;i<=Math.max(template.widthMm,template.heightMm);i+=major/10) {
            float len = dp(i%major==0?7:i%(major/2)==0?5:3);
            float u=l+i*scale, v=t+i*scale;
            if(i<=template.widthMm && u>=x) {
                c.drawLine(u,y-len,u,y,paint);
                if(i%major==0) c.drawText(""+i,u,y-dp(9),paint);
            }
            if(i<=template.heightMm && v>=y) {
                c.drawLine(x-len,v,x,v,paint);
                if(i%major==0) c.drawText(""+i,x-dp(12),v+dp(3),paint);
            }
        }
        paint.setTextAlign(Paint.Align.LEFT);
    }

    private void drawGrid(Canvas canvas) {
        paint.setStyle(Paint.Style.STROKE);
        paint.setStrokeWidth(1f);
        paint.setColor(Color.rgb(226, 232, 240));
        paint.setPathEffect(null);
        for (int x = 10; x < template.widthMm; x += 10) {
            float px = labelRect.left + x * scale;
            canvas.drawLine(px, labelRect.top, px, labelRect.bottom, paint);
        }
        for (int y = 10; y < template.heightMm; y += 10) {
            float py = labelRect.top + y * scale;
            canvas.drawLine(labelRect.left, py, labelRect.right, py, paint);
        }
    }

    private void drawElements(Canvas canvas) {
        LabelTemplate preview = row.isEmpty() ? template : TemplateJson.resolve(template, row);
        for (LabelElement element : preview.elements) {
            if (!element.printable) continue;
            RectF rect = elementRect(element);
            if (LabelElement.TYPE_BARCODE.equals(element.type)) {
                drawBarcode(canvas, element, rect);
            } else if (LabelElement.TYPE_QR.equals(element.type)) {
                drawQr(canvas, element, rect);
            } else if (LabelElement.TYPE_BOX.equals(element.type)) {
                drawBox(canvas, element, rect);
            } else if (LabelElement.TYPE_LINE.equals(element.type)) {
                drawLine(canvas, element, rect);
            } else {
                drawTextElement(canvas, element, rect);
            }
        }
    }

    private void drawTextElement(Canvas canvas, LabelElement element, RectF rect) {
        canvas.save();
        canvas.rotate(element.rotation, rect.centerX(), rect.centerY());
        textPaint.setColor(Color.rgb(17, 24, 39));
        textPaint.setTextSize(Math.max(10f, element.textSizeMm * scale));
        textPaint.setFakeBoldText(false);
        canvas.clipRect(rect);
        float baseline = rect.top - textPaint.ascent();
        for(String line:element.value.split("\n")) {
            canvas.drawText(line,rect.left,baseline,textPaint);
            baseline += textPaint.getFontSpacing();
        }
        canvas.restore();
    }

    private void drawBarcode(Canvas canvas, LabelElement element, RectF rect) {
        drawSymbol(canvas, element, rect, element.code39 ? "CODE_39" : "CODE_128");
    }

    private void drawQr(Canvas canvas, LabelElement element, RectF rect) {
        drawSymbol(canvas, element, rect, "QR_CODE");
    }

    private void drawSymbol(Canvas canvas, LabelElement element, RectF rect, String format) {
        canvas.save();
        canvas.rotate(element.rotation, rect.centerX(), rect.centerY());
        canvas.clipRect(rect);
        paint.setStyle(Paint.Style.FILL);
        paint.setColor(Color.WHITE);
        canvas.drawRect(rect,paint);
        String value = element.value;
        boolean qr = format.equals("QR_CODE");
        float caption = qr ? 0 : Math.min(dp(14),rect.height()*.24f);
        textPaint.setColor(Color.rgb(17,24,39));
        textPaint.setTextAlign(Paint.Align.CENTER);
        textPaint.setTextSize(Math.min(dp(13),rect.height()*.22f));
        if (value.isEmpty() || value.contains("{{") || value.contains("}}")) {
            canvas.drawText(value.isEmpty() ? "빈 값" : value,rect.centerX(),rect.centerY(),textPaint);
        } else {
            try {
                Class<?> encoder = Class.forName("com.geoboki.labeldesigner.BarcodePreview");
                boolean[][] bits = (boolean[][])encoder.getMethod("modules",String.class,String.class)
                        .invoke(null,value,format);
                float dx = rect.width()/bits[0].length;
                float dy = (rect.height()-caption)/bits.length;
                if (qr) dx = dy = Math.min(dx,dy);
                float left = rect.centerX() - dx*bits[0].length/2;
                float top = rect.centerY() - (dy*bits.length+caption)/2;
                paint.setColor(Color.BLACK);
                paint.setAntiAlias(false);
                for (int y=0;y<bits.length;y++) for (int x=0;x<bits[y].length;x++)
                    if (bits[y][x]) canvas.drawRect(left+x*dx,top+y*dy,left+(x+1)*dx,top+(y+1)*dy,paint);
                paint.setAntiAlias(true);
                if (!qr) canvas.drawText(value,rect.centerX(),rect.bottom-1,textPaint);
            } catch (ReflectiveOperationException ex) {
                canvas.drawText("미리보기 불가",rect.centerX(),rect.centerY(),textPaint);
            }
        }
        textPaint.setTextAlign(Paint.Align.LEFT);
        canvas.restore();
    }

    private void drawBox(Canvas canvas, LabelElement element, RectF rect) {
        paint.setStyle(Paint.Style.STROKE);
        paint.setStrokeWidth(Math.max(1f, element.strokeMm * scale));
        paint.setColor(Color.rgb(17, 24, 39));
        canvas.drawRect(rect, paint);
    }

    private void drawLine(Canvas canvas, LabelElement element, RectF rect) {
        paint.setStyle(Paint.Style.STROKE);
        paint.setStrokeWidth(Math.max(1f, element.strokeMm * scale));
        paint.setColor(Color.rgb(17, 24, 39));
        if (element.rotation == 90 || element.rotation == 270) {
            canvas.drawLine(rect.centerX(), rect.top, rect.centerX(), rect.bottom, paint);
        } else {
            canvas.drawLine(rect.left, rect.centerY(), rect.right, rect.centerY(), paint);
        }
    }

    private void drawSelection(Canvas canvas, RectF rect) {
        paint.setStyle(Paint.Style.STROKE);
        paint.setStrokeWidth(Math.max(2f, dp(1)));
        paint.setColor(0xff088558);
        canvas.drawRect(rect,paint);
        for(float x : new float[]{rect.left,rect.right}) {
            for(float y : new float[]{rect.top,rect.bottom}) {
                paint.setStyle(Paint.Style.FILL);
                paint.setColor(Color.WHITE);
                canvas.drawRect(x-dp(5),y-dp(5),x+dp(5),y+dp(5),paint);
                paint.setColor(0xff088558);
                canvas.drawRect(x-dp(4),y-dp(4),x+dp(4),y+dp(4),paint);
            }
        }
    }

    private LabelElement hitTest(float x, float y) {
        for (int i = template.elements.size() - 1; i >= 0; i--) {
            LabelElement element = template.elements.get(i);
            if (!element.printable) continue;
            RectF bounds = elementRect(element);
            if(LabelElement.TYPE_LINE.equals(element.type)) bounds.inset(-dp(8),-dp(8));
            if (bounds.contains(x, y)) {
                return element;
            }
        }
        return null;
    }

    private RectF elementRect(LabelElement element) {
        return new RectF(
                labelRect.left + element.xMm * scale,
                labelRect.top + element.yMm * scale,
                labelRect.left + (element.xMm + element.widthMm) * scale,
                labelRect.top + (element.yMm + element.heightMm) * scale
        );
    }

    private void notifySelection(LabelElement element) {
        if (listener != null) {
            listener.onSelectionChanged(element);
        }
    }

    private int dp(int value) {
        return Math.round(value * getResources().getDisplayMetrics().density);
    }
}
