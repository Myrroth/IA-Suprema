import unittest

from ia_suprema.formatting import markdown_segments, speech_text


def visible(markdown: str, *, streaming: bool = False) -> str:
    return "".join(value for value, _tags in markdown_segments(markdown, streaming=streaming))


class MarkdownFormattingTests(unittest.TestCase):
    def test_bold_and_italic_are_rendered_without_delimiters(self):
        segments = markdown_segments("**forte** e *leve*")
        self.assertEqual("".join(value for value, _tags in segments), "forte e leve")
        self.assertTrue(any("md_bold" in tags for _value, tags in segments))
        self.assertTrue(any("md_italic" in tags for _value, tags in segments))

    def test_headings_lists_and_quotes_keep_their_content(self):
        source = "# Título\n- **Item**\n> Observação"
        self.assertEqual(visible(source), "Título\n• Item\nObservação")
        tags = [tag for _value, segment_tags in markdown_segments(source) for tag in segment_tags]
        self.assertIn("md_heading", tags)
        self.assertIn("md_list", tags)
        self.assertIn("md_quote", tags)

    def test_unclosed_emphasis_is_styled_while_streaming(self):
        segments = markdown_segments("**ênfase", streaming=True)
        self.assertEqual("".join(value for value, _tags in segments), "ênfase")
        self.assertTrue(all("md_bold" in tags for _value, tags in segments))

    def test_fenced_code_does_not_show_fence_markers(self):
        source = "Exemplo:\n```python\nprint('oi')\n```"
        self.assertEqual(visible(source), "Exemplo:\nprint('oi')\n")
        self.assertIn(
            "md_code",
            [tag for _value, tags in markdown_segments(source) for tag in tags],
        )

    def test_speech_removes_markdown_but_keeps_the_words(self):
        source = "**ATENÇÃO!**\n- *Abra* o [site](https://example.com)."
        spoken = speech_text(source)
        self.assertEqual(spoken, "ATENÇÃO! Abra o site.")
        self.assertNotIn("*", spoken)


if __name__ == "__main__":
    unittest.main()
