package com.myrroth.luma;

import org.junit.Test;
import static org.junit.Assert.assertEquals;
import static org.junit.Assert.assertFalse;
import static org.junit.Assert.assertTrue;

public class NotificationPrivacyPolicyTest {
    @Test public void redactsPortugueseVerificationCodes() {
        String result = NotificationPrivacyPolicy.redactAuthenticationCodes(
                "Seu código de verificação é 123-456.", 200);
        assertTrue(result.contains("[código redigido]"));
        assertFalse(result.contains("123-456"));
    }

    @Test public void redactsEnglishOneTimePasscodes() {
        String result = NotificationPrivacyPolicy.redactAuthenticationCodes(
                "Your OTP is 839201. Do not share it.", 200);
        assertTrue(result.contains("[código redigido]"));
        assertFalse(result.contains("839201"));
    }

    @Test public void leavesOrdinaryNumbersAloneWithoutAuthenticationContext() {
        assertEquals("Pedido 123456 pronto.",
                NotificationPrivacyPolicy.redactAuthenticationCodes("Pedido 123456 pronto.", 200));
    }

    @Test public void outputIsBoundedAndNullSafe() {
        assertEquals("", NotificationPrivacyPolicy.redactAuthenticationCodes(null, 100));
        assertEquals("Noti",
                NotificationPrivacyPolicy.redactAuthenticationCodes("Notification", 4));
    }
}
