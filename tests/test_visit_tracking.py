import unittest
from unittest.mock import Mock, patch

import app as site


class VisitTrackingTests(unittest.TestCase):
    def test_first_and_return_visits_use_the_same_cookie_id(self):
        client = site.app.test_client()
        with patch.object(site, 'db') as db, patch.object(site, 'firestore', create=True) as store:
            store.ArrayUnion.side_effect = lambda values: values
            write = db.collection.return_value.document.return_value.set
            client.get('/demo')
            for page in ('/', '/demo', '/'):
                client.post('/api/track', json={'page': page})
            uid = client.get_cookie('lunch_uid').value
            self.assertEqual([call.args[0]['unique_visitors'] for call in write.call_args_list], [[uid]] * 3)
            self.assertEqual([call.args[0]['visit_log'][0]['ip'] for call in write.call_args_list], [uid] * 3)

    def test_release_probe_does_not_count_or_issue_visitor_cookie(self):
        client = site.app.test_client()
        with patch.object(site, 'db', Mock()) as db:
            client.get('/demo', headers={'User-Agent': 'Python-urllib/3.12'})
            client.post('/api/track', json={'page': '/'}, headers={'User-Agent': 'Python-urllib/3.12'})
            db.collection.assert_not_called()
            self.assertIsNone(client.get_cookie('lunch_uid'))

    def test_unconfirmed_page_requests_do_not_create_visitors(self):
        client = site.app.test_client(use_cookies=False)
        with patch.object(site, 'db', Mock()) as db:
            for _ in range(4):
                client.head('/demo')
                client.get('/demo')
                client.post('/api/track', json={'page': '/demo'})
            db.collection.assert_not_called()
