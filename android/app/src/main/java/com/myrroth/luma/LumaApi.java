package com.myrroth.luma;

import org.json.JSONArray;
import org.json.JSONException;
import org.json.JSONObject;
import java.io.BufferedReader;
import java.io.IOException;
import java.io.InputStream;
import java.io.InputStreamReader;
import java.io.OutputStream;
import java.net.HttpURLConnection;
import java.net.URL;
import java.nio.charset.StandardCharsets;

public final class LumaApi {
    private static final int CONNECT_TIMEOUT_MS = 8000;
    private static final int READ_TIMEOUT_MS = 12000;
    private final String baseUrl;
    private final String sessionCookie;
    private final String deviceToken;

    public LumaApi(String baseUrl, String sessionCookie, String deviceToken) {
        this.baseUrl = SecureStore.normalizeBaseUrl(baseUrl);
        this.sessionCookie = sessionCookie == null ? "" : sessionCookie;
        this.deviceToken = deviceToken == null ? "" : deviceToken;
    }

    public static final class LoginResult {
        public final String cookie;
        public LoginResult(String cookie) { this.cookie = cookie; }
    }

    public LoginResult login(String password) throws Exception {
        HttpURLConnection connection = open("/api/login", "POST", "", "");
        try {
            writeBody(connection, new JSONObject().put("password", password));
            int code = connection.getResponseCode();
            String response = readResponse(connection, code);
            if (code < 200 || code >= 300) throw apiError(code, response);
            String header = connection.getHeaderField("Set-Cookie");
            if (header == null || !header.startsWith("ia_suprema_session=")) {
                throw new IOException("O servidor não retornou o cookie de sessão esperado.");
            }
            return new LoginResult(header.split(";", 2)[0]);
        } finally { connection.disconnect(); }
    }

    public JSONObject registerDevice(String name) throws Exception {
        return requestJson("/api/mobile/register", "POST", sessionCookie, "",
                new JSONObject().put("device_name", name));
    }

    public JSONArray history() throws Exception {
        JSONObject result = requestJson("/api/luma/history", "GET", sessionCookie, "", null);
        return result.optJSONArray("messages") == null ? new JSONArray() : result.getJSONArray("messages");
    }

    public JSONObject sendChat(String message) throws Exception {
        return requestJson("/api/luma/chat", "POST", sessionCookie, "",
                new JSONObject().put("message", message));
    }

    public JSONObject sendAttachment(String message, String base64, String mime, String name) throws Exception {
        JSONObject body = new JSONObject()
                .put("message", message == null ? "" : message)
                .put("attachment_base64", base64)
                .put("attachment_mime", mime)
                .put("attachment_name", name);
        // Audio/video uploads can require local media extraction before inference.
        return requestJson("/api/luma/chat", "POST", sessionCookie, "", body, 180000);
    }

    public JSONObject status() throws Exception {
        return requestJson("/api/luma/status", "GET", sessionCookie, "", null);
    }

    public JSONObject nextCommand() throws Exception {
        return requestJson("/api/mobile/commands/next", "GET", "", deviceToken, null);
    }

    public void heartbeat(JSONObject status) throws Exception {
        requestJson("/api/mobile/heartbeat", "POST", "", deviceToken, new JSONObject().put("status", status));
    }

    public void postCommandResult(String commandId, boolean ok, JSONObject result) throws Exception {
        requestJson("/api/mobile/commands/" + commandId + "/result", "POST", "", deviceToken,
                new JSONObject().put("ok", ok).put("result", result));
    }

    public void logout() throws Exception {
        requestJson("/api/logout", "POST", sessionCookie, "", new JSONObject());
    }

    private JSONObject requestJson(String path, String method, String cookie, String bearer, JSONObject body) throws Exception {
        return requestJson(path, method, cookie, bearer, body, READ_TIMEOUT_MS);
    }

    private JSONObject requestJson(String path, String method, String cookie, String bearer,
                                   JSONObject body, int readTimeoutMs) throws Exception {
        HttpURLConnection connection = open(path, method, cookie, bearer, readTimeoutMs);
        try {
            if (body != null) writeBody(connection, body);
            int code = connection.getResponseCode();
            String response = readResponse(connection, code);
            if (code < 200 || code >= 300) throw apiError(code, response);
            return response == null || response.trim().isEmpty() ? new JSONObject() : new JSONObject(response);
        } finally { connection.disconnect(); }
    }

    private HttpURLConnection open(String path, String method, String cookie, String bearer) throws Exception {
        return open(path, method, cookie, bearer, READ_TIMEOUT_MS);
    }

    private HttpURLConnection open(String path, String method, String cookie, String bearer,
                                   int readTimeoutMs) throws Exception {
        URL url = new URL(baseUrl + path);
        if (!"https".equalsIgnoreCase(url.getProtocol())) throw new IOException("A conexão da Luma exige HTTPS.");
        HttpURLConnection connection = (HttpURLConnection) url.openConnection();
        connection.setConnectTimeout(CONNECT_TIMEOUT_MS);
        connection.setReadTimeout(readTimeoutMs);
        connection.setRequestMethod(method);
        connection.setRequestProperty("Accept", "application/json");
        if (cookie != null && !cookie.isEmpty()) connection.setRequestProperty("Cookie", cookie);
        if (bearer != null && !bearer.isEmpty()) connection.setRequestProperty("Authorization", "Bearer " + bearer);
        return connection;
    }

    private static void writeBody(HttpURLConnection connection, JSONObject body) throws IOException {
        connection.setDoOutput(true);
        connection.setRequestProperty("Content-Type", "application/json; charset=utf-8");
        byte[] bytes = body.toString().getBytes(StandardCharsets.UTF_8);
        connection.setFixedLengthStreamingMode(bytes.length);
        try (OutputStream output = connection.getOutputStream()) { output.write(bytes); }
    }

    private static String readResponse(HttpURLConnection connection, int code) throws IOException {
        InputStream stream = code >= 400 ? connection.getErrorStream() : connection.getInputStream();
        if (stream == null) return "";
        StringBuilder value = new StringBuilder();
        try (BufferedReader reader = new BufferedReader(new InputStreamReader(stream, StandardCharsets.UTF_8))) {
            String line;
            while ((line = reader.readLine()) != null && value.length() < 40000) value.append(line);
        }
        return value.toString();
    }

    private static IOException apiError(int code, String response) {
        String detail = response;
        try { detail = new JSONObject(response).optString("detail", response); }
        catch (JSONException ignored) { }
        return new IOException("HTTP " + code + ": " + detail);
    }
}
