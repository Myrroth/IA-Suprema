package com.myrroth.luma;

import org.junit.Test;
import static org.junit.Assert.assertEquals;
import static org.junit.Assert.assertThrows;

public class AttachmentUtilsTest {
    @Test public void mapsSupportedExtensionsToServerMimeTypes() {
        assertEquals("image/jpeg", AttachmentUtils.mimeFor("photo.jpg", "image/jpeg"));
        assertEquals("application/pdf", AttachmentUtils.mimeFor("report.pdf", "application/pdf"));
        assertEquals("application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                AttachmentUtils.mimeFor("notes.docx", "application/octet-stream"));
        assertEquals("audio/webm", AttachmentUtils.mimeFor("voice.webm", "audio/webm"));
        assertEquals("video/webm", AttachmentUtils.mimeFor("clip.webm", "video/webm"));
    }

    @Test public void rejectsUnsupportedExtensions() {
        assertThrows(IllegalArgumentException.class,
                () -> AttachmentUtils.mimeFor("archive.zip", "application/zip"));
        assertThrows(IllegalArgumentException.class,
                () -> AttachmentUtils.mimeFor("file-without-extension", "text/plain"));
    }

    @Test public void enforcesServerAttachmentLimits() {
        AttachmentUtils.validateSize(1024, "application/pdf");
        AttachmentUtils.validateSize(AttachmentUtils.MAX_IMAGE_BYTES, "image/png");
        AttachmentUtils.validateSize(AttachmentUtils.MAX_FILE_BYTES, "application/pdf");
        assertThrows(IllegalArgumentException.class,
                () -> AttachmentUtils.validateSize(0, "image/png"));
        assertThrows(IllegalArgumentException.class,
                () -> AttachmentUtils.validateSize(AttachmentUtils.MAX_IMAGE_BYTES + 1L, "image/jpeg"));
        assertThrows(IllegalArgumentException.class,
                () -> AttachmentUtils.validateSize(AttachmentUtils.MAX_FILE_BYTES + 1L, "application/pdf"));
    }
}
