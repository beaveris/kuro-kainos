import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import pandas as pd
import fuel_data
import history
from fuel_data import COLUMNS, DailyLink


class HistoryTests(unittest.TestCase):
    def test_distinct_operators_and_conflicting_prices(self):
        rows = [[company, 'Vilniaus m. sav.', 'Vilnius, Testo g. 1',
                 '95 benzinas', price, '2026-09-10']
                for company, price in [('A', 1.5), ('B', 1.6), ('C', 1.7), ('C', 1.8)]]
        rows += [[f'Other {i}', 'Vilniaus m. sav.', f'Testo g. {i+2}',
                  '95 benzinas', 1.5, '2026-09-10'] for i in range(100)]
        with tempfile.TemporaryDirectory() as directory, patch.object(history, 'DATA_DIR', Path(directory)):
            pd.DataFrame(rows, columns=COLUMNS).to_csv(history._day_path('2026-09-10'), index=False)
            result = history.load_history()
            self.assertEqual(result[result.imone.isin(['A', 'B'])].stotis_id.nunique(), 2)
            self.assertFalse((result.imone == 'C').any())

    def test_annual_import_keeps_larger_existing_day(self):
        row = ['A', 'Vilniaus m. sav.', 'Testo g. 1', '95 benzinas', 1.5]
        old = pd.DataFrame([row + ['2026-09-09'], ['B'] + row[1:] + ['2026-09-09']], columns=COLUMNS)
        incoming = pd.DataFrame([row + ['2026-09-09'], row + ['2026-09-10']], columns=COLUMNS)
        incoming['data'] = pd.to_datetime(incoming['data']).dt.date
        with tempfile.TemporaryDirectory() as directory, patch.object(history, 'DATA_DIR', Path(directory)), \
                patch.object(fuel_data, 'list_daily_links', return_value=[DailyLink('annual', 'test')]), \
                patch.object(fuel_data, 'download_daily_xlsx', return_value=b'test'), \
                patch.object(fuel_data, 'parse_daily_xlsx', return_value=incoming):
            path = history._day_path('2026-09-09')
            old.to_csv(path, index=False)
            before = path.read_bytes()
            self.assertEqual(history.sync(), ['2026-09-10'])
            self.assertEqual(path.read_bytes(), before)
            self.assertEqual(history.sync(), [])

    def test_map_uses_individual_price_dates_and_skips_missing_prices(self):
        station = {
            'company': {'name': 'A'}, 'municipality': 'Vilniaus m. sav.', 'address': 'Testo g. 1',
            'prices': {
                'benzinas_95': {'price': None, 'submitted_at': '2026-12-21 10:00:00'},
                'dyzelinas': {'price': 1.99, 'submitted_at': '2026-12-21 10:00:00'},
                'snd': {'price': 0.98, 'submitted_at': '2026-12-18 10:00:00'},
            },
        }
        frame = fuel_data._parse_map_prices({'data': [station]})
        self.assertEqual(len(frame), 1)
        self.assertEqual(frame.iloc[0].tipas, 'Dyzelinas')
        self.assertEqual(frame.iloc[0].data.isoformat(), '2026-12-21')

    def test_disabled_sharepoint_link_falls_back_to_map(self):
        stations = [{
            'company': {'name': 'A'}, 'municipality': 'Vilniaus m. sav.', 'address': f'Testo g. {i}',
            'prices': {'benzinas_95': {'price': 1.59, 'submitted_at': '2026-12-21 10:00:00'}},
        } for i in range(100)]
        with tempfile.TemporaryDirectory() as directory, patch.object(history, 'DATA_DIR', Path(directory)), \
                patch.object(fuel_data, 'list_daily_links', return_value=[DailyLink('annual', 'test')]), \
                patch.object(fuel_data, '_session') as session:
            response = session.return_value.get.return_value
            response.content = b'<html>Link disabled</html>'
            response.json.return_value = {'data': stations}
            self.assertEqual(history.sync(), ['2026-12-21'])
            session.return_value.get.assert_called_with(fuel_data.ENA_LATEST_URL, timeout=30)
            self.assertEqual(history.sync(), [])
            path = history._day_path('2026-12-21')
            before = path.read_bytes()
            response.json.return_value = {'data': stations[:1]}
            with self.assertRaisesRegex(RuntimeError, 'Nepilna'):
                history.sync()
            response.json.return_value = {'data': []}
            with self.assertRaisesRegex(RuntimeError, 'nėra tinkamų'):
                history.sync()
            self.assertEqual(path.read_bytes(), before)


if __name__ == '__main__':
    unittest.main()
