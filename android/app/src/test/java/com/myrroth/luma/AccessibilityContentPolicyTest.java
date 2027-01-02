package com.myrroth.luma;

import org.junit.Test;
import static org.junit.Assert.assertEquals;
import static org.junit.Assert.assertFalse;
import static org.junit.Assert.assertTrue;

public class AccessibilityContentPolicyTest {
    @Test public void passwordTextAndDescriptionAreNeverExposed() {
        assertFalse(AccessibilityContentPolicy.canExposeText(true, true));
        assertEquals("", AccessibilityContentPolicy.safeText("sensitive-value", true, 500));
    }
    @Test public void hiddenNodesAreNotExposed() {
        assertFalse(AccessibilityContentPolicy.canExposeText(false, false));
        assertEquals("", AccessibilityContentPolicy.safeText("hidden", false, 0));
    }
    @Test public void editableFieldValuesAreNeverExposedEvenWhenVisible() {
        assertFalse(AccessibilityContentPolicy.canExposeText(true, true, false));
        assertFalse(AccessibilityContentPolicy.canExposeText(true, true, true));
        assertFalse(AccessibilityContentPolicy.canExposeText(true, false, true));
    }
    @Test public void visibleNonPasswordTextIsTrimmedAndBounded() {
        assertTrue(AccessibilityContentPolicy.canExposeText(true, false));
        assertEquals("hello", AccessibilityContentPolicy.safeText("  hello  ", false, 20));
        assertEquals("hello", AccessibilityContentPolicy.safeText("hello world", false, 5));
    }
    @Test public void passwordFieldsCannotBeFilledRemotely() {
        assertFalse(AccessibilityContentPolicy.canType(true, true, true));
        assertFalse(AccessibilityContentPolicy.canType(true, false, false));
        assertFalse(AccessibilityContentPolicy.canType(false, true, false));
        assertTrue(AccessibilityContentPolicy.canType(true, true, false));
    }
}
