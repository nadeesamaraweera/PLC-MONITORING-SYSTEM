import unittest

from main import S7_D_MAP, decode_s7_words


class DecodeS7WordsTests(unittest.TestCase):
    def test_decodes_ten_unsigned_words_from_big_endian_db_bytes(self):
        payload = b"".join(value.to_bytes(2, "big") for value in range(10, 20))

        self.assertEqual(
            decode_s7_words(payload),
            {f"D{index + 10}": index + 10 for index in range(10)},
        )

    def test_rejects_a_db_read_shorter_than_the_configured_map(self):
        with self.assertRaisesRegex(IOError, "expected at least 20"):
            decode_s7_words(bytes(19))

    def test_mapping_uses_consecutive_word_offsets(self):
        self.assertEqual(list(S7_D_MAP.values()), list(range(0, 20, 2)))


if __name__ == "__main__":
    unittest.main()
