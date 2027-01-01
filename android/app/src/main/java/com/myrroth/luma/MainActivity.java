package com.myrroth.luma;

import android.Manifest;
import android.app.Activity;
import android.content.Intent;
import android.content.pm.PackageManager;
import android.database.Cursor;
import android.net.Uri;
import android.graphics.Color;
import android.os.Build;
import android.os.Bundle;
import android.provider.Settings;
import android.provider.OpenableColumns;
import android.text.InputType;
import android.util.Base64;
import android.view.ViewGroup;
import android.widget.Button;
import android.widget.EditText;
import android.widget.LinearLayout;
import android.widget.ScrollView;
import android.widget.TextView;
import org.json.JSONArray;
import org.json.JSONObject;
import java.io.ByteArrayOutputStream;
import java.io.InputStream;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;

public class MainActivity extends Activity {
    private static final int REQUEST_NOTIFICATIONS = 410;
    private static final int REQUEST_ATTACHMENT = 411;
    private final ExecutorService io = Executors.newSingleThreadExecutor();
    private SecureStore store;
    private LinearLayout root;
    private LinearLayout messageList;
    private ScrollView messageScroll;
    private EditText baseUrlInput;
    private EditText passwordInput;
    private EditText composer;
    private TextView status;
    private Button connectButton;
    private static volatile MainActivity foregroundActivity;

    public static boolean isInForeground() { return foregroundActivity != null; }

    public static void refreshVisibleConversation() {
        MainActivity activity = foregroundActivity;
        if (activity != null) {
            activity.runOnUiThread(() -> {
                if (activity.messageList != null) activity.loadHistory();
            });
        }
    }

    @Override protected void onCreate(Bundle state) {
        super.onCreate(state);
        store = new SecureStore(this);
        showConnectScreen();
        if (store.hasPairing()) trySavedSession();
    }

    private void showConnectScreen() {
        root = baseLayout();
        addText(root, "LUMA", 28, Color.rgb(123, 216, 223));
        addText(root, "COMPANION ANDROID", 11, Color.LTGRAY);
        addText(root, "O cérebro continua no notebook. O celular mantém o chat compartilhado e executa somente comandos autorizados.", 14, Color.LTGRAY);
        baseUrlInput = input("https://cachyos-x8664.local:8443", false);
        root.addView(baseUrlInput);
        passwordInput = input("", true);
        passwordInput.setHint("Senha do servidor Luma");
        root.addView(passwordInput);
        connectButton = button("Conectar e parear");
        root.addView(connectButton);
        status = addText(root, "", 13, Color.rgb(255, 170, 168));
        connectButton.setOnClickListener(v -> connectAndPair());
    }

    private void trySavedSession() {
        io.execute(() -> {
            try {
                LumaApi api = new LumaApi(store.getBaseUrl(), store.getSessionCookie(), store.getDeviceToken());
                api.status();
                runOnUiThread(this::showChatScreen);
            } catch (Exception ignored) { }
        });
    }

    private void connectAndPair() {
        if (passwordInput == null) return;
        String base = baseUrlInput.getText().toString().trim();
        String password = passwordInput.getText().toString();
        if (password.isEmpty()) {
            status.setText("Informe a senha do serviço web.");
            return;
        }
        connectButton.setEnabled(false);
        status.setText("Conectando com HTTPS e pareando o aparelho…");
        io.execute(() -> {
            try {
                String normalized = SecureStore.normalizeBaseUrl(base);
                String cookie = new LumaApi(normalized, "", "").login(password).cookie;
                boolean sameServer = normalized.equals(store.getBaseUrl());
                String deviceId = sameServer ? store.getDeviceId() : "";
                String token = sameServer && store.hasPairing() ? store.getDeviceToken() : "";
                if (token.isEmpty()) {
                    JSONObject registration = new LumaApi(normalized, cookie, "").registerDevice("Android " + Build.MODEL);
                    deviceId = registration.getString("device_id");
                    token = registration.getString("device_token");
                }
                store.saveConnection(normalized, cookie, deviceId, token);
                runOnUiThread(() -> {
                    passwordInput.setText("");
                    showChatScreen();
                });
            } catch (Exception error) {
                runOnUiThread(() -> {
                    connectButton.setEnabled(true);
                    status.setText(error.getMessage());
                });
            }
        });
    }

    private void showChatScreen() {
        root = baseLayout();
        LinearLayout header = horizontal();
        TextView logo = addText(header, "LUMA  /  CHAT COMPARTILHADO", 16, Color.rgb(123, 216, 223));
        logo.setLayoutParams(new LinearLayout.LayoutParams(
                0, ViewGroup.LayoutParams.WRAP_CONTENT, 1));
        Button logout = button("Sair");
        header.addView(logout);
        root.addView(header);
        status = addText(root, "Conectada ao cérebro do notebook.", 12, Color.LTGRAY);
        messageScroll = new ScrollView(this);
        messageList = new LinearLayout(this);
        messageList.setOrientation(LinearLayout.VERTICAL);
        messageList.setPadding(2, 10, 2, 10);
        messageScroll.addView(messageList);
        root.addView(messageScroll, new LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT, 0, 1));
        LinearLayout controls = horizontal();
        composer = input("", false);
        composer.setHint("Converse com a Luma…");
        composer.setSingleLine(false);
        composer.setMinLines(1);
        composer.setMaxLines(4);
        composer.setInputType(InputType.TYPE_CLASS_TEXT | InputType.TYPE_TEXT_FLAG_MULTI_LINE);
        controls.addView(composer, new LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1));
        Button attach = button("Anexar");
        controls.addView(attach);
        Button send = button("Enviar");
        controls.addView(send);
        root.addView(controls);
        addText(root, "Sem microfone, terminal ou aprovação de ações neste aparelho.", 11, Color.GRAY);
        LinearLayout permissions = horizontal();
        Button accessibility = button("Acessibilidade");
        Button notifications = button("Notificações");
        permissions.addView(accessibility, new LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1));
        permissions.addView(notifications, new LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1));
        root.addView(permissions);
        LinearLayout serviceControls = horizontal();
        Button keepAlive = button("Ativar conexão contínua");
        Button stopService = button("Parar conexão");
        serviceControls.addView(keepAlive, new LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1));
        serviceControls.addView(stopService, new LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1));
        root.addView(serviceControls);
        accessibility.setOnClickListener(v -> startActivity(new Intent(Settings.ACTION_ACCESSIBILITY_SETTINGS)));
        notifications.setOnClickListener(v -> startActivity(new Intent(Settings.ACTION_NOTIFICATION_LISTENER_SETTINGS)));
        keepAlive.setOnClickListener(v -> requestNotificationPermissionAndStart());
        stopService.setOnClickListener(v -> {
            stopService(new Intent(this, MobileAgentService.class));
            status.setText("Conexão contínua parada.");
        });
        attach.setOnClickListener(v -> pickAttachment());
        send.setOnClickListener(v -> sendMessage());
        logout.setOnClickListener(v -> logout());
        loadHistory();
    }

    private void requestNotificationPermissionAndStart() {
        if (Build.VERSION.SDK_INT >= 33
                && checkSelfPermission(Manifest.permission.POST_NOTIFICATIONS) != PackageManager.PERMISSION_GRANTED) {
            requestPermissions(new String[]{Manifest.permission.POST_NOTIFICATIONS}, REQUEST_NOTIFICATIONS);
            return;
        }
        startConnectionService();
    }

    @Override public void onRequestPermissionsResult(int requestCode, String[] permissions, int[] grantResults) {
        super.onRequestPermissionsResult(requestCode, permissions, grantResults);
        if (requestCode == REQUEST_NOTIFICATIONS) {
            if (grantResults.length > 0 && grantResults[0] == PackageManager.PERMISSION_GRANTED) {
                startConnectionService();
            } else if (status != null) {
                status.setText("Permissão de notificação negada. Habilite-a para manter o serviço visível.");
            }
        }
    }

    private void startConnectionService() {
        Intent intent = new Intent(this, MobileAgentService.class);
        if (Build.VERSION.SDK_INT >= 26) startForegroundService(intent);
        else startService(intent);
        status.setText("Serviço iniciado. A notificação persistente permite pará-lo.");
    }

    private void loadHistory() {
        io.execute(() -> {
            try {
                JSONArray messages = api().history();
                runOnUiThread(() -> {
                    messageList.removeAllViews();
                    for (int i = 0; i < messages.length(); i++) {
                        JSONObject item = messages.optJSONObject(i);
                        if (item != null) addMessage(item.optString("role"), item.optString("content"));
                    }
                });
            } catch (Exception error) {
                runOnUiThread(() -> status.setText(error.getMessage()));
            }
        });
    }

    private void sendMessage() {
        if (composer == null) return;
        String text = composer.getText().toString().trim();
        if (text.isEmpty()) return;
        composer.setText("");
        addMessage("user", text);
        io.execute(() -> {
            try {
                JSONObject result = api().sendChat(text);
                String answer = result.optString("text", "A Luma não retornou texto.");
                if ("action".equals(result.optString("kind"))) {
                    answer = "A Luma preparou uma ação. Autorize-a na interface do notebook antes da execução.";
                }
                String finalAnswer = answer;
                runOnUiThread(() -> addMessage("assistant", finalAnswer));
            } catch (Exception error) {
                runOnUiThread(() -> addMessage("assistant", "Falha: " + error.getMessage()));
            }
        });
    }


    private void pickAttachment() {
        Intent picker = new Intent(Intent.ACTION_OPEN_DOCUMENT);
        picker.addCategory(Intent.CATEGORY_OPENABLE);
        picker.setType("*/*");
        picker.putExtra(Intent.EXTRA_MIME_TYPES, AttachmentUtils.PICKER_MIME_TYPES);
        try {
            startActivityForResult(Intent.createChooser(picker, "Escolher arquivo para a Luma"),
                    REQUEST_ATTACHMENT);
        } catch (Exception error) {
            status.setText("Não foi possível abrir o seletor de arquivos: " + error.getMessage());
        }
    }

    @Override protected void onActivityResult(int requestCode, int resultCode, Intent data) {
        super.onActivityResult(requestCode, resultCode, data);
        if (requestCode != REQUEST_ATTACHMENT || resultCode != RESULT_OK
                || data == null || data.getData() == null) return;
        Uri uri = data.getData();
        String message = composer == null ? "" : composer.getText().toString().trim();
        if (composer != null) composer.setText("");
        status.setText("Lendo e validando o arquivo selecionado…");
        io.execute(() -> {
            String name = "arquivo";
            try {
                name = attachmentDisplayName(uri);
                String mime = AttachmentUtils.mimeFor(name, getContentResolver().getType(uri));
                byte[] bytes = readAttachment(uri, mime);
                String encoded = Base64.encodeToString(bytes, Base64.NO_WRAP);
                String finalName = name;
                JSONObject result = api().sendAttachment(message, encoded, mime, finalName);
                String answer = result.optString("text", "A Luma não retornou texto.");
                if ("action".equals(result.optString("kind"))) {
                    answer = "A Luma preparou uma ação. Autorize-a na interface do notebook antes da execução.";
                }
                String finalAnswer = answer;
                String caption = (message.isEmpty() ? "" : message + "\n")
                        + "📎 Arquivo enviado: " + finalName;
                runOnUiThread(() -> {
                    addMessage("user", caption);
                    addMessage("assistant", finalAnswer);
                    status.setText("Arquivo processado pela Luma.");
                });
            } catch (Exception error) {
                String detail = error.getMessage() == null ? "falha desconhecida" : error.getMessage();
                String restoreMessage = message;
                runOnUiThread(() -> {
                    if (composer != null && composer.getText().length() == 0 && !restoreMessage.isEmpty()) {
                        composer.setText(restoreMessage);
                    }
                    status.setText("Falha ao enviar anexo: " + detail);
                    addMessage("assistant", "Não consegui enviar o arquivo: " + detail);
                });
            }
        });
    }

    private String attachmentDisplayName(Uri uri) {
        try (Cursor cursor = getContentResolver().query(
                uri, new String[]{OpenableColumns.DISPLAY_NAME}, null, null, null)) {
            if (cursor != null && cursor.moveToFirst()) {
                int column = cursor.getColumnIndex(OpenableColumns.DISPLAY_NAME);
                if (column >= 0) {
                    String value = cursor.getString(column);
                    if (value != null && !value.trim().isEmpty()) return value.trim();
                }
            }
        } catch (Exception ignored) { }
        String fallback = uri.getLastPathSegment();
        return fallback == null || fallback.trim().isEmpty() ? "arquivo" : fallback;
    }

    private byte[] readAttachment(Uri uri, String mime) throws Exception {
        try (InputStream input = getContentResolver().openInputStream(uri);
             ByteArrayOutputStream output = new ByteArrayOutputStream()) {
            if (input == null) throw new java.io.IOException("O Android não conseguiu abrir o arquivo.");
            byte[] buffer = new byte[8192];
            int count;
            while ((count = input.read(buffer)) != -1) {
                if (output.size() + count > AttachmentUtils.MAX_FILE_BYTES) {
                    throw new java.io.IOException("O arquivo ultrapassa o limite de 16 MiB.");
                }
                output.write(buffer, 0, count);
            }
            AttachmentUtils.validateSize(output.size(), mime);
            return output.toByteArray();
        }
    }

    private LumaApi api() throws Exception {
        return new LumaApi(store.getBaseUrl(), store.getSessionCookie(), store.getDeviceToken());
    }

    private void addMessage(String role, String text) {
        TextView bubble = new TextView(this);
        bubble.setText(text);
        bubble.setTextColor(Color.rgb(231, 238, 247));
        bubble.setTextSize(14);
        bubble.setPadding(14, 11, 14, 11);
        bubble.setBackgroundColor("user".equals(role) ? Color.rgb(18, 49, 64) : Color.rgb(17, 29, 43));
        LinearLayout.LayoutParams params = new LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.WRAP_CONTENT, ViewGroup.LayoutParams.WRAP_CONTENT);
        params.setMargins(4, 5, 4, 5);
        if ("user".equals(role)) params.gravity = android.view.Gravity.RIGHT;
        messageList.addView(bubble, params);
        messageScroll.post(() -> messageScroll.fullScroll(ScrollView.FOCUS_DOWN));
    }

    private void logout() {
        io.execute(() -> {
            try { api().logout(); } catch (Exception ignored) { }
            store.clear();
            runOnUiThread(() -> {
                stopService(new Intent(this, MobileAgentService.class));
                showConnectScreen();
            });
        });
    }

    private LinearLayout baseLayout() {
        LinearLayout layout = new LinearLayout(this);
        layout.setOrientation(LinearLayout.VERTICAL);
        layout.setPadding(18, 18, 18, 18);
        layout.setBackgroundColor(Color.rgb(9, 15, 24));
        setContentView(layout);
        return layout;
    }

    private LinearLayout horizontal() {
        LinearLayout row = new LinearLayout(this);
        row.setOrientation(LinearLayout.HORIZONTAL);
        row.setGravity(android.view.Gravity.CENTER_VERTICAL);
        return row;
    }

    private TextView addText(LinearLayout parent, String text, int size, int color) {
        TextView view = new TextView(this);
        view.setText(text);
        view.setTextColor(color);
        view.setTextSize(size);
        view.setPadding(2, 8, 2, 8);
        parent.addView(view);
        return view;
    }

    private EditText input(String value, boolean password) {
        EditText view = new EditText(this);
        view.setText(value);
        view.setSingleLine(true);
        view.setTextColor(Color.WHITE);
        view.setHintTextColor(Color.GRAY);
        view.setBackgroundColor(Color.rgb(17, 29, 43));
        view.setPadding(12, 8, 12, 8);
        if (password) view.setInputType(InputType.TYPE_CLASS_TEXT | InputType.TYPE_TEXT_VARIATION_PASSWORD);
        else view.setInputType(InputType.TYPE_CLASS_TEXT | InputType.TYPE_TEXT_VARIATION_URI);
        return view;
    }

    private Button button(String text) {
        Button view = new Button(this);
        view.setText(text);
        view.setTextColor(Color.rgb(229, 252, 255));
        view.setBackgroundTintList(android.content.res.ColorStateList.valueOf(Color.rgb(23, 55, 67)));
        return view;
    }

    @Override protected void onStart() {
        super.onStart();
        foregroundActivity = this;
    }

    @Override protected void onStop() {
        if (foregroundActivity == this) foregroundActivity = null;
        super.onStop();
    }

    @Override protected void onResume() {
        super.onResume();
        if (messageList != null) loadHistory();
    }

    @Override protected void onDestroy() {
        io.shutdown();
        super.onDestroy();
    }
}
