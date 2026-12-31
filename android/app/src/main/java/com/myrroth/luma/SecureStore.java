package com.myrroth.luma;

import android.content.Context;
import android.content.SharedPreferences;
import android.security.keystore.KeyGenParameterSpec;
import android.security.keystore.KeyProperties;
import android.util.Base64;
import java.nio.ByteBuffer;
import java.nio.charset.StandardCharsets;
import java.security.KeyStore;
import javax.crypto.Cipher;
import javax.crypto.KeyGenerator;
import javax.crypto.SecretKey;
import javax.crypto.spec.GCMParameterSpec;

public final class SecureStore {
    private static final String PREFS = "luma_companion";
    private static final String KEY_ALIAS = "luma_companion_aes_key";
    private static final int IV_LENGTH = 12;
    private final SharedPreferences preferences;

    public SecureStore(Context context) {
        preferences = context.getApplicationContext().getSharedPreferences(PREFS, Context.MODE_PRIVATE);
    }

    public synchronized void saveConnection(String baseUrl, String cookie, String deviceId, String deviceToken) throws Exception {
        String normalized = normalizeBaseUrl(baseUrl);
        String previousBase = preferences.getString("base_url", "");
        String previousDevice = preferences.getString("device_id", "");
        SharedPreferences.Editor editor = preferences.edit()
                .putString("base_url", normalized)
                .putString("device_id", deviceId)
                .putString("session_cookie_enc", encrypt(cookie))
                .putString("device_token_enc", encrypt(deviceToken));
        if (!normalized.equals(previousBase) || !deviceId.equals(previousDevice)) {
            editor.remove("last_response_fingerprint");
        }
        editor.apply();
    }

    public synchronized void saveSessionCookie(String cookie) throws Exception {
        preferences.edit().putString("session_cookie_enc", encrypt(cookie)).apply();
    }

    public String getBaseUrl() { return preferences.getString("base_url", ""); }
    public String getDeviceId() { return preferences.getString("device_id", ""); }
    public String getSessionCookie() throws Exception { return decrypt(preferences.getString("session_cookie_enc", null)); }
    public String getDeviceToken() throws Exception { return decrypt(preferences.getString("device_token_enc", null)); }
    public String getLastResponseFingerprint() {
        return preferences.getString("last_response_fingerprint", null);
    }
    public synchronized void saveLastResponseFingerprint(String fingerprint) {
        preferences.edit().putString("last_response_fingerprint", fingerprint == null ? "" : fingerprint).apply();
    }

    public boolean hasPairing() {
        return !getDeviceId().isEmpty() && preferences.contains("device_token_enc") && !getBaseUrl().isEmpty();
    }

    public synchronized void clear() { preferences.edit().clear().apply(); }

    public static String normalizeBaseUrl(String raw) {
        if (raw == null) throw new IllegalArgumentException("Informe o endereço HTTPS da Luma.");
        String value = raw.trim();
        while (value.endsWith("/")) value = value.substring(0, value.length() - 1);
        if (!value.startsWith("https://") || value.length() < 12) {
            throw new IllegalArgumentException("O endereço precisa começar com https://.");
        }
        return value;
    }

    private synchronized SecretKey getOrCreateKey() throws Exception {
        KeyStore keyStore = KeyStore.getInstance("AndroidKeyStore");
        keyStore.load(null);
        java.security.Key existing = keyStore.getKey(KEY_ALIAS, null);
        if (existing instanceof SecretKey) return (SecretKey) existing;
        KeyGenerator generator = KeyGenerator.getInstance(KeyProperties.KEY_ALGORITHM_AES, "AndroidKeyStore");
        generator.init(new KeyGenParameterSpec.Builder(KEY_ALIAS,
                KeyProperties.PURPOSE_ENCRYPT | KeyProperties.PURPOSE_DECRYPT)
                .setBlockModes(KeyProperties.BLOCK_MODE_GCM)
                .setEncryptionPaddings(KeyProperties.ENCRYPTION_PADDING_NONE)
                .setRandomizedEncryptionRequired(true).build());
        return generator.generateKey();
    }

    private String encrypt(String value) throws Exception {
        if (value == null) throw new IllegalArgumentException("Valor secreto ausente.");
        Cipher cipher = Cipher.getInstance("AES/GCM/NoPadding");
        cipher.init(Cipher.ENCRYPT_MODE, getOrCreateKey());
        byte[] iv = cipher.getIV();
        byte[] ciphertext = cipher.doFinal(value.getBytes(StandardCharsets.UTF_8));
        ByteBuffer buffer = ByteBuffer.allocate(iv.length + ciphertext.length);
        buffer.put(iv).put(ciphertext);
        return Base64.encodeToString(buffer.array(), Base64.NO_WRAP);
    }

    private String decrypt(String encoded) throws Exception {
        if (encoded == null || encoded.isEmpty()) return "";
        byte[] combined = Base64.decode(encoded, Base64.NO_WRAP);
        if (combined.length <= IV_LENGTH) throw new IllegalStateException("Credencial local inválida.");
        ByteBuffer buffer = ByteBuffer.wrap(combined);
        byte[] iv = new byte[IV_LENGTH];
        buffer.get(iv);
        byte[] ciphertext = new byte[buffer.remaining()];
        buffer.get(ciphertext);
        Cipher cipher = Cipher.getInstance("AES/GCM/NoPadding");
        cipher.init(Cipher.DECRYPT_MODE, getOrCreateKey(), new GCMParameterSpec(128, iv));
        return new String(cipher.doFinal(ciphertext), StandardCharsets.UTF_8);
    }
}
