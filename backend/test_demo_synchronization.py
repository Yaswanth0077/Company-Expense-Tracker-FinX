from decimal import Decimal
from unittest import TestCase

from fastapi.testclient import TestClient

import main


class DemoSynchronizationTests(TestCase):
    def test_session_edits_feed_financial_and_ml_readers(self):
        client = TestClient(main.app)
        a, b = ({'X-FinX-Demo-Session': client.post('/api/demo/session').json()['token']} for _ in range(2))

        def get(path, headers):
            response = client.get(path, headers=headers)
            response.raise_for_status()
            return response.json()

        def number(value):
            return Decimal(str(value))

        def engineering(headers):
            departments = get('/api/demo/departments?month=2026-11', headers)['departments']
            return next(number(row['actual_expenses_inr']) for row in departments if row['department'] == 'Engineering')

        def check(headers, delta):
            summary = get('/api/demo/overview?month=2026-11', headers)['summary']
            report = get('/api/demo/report?month=2026-11', headers)
            rows = get('/api/demo/transactions?month=2026-11', headers)['transactions']
            answer = client.post('/api/chat', headers=headers, json={'data_mode':'demo','month':'2026-11',
                'message':'All months data','conversational':True}).json()['tables'][0]['rows'][-1]
            expenses = Decimal('6500674.53') + delta
            self.assertEqual(number(summary['total_income']), Decimal('9674681.06'))
            self.assertEqual(number(summary['total_expenses']), expenses)
            self.assertEqual(number(summary['net_profit']), Decimal('3174006.53')-delta)
            self.assertEqual(number(report['total_expenses']), expenses)
            self.assertEqual(number(answer[2]), expenses)
            self.assertEqual(sum(number(r['amount']) for r in rows if r['type']=='expense' and
                                 r['transaction_status']=='posted'), expenses)

        check(a, 0)
        forecast = '/api/demo/forecast-dashboard?department=Engineering&as_of=2026-11-15'
        anomaly = '/api/ml/anomalies?department=Engineering&month=2026-11'
        original = get(forecast, b)
        row = {'type':'expense','category':'Cloud and Infrastructure','description':'Synchronization test',
               'department':'Engineering','transaction_date':'2026-11-10','amount':'50000'}
        tx = client.post('/api/demo/transactions', headers=a, json=row).raise_for_status().json()['id']
        check(a, 50000)
        check(b, 0)
        self.assertEqual(engineering(a) - engineering(b), 50000)
        self.assertEqual(client.put('/api/demo/transactions/'+tx, headers=b, json=row).status_code,404)
        effective = get(forecast, a)
        self.assertEqual(number(effective['history'][-1]['actual_inr']) -
                         number(original['history'][-1]['actual_inr']), 50000)
        self.assertEqual(get(anomaly, a)['scored'], get(anomaly, b)['scored'] + 1)
        scenario = client.post('/api/demo/what-if', headers=a, json={'month':'2026-11','extra_expense':10000}).json()
        self.assertEqual(number(scenario['projected_expenses']), Decimal('6560674.53'))
        client.put('/api/demo/transactions/'+tx, headers=a, json={**row,'amount':'75000'}).raise_for_status()
        check(a, 75000)
        self.assertEqual(engineering(a) - engineering(b), 75000)
        for period in ('quarter','year'):
            path = '/api/demo/report?month=2026-11&period='+period
            self.assertEqual(number(get(path,a)['total_expenses'])-number(get(path,b)['total_expenses']),75000)
        client.delete('/api/demo/transactions/'+tx, headers=a).raise_for_status()
        check(a, 0)
        check(b, 0)
        self.assertEqual(engineering(a), engineering(b))

        csv = ('transaction_date,type,amount,category,description,department,vendor\n'
               '2027-01-10,expense,35,Cloud and Infrastructure,Future fixture,Engineering,\n')
        for count in (1,0):
            result=client.post('/api/demo/transactions/import-confirm',headers=a,json={'content':csv})
            self.assertEqual(result.raise_for_status().json()['imported'],count)
        self.assertEqual(number(get('/api/demo/report?month=2027-01', a)['total_expenses']),35)
        self.assertEqual(client.get('/api/demo/forecast-dashboard?as_of=2027-01-15',headers=a).status_code,422)
