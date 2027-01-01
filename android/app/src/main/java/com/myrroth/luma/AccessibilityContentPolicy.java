package com.myrroth.luma;

/**
 * Shared privacy policy for text exposed or modified through Android Accessibility.
 * Password values and descriptions must never be forwarded to the assistant.
 */
public final class AccessibilityContentPolicy {
    private AccessibilityContentPolicy() {}
    public static boolean canExposeText(boolean visible, boolean password) {
        return visible && !password;
    }
    public static boolean canType(boolean editable, boolean enabled, boolean password) {
        return editable && enabled && !password;
    }
    public static String safeText(CharSequence value, boolean password, int maxChars) {
        if (password || value == null || maxChars <= 0) return "";
        String text = value.toString().trim();
        return text.substring(0, Math.min(text.length(), maxChars));
    }
}
