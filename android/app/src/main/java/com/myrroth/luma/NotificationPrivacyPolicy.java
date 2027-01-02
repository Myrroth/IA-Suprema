package com.myrroth.luma;

import java.util.regex.Pattern;

/** Redacts common numeric authentication codes before notifications reach the assistant. */
public final class NotificationPrivacyPolicy {
    private static final Pattern AUTHENTICATION_CONTEXT = Pattern.compile(
            "(?iu)(?:\\botp\\b|one[- ]time|verification|security\\s+code|"
                    + "authentication\\s+code|c[oó]digo(?:\\s+de)?\\s+"
                    + "(?:verifica[cç][aã]o|acesso|seguran[cç]a)|\\bsenha\\b|"
                    + "\\bpassword\\b|\\btoken\\b|\\bpin\\b)"
    );
    private static final Pattern NUMERIC_CODE = Pattern.compile(
            "(?<!\\d)\\d(?:[\\s-]?\\d){3,7}(?!\\d)"
    );

    private NotificationPrivacyPolicy() {}

    public static String redactAuthenticationCodes(String value, int maxChars) {
        if (value == null || maxChars <= 0) return "";
        String text = value.trim();
        if (AUTHENTICATION_CONTEXT.matcher(text).find()) {
            text = NUMERIC_CODE.matcher(text).replaceAll("[código redigido]");
        }
        return text.substring(0, Math.min(text.length(), maxChars));
    }
}
