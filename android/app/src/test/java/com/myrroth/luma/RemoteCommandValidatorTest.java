package com.myrroth.luma;

import org.json.JSONObject;
import org.junit.Test;
import static org.junit.Assert.assertThrows;

public class RemoteCommandValidatorTest {
    @Test public void acceptsOnlyKnownGlobalActions() throws Exception {
        RemoteCommandValidator.validate("global_action", new JSONObject().put("action", "BACK"));
        assertThrows(IllegalArgumentException.class, () ->
                RemoteCommandValidator.validate("global_action", new JSONObject().put("action", "POWER_OFF")));
    }

    @Test public void rejectsShellAndUnknownFields() throws Exception {
        assertThrows(IllegalArgumentException.class, () ->
                RemoteCommandValidator.validate("shell", new JSONObject().put("command", "id")));
        assertThrows(IllegalArgumentException.class, () ->
                RemoteCommandValidator.validate("global_action",
                        new JSONObject().put("action", "BACK").put("extra", true)));
    }

    @Test public void validatesPackageNamesAndTextLengths() throws Exception {
        RemoteCommandValidator.validate("launch_app", new JSONObject().put("package_name", "com.android.settings"));
        assertThrows(IllegalArgumentException.class, () ->
                RemoteCommandValidator.validate("launch_app",
                        new JSONObject().put("package_name", "com.android.settings; rm -rf /")));
        assertThrows(IllegalArgumentException.class, () ->
                RemoteCommandValidator.validate("click_text", new JSONObject().put("text", "")));
    }
}
