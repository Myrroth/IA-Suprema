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
import org.json.JSONObject;
import java.util.concurrent.Executors;
import java.util.concurrent.ScheduledExecutorService;
import java.util.concurrent.TimeUnit;

public class MobileAgentService extends Service {
    public static final String ACTION_STOP = "com.myrroth.luma.STOP_AGENT";
    private static final String CHANNEL_ID = "luma_companion_connection";
    private static final int NOTIFICATION_ID = 7401;
    private ScheduledExecutorService executor;
    private LumaApi api;
    private long lastHeartbeat;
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
            SecureStore store = new SecureStore(this);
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
            if (manager != null) manager.createNotificationChannel(new NotificationChannel(
                    CHANNEL_ID, "Conexão da Luma", NotificationManager.IMPORTANCE_LOW));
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
