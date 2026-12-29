package dev.localsend.easytier.app;

import android.app.Activity;
import android.content.res.ColorStateList;
import android.graphics.Typeface;
import android.os.Build;
import android.os.Bundle;
import android.text.InputFilter;
import android.text.InputType;
import android.text.method.PasswordTransformationMethod;
import android.view.View;
import android.view.WindowManager;
import android.view.inputmethod.EditorInfo;
import android.widget.Button;
import android.widget.EditText;
import android.widget.LinearLayout;
import android.widget.ScrollView;
import android.widget.TextView;

import java.nio.ByteBuffer;
import java.nio.CharBuffer;
import java.nio.charset.StandardCharsets;
import java.util.Arrays;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import java.util.function.Supplier;

public final class MainActivity extends Activity {
    private static native String nativeVersion();
    private static native String nativeSelfTest();
    private static native String nativeSendText(byte[] address, byte[] sender, byte[] code, byte[] text);
    private static native String nativeReceive(byte[] address, byte[] sender, byte[] code);

    private static final int INK = 0xff142e3a;
    private static final int TEAL = 0xff006b60;
    private final ExecutorService worker = Executors.newSingleThreadExecutor();
    private LinearLayout form;
    private TextView status;
    private EditText address, sender, code, text;
    private Button test, send, receive;
    private boolean loaded;

    @Override protected void onCreate(Bundle state) {
        super.onCreate(state);
        getWindow().addFlags(WindowManager.LayoutParams.FLAG_SECURE);
        ScrollView scroll = new ScrollView(this);
        scroll.setBackgroundColor(0xfff2f7f6);
        scroll.setFitsSystemWindows(true);
        scroll.setImportantForAutofill(View.IMPORTANT_FOR_AUTOFILL_NO_EXCLUDE_DESCENDANTS);
        if (Build.VERSION.SDK_INT >= 29) {
            scroll.setImportantForContentCapture(View.IMPORTANT_FOR_CONTENT_CAPTURE_NO_EXCLUDE_DESCENDANTS);
        }
        form = new LinearLayout(this);
        form.setOrientation(LinearLayout.VERTICAL);
        int gap = (int) (20 * getResources().getDisplayMetrics().density);
        form.setPadding(gap, gap, gap, gap);
        scroll.addView(form);
        setContentView(scroll);

        label("LocalSend EasyTier", 26, INK).setTypeface(Typeface.DEFAULT_BOLD);
        String version;
        try {
            System.loadLibrary("localsend_easytier_core");
            version = "Rust 核心 " + nativeVersion() + " 已加载";
            loaded = true;
        } catch (LinkageError | SecurityException failure) {
            version = "原生库加载失败，请检查 arm64-v8a 安装包";
        }
        label("应用 0.1.0  ·  " + version, 14, loaded ? TEAL : 0xffac3030);
        test = button(form, "运行 LSET v1 与 SHA-256 自检", false);
        test.setOnClickListener(v -> runTask("正在本机回环自检…", MainActivity::nativeSelfTest));

        label("明文 TCP，仅限回环或受保护网络。请先启动接收端。", 14, INK);
        address = field("节点地址", "发送填对端，接收填本机 · IP:端口", 128);
        sender = field("发送端 ID", "两端填写相同的发送端 ID", 128);
        code = field("会话码", "8–256 个 UTF-8 字节，仅本次使用", 256);
        code.setInputType(InputType.TYPE_CLASS_TEXT | InputType.TYPE_TEXT_VARIATION_PASSWORD);
        // Suppress Android's optional brief reveal of the last typed character.
        code.setTransformationMethod(new PasswordTransformationMethod() {
            @Override public void onTextChanged(CharSequence s, int start, int before, int count) {}
        });
        code.setImeOptions(EditorInfo.IME_FLAG_NO_PERSONALIZED_LEARNING | EditorInfo.IME_FLAG_NO_EXTRACT_UI);
        text = field("发送文本", "最多 64 KiB，接收时可留空", 65536);
        text.setSingleLine(false);
        text.setMinLines(2);
        text.setMaxLines(6);
        LinearLayout actions = new LinearLayout(this);
        form.addView(actions);
        send = button(actions, "发送文本", true);
        receive = button(actions, "接收一次", false);
        send.setOnClickListener(v -> transfer(true));
        receive.setOnClickListener(v -> transfer(false));
        status = label(loaded ? "就绪" : "无法调用 Rust 核心", 16, TEAL);
        status.setAccessibilityLiveRegion(View.ACCESSIBILITY_LIVE_REGION_POLITE);
        enableActions(loaded);
    }

    private TextView label(String value, int size, int color) {
        TextView view = new TextView(this);
        view.setText(value);
        view.setTextSize(size);
        view.setTextColor(color);
        view.setPadding(0, (int) (10 * getResources().getDisplayMetrics().density), 0, 0);
        form.addView(view);
        return view;
    }

    private EditText field(String title, String hint, int limit) {
        label(title, 14, INK).setTypeface(Typeface.DEFAULT_BOLD);
        EditText field = new EditText(this);
        field.setHint(hint);
        field.setTextSize(16);
        field.setSingleLine(true);
        field.setSaveEnabled(false);
        field.setFilters(new InputFilter[]{new InputFilter.LengthFilter(limit)});
        form.addView(field);
        return field;
    }

    private Button button(LinearLayout parent, String title, boolean primary) {
        Button button = new Button(this);
        button.setText(title);
        button.setTextColor(primary ? 0xffffffff : TEAL);
        button.setBackgroundTintList(ColorStateList.valueOf(primary ? TEAL : 0xffd4ece7));
        if (parent == form) parent.addView(button);
        else parent.addView(button, new LinearLayout.LayoutParams(0, -2, 1));
        return button;
    }

    private void enableActions(boolean enabled) {
        for (Button button : new Button[]{test, send, receive}) {
            button.setEnabled(enabled);
            button.setAlpha(enabled ? 1f : 0.5f);
        }
    }

    private void transfer(boolean sending) {
        byte[] endpoint = address.getText().toString().getBytes(StandardCharsets.UTF_8);
        byte[] id = sender.getText().toString().getBytes(StandardCharsets.UTF_8);
        byte[] payload = sending ? text.getText().toString().getBytes(StandardCharsets.UTF_8) : null;
        ByteBuffer buffer = StandardCharsets.UTF_8.encode(CharBuffer.wrap(code.getText()));
        byte[] secret = new byte[buffer.remaining()];
        buffer.get(secret);
        if (buffer.hasArray()) Arrays.fill(buffer.array(), (byte) 0);
        code.getText().clear();
        runTask(sending ? "正在发送…" : "正在等待连接，最多 30 秒…", () -> {
            try {
                return sending ? nativeSendText(endpoint, id, secret, payload)
                               : nativeReceive(endpoint, id, secret);
            } finally {
                Arrays.fill(secret, (byte) 0);
            }
        });
    }

    private void runTask(String progress, Supplier<String> task) {
        enableActions(false);
        status.setText(progress);
        worker.execute(() -> {
            String result;
            try {
                result = task.get();
            } catch (LinkageError | RuntimeException failure) {
                result = "原生调用失败，请检查应用版本";
            }
            String message = result;
            runOnUiThread(() -> {
                if (!isDestroyed() && !isFinishing()) {
                    status.setText(message);
                    enableActions(loaded);
                }
            });
        });
    }

    @Override protected void onStop() {
        code.getText().clear();
        super.onStop();
    }

    @Override protected void onDestroy() {
        worker.shutdown();
        super.onDestroy();
    }
}
