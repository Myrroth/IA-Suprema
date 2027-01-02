package com.myrroth.luma;

import android.accessibilityservice.AccessibilityService;
import android.content.Intent;
import android.os.Bundle;
import android.view.accessibility.AccessibilityEvent;
import android.view.accessibility.AccessibilityNodeInfo;
import org.json.JSONArray;
import org.json.JSONObject;
import java.util.ArrayList;
import java.util.List;

public class LumaAccessibilityService extends AccessibilityService {
    private static volatile LumaAccessibilityService instance;

    public static LumaAccessibilityService getInstance() { return instance; }

    @Override public void onServiceConnected() {
        super.onServiceConnected();
        instance = this;
    }

    @Override public void onAccessibilityEvent(AccessibilityEvent event) { }
    @Override public void onInterrupt() { }

    @Override public void onDestroy() {
        if (instance == this) instance = null;
        super.onDestroy();
    }

    public JSONObject perform(String action, JSONObject arguments) throws Exception {
        RemoteCommandValidator.validate(action, arguments);
        switch (action) {
            case "global_action": return globalAction(arguments.getString("action"));
            case "click_text": return clickText(arguments.getString("text"));
            case "type_text": return typeText(arguments.getString("text"));
            case "read_screen": return readScreen();
            default: throw new IllegalArgumentException("Ação não suportada pela Acessibilidade.");
        }
    }

    private JSONObject globalAction(String action) throws Exception {
        int global;
        switch (action) {
            case "BACK": global = GLOBAL_ACTION_BACK; break;
            case "HOME": global = GLOBAL_ACTION_HOME; break;
            case "RECENTS": global = GLOBAL_ACTION_RECENTS; break;
            case "NOTIFICATIONS": global = GLOBAL_ACTION_NOTIFICATIONS; break;
            case "QUICK_SETTINGS": global = GLOBAL_ACTION_QUICK_SETTINGS; break;
            default: throw new IllegalArgumentException("Ação global inválida.");
        }
        if (!performGlobalAction(global)) throw new IllegalStateException("O Android recusou a ação global.");
        return new JSONObject().put("message", "Ação executada: " + action);
    }

    private JSONObject clickText(String wanted) throws Exception {
        AccessibilityNodeInfo root = getRootInActiveWindow();
        if (root == null) throw new IllegalStateException("Não há janela acessível ativa.");
        List<AccessibilityNodeInfo> matches = new ArrayList<>();
        collectMatches(root, wanted, matches, 0);
        if (matches.size() != 1) {
            throw new IllegalStateException(matches.isEmpty()
                    ? "Nenhum controle acessível corresponde ao texto."
                    : "Mais de um controle corresponde ao texto; ação recusada por ambiguidade.");
        }
        AccessibilityNodeInfo node = matches.get(0);
        while (node != null && !node.isClickable()) node = node.getParent();
        if (node == null || !node.isEnabled()) {
            throw new IllegalStateException("O controle correspondente não está clicável e habilitado.");
        }
        if (!node.performAction(AccessibilityNodeInfo.ACTION_CLICK)) {
            throw new IllegalStateException("O Android não confirmou o toque.");
        }
        return new JSONObject().put("message", "Toque enviado ao controle: " + wanted);
    }

    private void collectMatches(AccessibilityNodeInfo node, String wanted,
                                List<AccessibilityNodeInfo> matches, int depth) {
        if (node == null || depth > 20 || matches.size() > 5) return;
        // Never use the current value of an editable/password field as a remote target.
        if (node.isEditable() || node.isPassword()) return;
        CharSequence text = node.getText();
        CharSequence description = node.getContentDescription();
        if ((equalsText(text, wanted) || equalsText(description, wanted)) && node.isVisibleToUser()) {
            matches.add(node);
        }
        for (int i = 0; i < node.getChildCount() && matches.size() <= 5; i++) {
            collectMatches(node.getChild(i), wanted, matches, depth + 1);
        }
    }

    private boolean equalsText(CharSequence value, String wanted) {
        return value != null && value.toString().trim().equalsIgnoreCase(wanted.trim());
    }

    private JSONObject typeText(String text) throws Exception {
        AccessibilityNodeInfo root = getRootInActiveWindow();
        if (root == null) throw new IllegalStateException("Não há janela acessível ativa.");
        AccessibilityNodeInfo focused = root.findFocus(AccessibilityNodeInfo.FOCUS_INPUT);
        if (focused == null || !AccessibilityContentPolicy.canType(
                focused.isEditable(), focused.isEnabled(), focused.isPassword())) {
            throw new IllegalStateException(
                    "O campo focado não é editável, está desabilitado ou é protegido por senha.");
        }
        Bundle bundle = new Bundle();
        bundle.putCharSequence(AccessibilityNodeInfo.ACTION_ARGUMENT_SET_TEXT_CHARSEQUENCE, text);
        if (!focused.performAction(AccessibilityNodeInfo.ACTION_SET_TEXT, bundle)) {
            throw new IllegalStateException("O aplicativo recusou a inserção de texto.");
        }
        return new JSONObject().put("message", "Texto inserido no campo focado; nada foi enviado automaticamente.");
    }

    private JSONObject readScreen() throws Exception {
        AccessibilityNodeInfo root = getRootInActiveWindow();
        if (root == null) throw new IllegalStateException("Não há janela acessível ativa.");
        JSONArray items = new JSONArray();
        collectVisibleText(root, items, 0);
        return new JSONObject().put("items", items).put("message", "Conteúdo acessível da janela atual.");
    }

    private void collectVisibleText(AccessibilityNodeInfo node, JSONArray items, int depth) throws Exception {
        if (node == null || depth > 20 || items.length() >= 150) return;
        if (AccessibilityContentPolicy.canExposeText(
                node.isVisibleToUser(), node.isEditable(), node.isPassword())) {
            CharSequence text = node.getText();
            CharSequence description = node.getContentDescription();
            String value = AccessibilityContentPolicy.safeText(text, false, 500);
            String desc = AccessibilityContentPolicy.safeText(description, false, 500);
            if (!value.isEmpty() || !desc.isEmpty()) {
                items.put(new JSONObject()
                        .put("text", value)
                        .put("description", desc)
                        .put("class", String.valueOf(node.getClassName())));
            }
        }
        // Editable/password subtrees may expose values through descendants; do not traverse them.
        if (node.isEditable() || node.isPassword()) return;
        for (int i = 0; i < node.getChildCount() && items.length() < 150; i++) {
            collectVisibleText(node.getChild(i), items, depth + 1);
        }
    }
}
