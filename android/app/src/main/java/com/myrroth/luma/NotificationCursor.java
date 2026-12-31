package com.myrroth.luma;

import org.json.JSONArray;
import org.json.JSONObject;
import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;

final class NotificationCursor {
    private NotificationCursor() { }

    static String latestAssistantFingerprint(JSONArray messages) {
        if (messages == null) return "";
        int assistantIndex = -1;
        String assistant = "";
        for (int index = messages.length() - 1; index >= 0; index--) {
            JSONObject item = messages.optJSONObject(index);
            if (item != null && "assistant".equals(item.optString("role"))) {
                assistant = item.optString("content", "").trim();
                if (!assistant.isEmpty()) {
                    assistantIndex = index;
                    break;
                }
            }
        }
        if (assistantIndex < 0) return "";

        String previousUser = "";
        for (int index = assistantIndex - 1; index >= 0; index--) {
            JSONObject item = messages.optJSONObject(index);
            if (item != null && "user".equals(item.optString("role"))) {
                previousUser = item.optString("content", "").trim();
                break;
            }
        }
        String payload = "user:" + previousUser + "\nassistant:" + assistant;
        try {
            byte[] digest = MessageDigest.getInstance("SHA-256")
                    .digest(payload.getBytes(StandardCharsets.UTF_8));
            StringBuilder hex = new StringBuilder(digest.length * 2);
            for (byte value : digest) hex.append(String.format("%02x", value & 0xff));
            return hex.toString();
        } catch (Exception unavailable) {
            // SHA-256 is required by the Android platform; if unavailable, do not notify.
            return "";
        }
    }

    static boolean isNewResponse(String previousFingerprint, String currentFingerprint) {
        return currentFingerprint != null && !currentFingerprint.isEmpty()
                && previousFingerprint != null && !currentFingerprint.equals(previousFingerprint);
    }
}
