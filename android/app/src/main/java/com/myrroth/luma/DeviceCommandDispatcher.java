package com.myrroth.luma;

import android.content.Context;
import android.content.Intent;
import org.json.JSONObject;

public final class DeviceCommandDispatcher {
    private final Context context;

    public DeviceCommandDispatcher(Context context) {
        this.context = context.getApplicationContext();
    }

    public JSONObject execute(String action, JSONObject arguments) throws Exception {
        RemoteCommandValidator.validate(action, arguments);
        if ("launch_app".equals(action)) {
            String packageName = arguments.getString("package_name");
            Intent intent = context.getPackageManager().getLaunchIntentForPackage(packageName);
            if (intent == null) throw new IllegalStateException("Aplicativo não encontrado ou não pode ser iniciado.");
            intent.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK);
            context.startActivity(intent);
            return new JSONObject().put("message", "Aplicativo iniciado: " + packageName);
        }
        if ("read_notifications".equals(action)) {
            LumaNotificationListener listener = LumaNotificationListener.getInstance();
            if (listener == null) throw new IllegalStateException("Ative o acesso às notificações nas Configurações do Android.");
            return listener.readNotifications();
        }
        LumaAccessibilityService service = LumaAccessibilityService.getInstance();
        if (service == null) throw new IllegalStateException("Ative a Acessibilidade da Luma nas Configurações do Android.");
        return service.perform(action, arguments);
    }
}
