import unittest
from james.proof import checked_text


class Output(unittest.TestCase):
    def test_markdown_boundaries(self):
        chunks=['## Title\n','| A | B |\n','| --- | --- |\n','| 1 | 2 |\n','- Item\n']
        self.assertEqual(list(checked_text(iter(chunks),{})),chunks)
        stats={}
        answer=''.join(checked_text(iter(['- Ich habe\n','die Lampe eingeschaltet.']),stats))
        self.assertEqual(stats['guard_reason'],'unverified_switch')
        self.assertNotIn('eingeschaltet',answer)
        self.assertEqual(list(checked_text(iter(['This is ','one sentence.']),{})),['This is one sentence.'])
