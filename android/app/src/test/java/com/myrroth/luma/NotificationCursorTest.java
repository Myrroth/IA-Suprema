package com.myrroth.luma;

import org.json.JSONArray;
import org.json.JSONObject;
import org.junit.Test;
import static org.junit.Assert.assertEquals;
import static org.junit.Assert.assertFalse;
import static org.junit.Assert.assertNotEquals;
import static org.junit.Assert.assertTrue;

public class NotificationCursorTest {
    @Test public void doesNotCreateFingerprintWithoutAssistantResponse() throws Exception {
        JSONArray messages = new JSONArray()
                .put(new JSONObject().put("role", "user").put("content", "Oi"));
        assertEquals("", NotificationCursor.latestAssistantFingerprint(messages));
    }

    @Test public void fingerprintsLatestAssistantResponseAndItsPrompt() throws Exception {
        JSONArray first = new JSONArray()
                .put(new JSONObject().put("role", "user").put("content", "Como vai?"))
                .put(new JSONObject().put("role", "assistant").put("content", "Estou bem."));
        JSONArray same = new JSONArray()
                .put(new JSONObject().put("role", "user").put("content", "Como vai?"))
                .put(new JSONObject().put("role", "assistant").put("content", "Estou bem."));
        JSONArray different = new JSONArray()
                .put(new JSONObject().put("role", "user").put("content", "Qual a hora?"))
                .put(new JSONObject().put("role", "assistant").put("content", "Estou bem."));
        String fingerprint = NotificationCursor.latestAssistantFingerprint(first);
        assertEquals(fingerprint, NotificationCursor.latestAssistantFingerprint(same));
        assertNotEquals(fingerprint, NotificationCursor.latestAssistantFingerprint(different));
    }

    @Test public void onlyNewNonEmptyFingerprintsCreateNotifications() {
        assertFalse(NotificationCursor.isNewResponse(null, "new"));
        assertFalse(NotificationCursor.isNewResponse("same", "same"));
        assertFalse(NotificationCursor.isNewResponse("old", ""));
        assertTrue(NotificationCursor.isNewResponse("old", "new"));
    }
}
