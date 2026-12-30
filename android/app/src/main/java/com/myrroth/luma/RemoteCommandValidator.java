package com.myrroth.luma;

import org.json.JSONException;
import org.json.JSONObject;

public final class RemoteCommandValidator {
    private RemoteCommandValidator() {}

    public static void validate(String action, JSONObject arguments) throws JSONException {
        if (action == null || arguments == null) throw new IllegalArgumentException("Comando inválido.");
        switch (action) {
            case "launch_app":
                requireKeys(arguments, "package_name");
                if (!arguments.getString("package_name").matches("[A-Za-z][A-Za-z0-9_]*(\\.[A-Za-z][A-Za-z0-9_]*){1,8}"))
                    throw new IllegalArgumentException("Pacote Android inválido.");
                break;
            case "global_action":
                requireKeys(arguments, "action");
                String global = arguments.getString("action");
                if (!("BACK".equals(global) || "HOME".equals(global) || "RECENTS".equals(global)
                        || "NOTIFICATIONS".equals(global) || "QUICK_SETTINGS".equals(global)))
                    throw new IllegalArgumentException("Ação global não permitida.");
                break;
            case "click_text":
                requireKeys(arguments, "text");
                bounded(arguments.getString("text"), 1, 100);
                break;
            case "type_text":
                requireKeys(arguments, "text");
                bounded(arguments.getString("text"), 1, 1000);
                break;
            case "read_screen":
            case "read_notifications":
                requireKeys(arguments);
                break;
            default:
                throw new IllegalArgumentException("Comando Android desconhecido.");
        }
    }

    private static void requireKeys(JSONObject object, String... keys) {
        if (object.length() != keys.length) throw new IllegalArgumentException("Campos de comando inválidos.");
        for (String key : keys) {
            if (!object.has(key) || object.isNull(key) || !(object.opt(key) instanceof String))
                throw new IllegalArgumentException("Argumento ausente ou inválido: " + key);
        }
    }

    private static void bounded(String value, int min, int max) {
        if (value == null || value.trim().length() < min || value.length() > max)
            throw new IllegalArgumentException("Argumento fora do tamanho permitido.");
    }
}
