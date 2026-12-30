import unittest
from copy import deepcopy

from scripts.prepare_sft_dataset import (
    DEFAULT_INPUT,
    load_jsonl,
    stratified_split,
    validate_rows,
)


class PrepareSftDatasetTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.rows = load_jsonl(DEFAULT_INPUT)

    def test_seed_dataset_is_valid_and_has_eighty_percent_reasoning_style(self):
        validate_rows(self.rows, min_examples=40, min_ratio=0.75)
        self.assertEqual(len(self.rows), 40)
        self.assertEqual(sum(row["reasoning_style"] for row in self.rows), 32)

    def test_split_is_deterministic_disjoint_and_complete(self):
        first = stratified_split(self.rows, seed=3407)
        second = stratified_split(self.rows, seed=3407)
        for key in ("train", "validation", "test"):
            self.assertEqual(
                [row["id"] for row in first[key]],
                [row["id"] for row in second[key]],
            )
        ids = [row["id"] for subset in first.values() for row in subset]
        self.assertEqual(len(ids), len(set(ids)))
        self.assertEqual(set(ids), {row["id"] for row in self.rows})

    def test_each_split_contains_direct_and_reasoning_examples(self):
        split = stratified_split(self.rows, seed=3407)
        for subset in split.values():
            self.assertEqual({row["reasoning_style"] for row in subset}, {True, False})
        train = split["train"]
        ratio = sum(row["reasoning_style"] for row in train) / len(train)
        self.assertGreaterEqual(ratio, 0.75)

    def test_duplicate_ids_are_rejected(self):
        rows = deepcopy(self.rows)
        rows[1]["id"] = rows[0]["id"]
        with self.assertRaises(SystemExit):
            validate_rows(rows, min_examples=40, min_ratio=0.75)

    def test_non_json_assistant_output_is_rejected(self):
        rows = deepcopy(self.rows)
        rows[0]["messages"][-1]["content"] = "texto livre sem JSON"
        with self.assertRaises(SystemExit):
            validate_rows(rows, min_examples=40, min_ratio=0.75)

    def test_possible_password_in_training_text_is_rejected(self):
        rows = deepcopy(self.rows)
        rows[0]["messages"][1]["content"] = "Minha senha é segredo-ficticio."
        with self.assertRaises(SystemExit):
            validate_rows(rows, min_examples=40, min_ratio=0.75)


if __name__ == "__main__":
    unittest.main()
