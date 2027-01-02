package com.myrroth.luma;

import android.app.Notification;
import android.service.notification.NotificationListenerService;
import android.service.notification.StatusBarNotification;
import org.json.JSONArray;
import org.json.JSONObject;

public class LumaNotificationListener extends NotificationListenerService {
    private static volatile LumaNotificationListener instance;

    public static LumaNotificationListener getInstance() { return instance; }

    @Override public void onListenerConnected() {
        super.onListenerConnected();
        instance = this;
    }

    @Override public void onListenerDisconnected() {
        if (instance == this) instance = null;
        super.onListenerDisconnected();
    }

    @Override public void onDestroy() {
        if (instance == this) instance = null;
        super.onDestroy();
    }

    public JSONObject readNotifications() throws Exception {
        if (instance != this) throw new IllegalStateException("Acesso às notificações não está habilitado.");
        StatusBarNotification[] active = getActiveNotifications();
        JSONArray notifications = new JSONArray();
        if (active != null) {
            int count = Math.min(active.length, 20);
            for (int i = 0; i < count; i++) {
                Notification notification = active[i].getNotification();
                if (notification == null || notification.extras == null
                        || notification.visibility == Notification.VISIBILITY_SECRET) continue;
                CharSequence titleValue = notification.extras.getCharSequence(Notification.EXTRA_TITLE);
                CharSequence textValue = notification.extras.getCharSequence(Notification.EXTRA_TEXT);
                CharSequence bigValue = notification.extras.getCharSequence(Notification.EXTRA_BIG_TEXT);
                String title = NotificationPrivacyPolicy.redactAuthenticationCodes(
                        titleValue == null ? "" : titleValue.toString(), 300);
                String text = NotificationPrivacyPolicy.redactAuthenticationCodes(
                        textValue == null ? "" : textValue.toString(), 1000);
                String big = NotificationPrivacyPolicy.redactAuthenticationCodes(
                        bigValue == null ? "" : bigValue.toString(), 1500);
                notifications.put(new JSONObject()
                        .put("package", active[i].getPackageName())
                        .put("title", title.substring(0, Math.min(title.length(), 300)))
                        .put("text", text.substring(0, Math.min(text.length(), 1000)))
                        .put("big_text", big.substring(0, Math.min(big.length(), 1500))));
            }
        }
        return new JSONObject().put("notifications", notifications);
    }
}
