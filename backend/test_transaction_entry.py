from unittest.mock import MagicMock, patch
import unittest
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

import httpx
from fastapi.testclient import TestClient
from openai import RateLimitError
import main
import transaction_entry as entry


class DraftTests(unittest.TestCase):
    def test_local_amounts_and_relative_dates(self):
        for amount, expected in [('25k','25000'),('2 lakh','200000'),('1 crore','10000000')]:
            with self.subTest(amount=amount), patch.object(entry,'groq_client',side_effect=AssertionError):
                data=entry.draft(entry.EntryText(text=f'Paid {amount} for Engineering today',timezone='Asia/Kolkata'),
                                 ['Engineering'],lambda _: {'manual_review':True},main.setting,external=False)
                self.assertEqual(data['fields']['amount'],expected)
                self.assertEqual(data['fields']['transaction_date'],datetime.now(ZoneInfo('Asia/Kolkata')).date().isoformat())
                self.assertEqual(data['missing'],['category'])

    def test_rate_limited_draft_and_ambiguous_fields(self):
        client=MagicMock()
        client.chat.completions.create.side_effect=RateLimitError('limited',response=httpx.Response(
            429,request=httpx.Request('POST','https://example.invalid')),body=None)
        with patch.object(entry,'groq_client',return_value=(client,'fixture')):
            result=TestClient(main.app).post('/api/demo/transactions/draft',json={
                'text':'Paid 25k or 2 lakh for Engineering yesterday or today','timezone':'UTC'}).json()
        self.assertEqual(result['provider'],'local_fallback')
        self.assertTrue({'amount','transaction_date'}.issubset(result['missing']))

    def test_real_gate_and_future_month(self):
        client=TestClient(main.app)
        self.assertEqual(client.get('/api/demo/transactions?month=2027-01').json()['transactions'],[])
        self.assertEqual(client.post('/api/company/transactions/draft',json={'text':'fictional','timezone':'UTC'}).status_code,403)
