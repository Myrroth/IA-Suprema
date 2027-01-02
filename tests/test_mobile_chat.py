import unittest
from pathlib import Path


class MobileChatSurfaceTests(unittest.TestCase):
    def test_mobile_page_is_packaged_and_chat_only(self):
        page = Path(__file__).parents[1] / "ia_suprema" / "web" / "static" / "mobile.html"
        self.assertTrue(page.is_file())
        html = page.read_text(encoding="utf-8")
        self.assertIn('id="loginForm"', html)
        self.assertIn('id="composer"', html)
        self.assertIn('/api/luma/chat', html)
        self.assertIn('/api/luma/history', html)
        self.assertIn('/api/login', html)
        self.assertIn("somente chat", html)
        self.assertNotIn("getUserMedia", html)
        self.assertNotIn("/api/luma/action", html)
        self.assertNotIn("/ws/sessions/", html)

    def test_mobile_page_does_not_offer_phone_side_effect_approval(self):
        page = Path(__file__).parents[1] / "ia_suprema" / "web" / "static" / "mobile.html"
        html = page.read_text(encoding="utf-8")
        self.assertIn("autorização no notebook", html)
        self.assertNotIn('id="approve"', html)
        self.assertNotIn('id="reject"', html)


    def test_mobile_page_offers_validated_multimedia_upload(self):
        page = Path(__file__).parents[1] / "ia_suprema" / "web" / "static" / "mobile.html"
        html = page.read_text(encoding="utf-8")
        self.assertIn("attachment_base64", html)
        self.assertIn(".pdf", html)
        self.assertIn(".docx", html)
        self.assertIn(".wav", html)
        self.assertIn(".mp4", html)
        self.assertIn("16*1024*1024", html)

if __name__ == "__main__":
    unittest.main()
