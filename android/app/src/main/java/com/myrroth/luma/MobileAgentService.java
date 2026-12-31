package com.myrroth.luma;

import android.app.Notification;
import android.app.NotificationChannel;
import android.app.NotificationManager;
import android.app.PendingIntent;
import android.app.Service;
import android.content.Intent;
import android.content.pm.ServiceInfo;
import android.os.Build;
import android.os.IBinder;
import org.json.JSONArray;
import org.json.JSONObject;
import java.util.concurrent.Executors;
import java.util.concurrent.ScheduledExecutorService;
import java.util.concurrent.TimeUnit;

public class MobileAgentService extends Service {
    public static final String ACTION_STOP = "com.myrroth.luma.STOP_AGENT";
    private static final String CHANNEL_ID = "luma_companion_connection";
    private static final String RESPONSE_CHANNEL_ID = "luma_responses";
    private static final int NOTIFICATION_ID = 7401;
    private static final int RESPONSE_NOTIFICATION_ID_BASE = 7402;
    private static final long HISTORY_POLL_INTERVAL_MS = 12000;
    private ScheduledExecutorService executor;
    private LumaApi api;
    private SecureStore store;
    private long lastHeartbeat;
    private long lastHistoryPoll;
    private volatile boolean stopped;

    @Override public void onCreate() {
        super.onCreate();
        createNotificationChannel();
    }

    @Override public int onStartCommand(Intent intent, int flags, int startId) {
        if (intent != null && ACTION_STOP.equals(intent.getAction())) {
            stopSelf();
            return START_NOT_STICKY;
        }
        try {
            store = new SecureStore(this);
            api = new LumaApi(store.getBaseUrl(), store.getSessionCookie(), store.getDeviceToken());
            Notification notification = buildNotification();
            if (Build.VERSION.SDK_INT >= 34) {
                startForeground(NOTIFICATION_ID, notification,
                        ServiceInfo.FOREGROUND_SERVICE_TYPE_REMOTE_MESSAGING);
            } else {
                startForeground(NOTIFICATION_ID, notification);
            }
            if (executor == null || executor.isShutdown()) {
                stopped = false;
                executor = Executors.newSingleThreadScheduledExecutor();
                executor.scheduleWithFixedDelay(this::pollSafely, 0, 4, TimeUnit.SECONDS);
            }
        } catch (Exception error) {
            stopSelf();
        }
        return START_NOT_STICKY;
    }

    private void pollSafely() {
        if (stopped || api == null) return;
        try {
            long now = System.currentTimeMillis();
            if (now - lastHeartbeat >= 15000) {
                JSONObject status = new JSONObject()
                        .put("accessibility_enabled", LumaAccessibilityService.getInstance() != null)
                        .put("notification_listener_enabled", LumaNotificationListener.getInstance() != null)
                        .put("foreground_service_active", true)
                        .put("app_version", "0.1.0")
                        .put("model", Build.MODEL == null ? "Android" : Build.MODEL);
                api.heartbeat(status);
                lastHeartbeat = now;
            }
            pollForNewResponses(now);
            JSONObject response = api.nextCommand();
            JSONObject command = response.optJSONObject("command");
            if (command == null) return;
            String id = command.optString("id", "");
            String action = command.optString("action", "");
            JSONObject arguments = command.optJSONObject("arguments");
            if (id.isEmpty() || arguments == null) return;
            try {
                JSONObject result = new DeviceCommandDispatcher(this).execute(action, arguments);
                api.postCommandResult(id, true, result);
            } catch (Exception actionError) {
                api.postCommandResult(id, false, new JSONObject().put("error",
                        actionError.getMessage() == null ? "Ação recusada pelo Android." : actionError.getMessage()));
            }
        } catch (Exception ignored) {
            // Wi-Fi and server failures are retried on the next interval.
        }
    }


    private void pollForNewResponses(long now) {
        if (now - lastHistoryPoll < HISTORY_POLL_INTERVAL_MS || store == null) return;
        lastHistoryPoll = now;
        try {
            JSONArray messages = api.history();
            String currentFingerprint = NotificationCursor.latestAssistantFingerprint(messages);
            String previousFingerprint = store.getLastResponseFingerprint();
            // First activation establishes a baseline instead of notifying about old history.
            if (previousFingerprint == null) {
                store.saveLastResponseFingerprint(currentFingerprint);
                return;
            }
            if (!NotificationCursor.isNewResponse(previousFingerprint, currentFingerprint)) return;
            store.saveLastResponseFingerprint(currentFingerprint);
            String answer = latestAssistantText(messages);
            if (!answer.isEmpty()) {
                if (MainActivity.isInForeground()) MainActivity.refreshVisibleConversation();
                else showResponseNotification(answer, currentFingerprint);
            }
        } catch (Exception ignored) {
            // An expired session or temporary network failure is retried on the next poll.
        }
    }

    private String latestAssistantText(JSONArray messages) {
        for (int index = messages.length() - 1; index >= 0; index--) {
            JSONObject item = messages.optJSONObject(index);
            if (item != null && "assistant".equals(item.optString("role"))) {
                String content = item.optString("content", "").trim();
                if (!content.isEmpty()) return content;
            }
        }
        return "";
    }

    private void showResponseNotification(String answer, String fingerprint) {
        NotificationManager manager = getSystemService(NotificationManager.class);
        if (manager == null || !manager.areNotificationsEnabled()) return;
        Intent open = new Intent(this, MainActivity.class)
                .addFlags(Intent.FLAG_ACTIVITY_CLEAR_TOP | Intent.FLAG_ACTIVITY_SINGLE_TOP);
        PendingIntent pending = PendingIntent.getActivity(
                this, 3, open, PendingIntent.FLAG_UPDATE_CURRENT | PendingIntent.FLAG_IMMUTABLE);
        String clean = answer.replaceAll("(?m)^\\s{0,3}#{1,6}\\s*", "")
                .replace("**", "").replace("__", "").replace("`", "")
                .replaceAll("\\s+", " ").trim();
        String preview = clean.length() > 220 ? clean.substring(0, 217) + "…" : clean;
        Notification.Builder builder = Build.VERSION.SDK_INT >= 26
                ? new Notification.Builder(this, RESPONSE_CHANNEL_ID)
                : new Notification.Builder(this);
        Notification notification = builder
                .setSmallIcon(android.R.drawable.stat_notify_chat)
                .setContentTitle("Nova resposta da Luma")
                .setContentText(preview)
                .setStyle(new Notification.BigTextStyle().bigText(preview))
                .setContentIntent(pending)
                .setAutoCancel(true)
                .setVisibility(Notification.VISIBILITY_PRIVATE)
                .build();
        int notificationId = RESPONSE_NOTIFICATION_ID_BASE + (fingerprint.hashCode() & 0x3fffffff);
        manager.notify(notificationId, notification);
    }

    private Notification buildNotification() {
        Intent open = new Intent(this, MainActivity.class);
        PendingIntent openPending = PendingIntent.getActivity(this, 1, open,
                PendingIntent.FLAG_UPDATE_CURRENT | PendingIntent.FLAG_IMMUTABLE);
        Intent stop = new Intent(this, MobileAgentService.class).setAction(ACTION_STOP);
        PendingIntent stopPending = PendingIntent.getService(this, 2, stop,
                PendingIntent.FLAG_UPDATE_CURRENT | PendingIntent.FLAG_IMMUTABLE);
        Notification.Builder builder = Build.VERSION.SDK_INT >= 26
                ? new Notification.Builder(this, CHANNEL_ID) : new Notification.Builder(this);
        builder.setSmallIcon(android.R.drawable.stat_notify_sync)
                .setContentTitle("Luma conectada")
                .setContentText("Companion ativo; ações só executam após autorização no notebook.")
                .setContentIntent(openPending)
                .setOngoing(true)
                .addAction(android.R.drawable.ic_menu_close_clear_cancel, "Parar", stopPending);
        return builder.build();
    }

    private void createNotificationChannel() {
        if (Build.VERSION.SDK_INT >= 26) {
            NotificationManager manager = getSystemService(NotificationManager.class);
            if (manager != null) {
                manager.createNotificationChannel(new NotificationChannel(
                        CHANNEL_ID, "Conexão da Luma", NotificationManager.IMPORTANCE_LOW));
                manager.createNotificationChannel(new NotificationChannel(
                        RESPONSE_CHANNEL_ID, "Respostas da Luma", NotificationManager.IMPORTANCE_DEFAULT));
            }
        }
    }

    @Override public void onDestroy() {
        stopped = true;
        if (executor != null) executor.shutdownNow();
        stopForeground(STOP_FOREGROUND_REMOVE);
        super.onDestroy();
    }

    @Override public IBinder onBind(Intent intent) { return null; }
}
