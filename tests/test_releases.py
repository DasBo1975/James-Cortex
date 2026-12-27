import unittest
from unittest.mock import patch
from james import releases


class Releases(unittest.TestCase):
    def test_select(self):
        rows = [dict(tag_name=t,draft=False) for t in
                ('v0.4.0-beta9','v0.4.0-beta10','v0.3.8','v0.3.7','v../bad')]
        rows.append(dict(tag_name='v9.0.0',draft=True))
        self.assertEqual(releases.select(rows,'0.4.0-beta1'),'v0.4.0-beta10')
        self.assertEqual(releases.select(rows,'0.3.0'),'v0.3.8')
        rows.append(dict(tag_name='v0.4.0',draft=False))
        self.assertEqual(releases.select(rows,'0.4.0-beta1'),'v0.4.0')

    @patch('james.releases.http.client.HTTPSConnection')
    def test_anonymous(self, https):
        conn=https.return_value
        response=conn.getresponse.return_value
        for code in (301,403,404,429,500):
            response.status=code
            self.assertIn('problem',releases.check('0.4.0-beta1'))
        response.status=200
        response.read.return_value=b'[]'
        self.assertEqual(releases.check('0.4.0-beta1'),{'problem':'noRelease'})
        response.read.return_value=b'[{"tag_name":"v0.4.1","draft":false}]'
        self.assertEqual(releases.check('0.4.0-beta1'),{'tag':'v0.4.1'})
        https.assert_called_with('api.github.com',timeout=6)
        self.assertEqual(set(conn.request.call_args.kwargs['headers']),{'User-Agent','Accept'})
        self.assertTrue(conn.close.called)
