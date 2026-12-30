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


    def test_markdown_tables_are_rendered_as_aligned_terminal_rows(self):
        source = "| Componente | Estado |\n| --- | --- |\n| Voz | Funciona |\n"
        segments = markdown_segments(source, width=60)
        output = "".join(value for value, _tags in segments)
        tags = [tag for _value, segment_tags in segments for tag in segment_tags]

        self.assertIn("│ Componente", output)
        self.assertIn("│ Estado", output)
        self.assertIn("├", output)
        self.assertIn("│ Voz", output)
        self.assertIn("md_heading", tags)
        self.assertIn("md_rule", tags)
        self.assertNotIn("| --- |", output)

    def test_markdown_tables_wrap_long_cells_to_the_available_width(self):
        source = "| Item | Explicação |\n| --- | --- |\n| Luma | Esta célula contém uma explicação suficientemente longa para quebrar em várias linhas. |\n"
        output = visible(source)
        self.assertIn("Explicação", output)
        self.assertIn("suficientemente", output)
        self.assertIn("várias", output)

    def test_markdown_links_keep_their_destination_visible(self):
        source = "Leia a [documentação](https://example.com/docs)."
        segments = markdown_segments(source)
        output = "".join(value for value, _tags in segments)
        tags = [tag for _value, segment_tags in segments for tag in segment_tags]
        self.assertEqual(
            output,
            "Leia a documentação <https://example.com/docs>.",
        )
        self.assertIn("md_link", tags)
        self.assertEqual(speech_text(source), "Leia a documentação.")

    def test_pipe_table_inside_fenced_code_is_not_parsed_as_a_table(self):
        fence = chr(96) * 3
        source = fence + "text\n| A | B |\n| --- | --- |\n" + fence
        output = visible(source)
        self.assertIn("| A | B |", output)
        self.assertIn("| --- | --- |", output)



if __name__ == "__main__":
    unittest.main()
