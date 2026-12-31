package com.myrroth.luma;

import java.util.Locale;

final class AttachmentUtils {
    static final int MAX_FILE_BYTES = 16 * 1024 * 1024;
    static final int MAX_IMAGE_BYTES = 8 * 1024 * 1024;

    static final String[] PICKER_MIME_TYPES = {
            "image/png", "image/jpeg", "image/webp",
            "text/plain", "text/markdown", "text/csv", "application/json",
            "application/pdf",
            "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            "audio/wav", "audio/mpeg", "audio/mp4", "audio/ogg", "audio/webm",
            "video/mp4", "video/quicktime", "video/x-matroska", "video/webm"
    };

    private AttachmentUtils() { }

    static String mimeFor(String name, String providerMime) {
        if (name == null || name.trim().isEmpty()) {
            throw new IllegalArgumentException("O arquivo não possui nome válido.");
        }
        String filename = name.trim().replace('\\', '/');
        int slash = filename.lastIndexOf('/');
        if (slash >= 0) filename = filename.substring(slash + 1);
        int dot = filename.lastIndexOf('.');
        if (dot <= 0 || dot == filename.length() - 1) {
            throw new IllegalArgumentException("A extensão do arquivo não é reconhecida.");
        }
        String extension = filename.substring(dot).toLowerCase(Locale.ROOT);
        switch (extension) {
            case ".png": return "image/png";
            case ".jpg":
            case ".jpeg": return "image/jpeg";
            case ".webp": return "image/webp";
            case ".txt": return "text/plain";
            case ".md": return "text/markdown";
            case ".csv": return "text/csv";
            case ".json": return "application/json";
            case ".pdf": return "application/pdf";
            case ".docx":
                return "application/vnd.openxmlformats-officedocument.wordprocessingml.document";
            case ".wav": return "audio/wav";
            case ".mp3": return "audio/mpeg";
            case ".m4a": return "audio/mp4";
            case ".ogg": return "audio/ogg";
            case ".mp4": return "video/mp4";
            case ".mov": return "video/quicktime";
            case ".mkv": return "video/x-matroska";
            case ".webm":
                String supplied = providerMime == null ? "" : providerMime.trim().toLowerCase(Locale.ROOT);
                return "audio/webm".equals(supplied) ? "audio/webm" : "video/webm";
            default:
                throw new IllegalArgumentException("Formato não suportado pela Luma: " + extension);
        }
    }

    static boolean isImage(String mime) {
        return mime != null && mime.startsWith("image/");
    }

    static void validateSize(long bytes, String mime) {
        if (bytes <= 0) throw new IllegalArgumentException("O arquivo está vazio.");
        long limit = isImage(mime) ? MAX_IMAGE_BYTES : MAX_FILE_BYTES;
        if (bytes > limit) {
            throw new IllegalArgumentException(isImage(mime)
                    ? "A imagem ultrapassa o limite de 8 MiB."
                    : "O arquivo ultrapassa o limite de 16 MiB.");
        }
    }
}
