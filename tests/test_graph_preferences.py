"""Shared graph dates, exact ranges, and session undo across desktop and phone."""
from contextlib import closing
from datetime import datetime
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

from flowledger.core import Repository, graph_account_key
from flowledger.history import SessionHistory
from flowledger import peer_store
from flowledger.sync import SyncConflict, SyncState
from mobile.bridge import MobileStore


class GraphPreferenceTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.store = MobileStore(self.root / 'phone')
        self.addCleanup(self.store.close)
        self.store.open('energy', create=True)
        self.repo = self.store.repo
        self.repo.save_account('Battery', '233', '2026-10-01', 'Wh')
        self.repo.save_account('Lamp', '0', '2026-10-01', 'Wh')
        self.repo.save_account('Battery', '10', '2026-10-01', 'L')
        self.flow('2026-12-02 09:00:01', '.4')
        self.flow('2026-12-02 09:00:02', '-.4')
        self.flow('2026-12-03 09:00:00', '1', status='Pending')
        self.flow('2026-12-01 08:00:00', '99', status='Canceled')
        self.flow('2026-12-02 09:00:01', '0', units='L')
        self.args = {'pairs': [['Battery', 'Wh']], 'basis': 'Confirmed'}

    def flow(self, when, amount, **kwargs):
        return self.repo.save_flow(dict(date=when, amount=amount, units=kwargs.get('units', 'Wh'),
            from_account='Battery', to_account='Lamp', status=kwargs.get('status', 'Complete')))

    def save(self, start, pairs=None):
        return self.store.dispatch('save_graph_start', dict(current=self.store.dataset,
            pairs=pairs or self.args['pairs'], start=start))

    def test_account_set_start_persists_independent_of_order_units_and_view(self):
        pairs = [['Battery', 'Wh'], ['Lamp', 'Wh']]
        self.save('2026-12-2 9', pairs)
        self.save('2026-12-2 8:30')
        self.assertEqual(self.repo.graph_start(['LAMP', 'Battery', 'Lamp']), '2026-12-02 09:00:00')
        self.assertEqual(self.repo.graph_start(['battery']), '2026-12-02 08:30:00')
        self.assertIsNone(self.repo.graph_start(['Lamp']))
        for requested in ([['Battery', 'Wh']], [['Battery', 'L']]):
            graph = self.store.graph(dict(self.args, pairs=requested))
            self.assertEqual(graph['start'], '2026-12-02 08:30:00')
        self.store.open('energy')
        self.repo = self.store.repo
        self.assertEqual(self.store.graph(self.args)['saved_start'], '2026-12-02 08:30:00')
        state = self.store.state()
        self.assertEqual(state['graph_starts'][graph_account_key(['battery'])], '2026-12-02 08:30:00')
        with closing(Repository(self.repo.path)) as desktop:
            self.assertEqual(desktop.load_graph_starts(), state['graph_starts'])

    def test_fit_uses_flow_dates_and_keeps_saved_start_and_exact_start_step(self):
        self.save('2026-12-01')
        before = self.repo.load_graph_starts()
        graph = self.store.graph(dict(self.args, fit=True, start='2020-01-01', end='2030-01-01'))
        self.assertEqual((graph['start'], graph['end']),
                         ('2026-12-02 09:00:01', '2026-12-02 09:00:02'))
        self.assertEqual([p[:2] for p in graph['series'][0]['points']], [
            ['2026-12-02 09:00:01', '233'],
            ['2026-12-02 09:00:01', '232.6'],
            ['2026-12-02 09:00:02', '233']])
        self.assertEqual(self.repo.load_graph_starts(), before)
        self.assertEqual(self.store.graph(dict(self.args, fit=True, basis='Including Pending'))['end'],
                         '2026-12-03 09:00:00')
        self.assertEqual(self.store.graph(self.args)['start'], '2026-12-01 00:00:00')

    def test_combined_flag_distinguishes_account_names_from_aggregate_labels(self):
        self.repo.save_account('Combined: Reserve', '5', '2026-12-01', 'Wh')
        self.repo.save_flow(dict(date='2026-12-02', from_account='Combined: Reserve',
            to_account='Battery', amount='1', units='Wh'))
        graph = self.store.graph(dict(self.args, pairs=[['Combined: Reserve', 'Wh'], ['Battery', 'Wh']],
                                      combined=True, fit=True))
        self.assertEqual([series['combined'] for series in graph['series']], [False, False, True])
        self.assertFalse(next(series for series in graph['series'] if series['name'] == 'Combined: Reserve')['combined'])

    def test_present_and_custom_second_ranges(self):
        with patch('mobile.bridge.datetime') as clock:
            clock.now.return_value = datetime(2026, 12, 2, 9, 0, 30)
            graph = self.store.graph(self.args)
            self.assertEqual((graph['start'], graph['end']),
                             ('2026-12-02 09:00:01', '2026-12-02 09:00:30'))
            self.assertEqual(self.store.graph(dict(self.args, end='Present'))['end'], graph['end'])
            self.assertEqual(graph['series'][0]['points'][-1][1], '233')
        graph = self.store.graph(dict(self.args, start='2026-12-2 9:0:1', end='2026-12-2 9:0:1'))
        self.assertEqual([p[1] for p in graph['series'][0]['points']], ['233', '232.6'])
        with self.assertRaisesRegex(ValueError, 'From must'):
            self.store.graph(dict(self.args, start='2026-12-3', end='2026-12-2'))
        with self.assertRaisesRegex(ValueError, 'To:'):
            self.store.graph(dict(self.args, end='2026-12-32'))

    def test_no_eligible_flows_falls_back_to_anchor_and_selection_can_be_empty(self):
        self.flow('2026-12-04 12:00:00', '1', units='kg', status='Canceled')
        self.repo.save_account('Battery', '5', '2026-11-03 10:20:30', 'kg')
        graph = self.store.graph(dict(self.args, pairs=[['Battery', 'kg']], fit=True))
        self.assertEqual(graph['start'], '2026-11-03 10:20:30')
        self.assertEqual(graph['end'], graph['start'])
        self.assertEqual(graph['series'][0]['points'][0][1], '5')
        self.assertEqual(self.store.graph(dict(self.args, pairs=[]))['series'], [])

    def test_preference_undo_noop_redo_and_wrong_file_guard(self):
        before = self.repo.list_flows()
        self.save('2026-12-01')
        self.save('2026-12-02')
        self.store.history.undo()
        self.save('2026-12-01')
        self.assertTrue(self.store.history.can_redo)
        self.store.history.redo()
        self.assertEqual(self.repo.graph_start(['Battery']), '2026-12-02 00:00:00')
        with self.assertRaisesRegex(ValueError, 'current file changed'):
            self.store.dispatch('save_graph_start', dict(current='different.sqlite3',
                pairs=self.args['pairs'], start='2026-12-03'))
        with self.assertRaisesRegex(ValueError, 'selected accounts changed'):
            self.save('2026-12-03', [['Battery', 'Wh'], ['Missing', 'Wh']])
        self.assertEqual(self.repo.graph_start(['Battery']), '2026-12-02 00:00:00')
        self.assertEqual(self.repo.list_flows(), before)

    def test_shared_preference_relays_latest_value_and_blocks_stale_undo(self):
        self.save('2026-12-01')
        shared = peer_store.share(self.repo, 'Energy')
        seed = peer_store.seed(self.repo)
        with closing(Repository(self.root / 'desktop.sqlite3')) as desktop:
            peer_store.join(desktop, seed)
            self.assertEqual(peer_store.dataset(desktop), shared)
            self.assertEqual(desktop.graph_start(['Battery']), '2026-12-01 00:00:00')
            self.save('2026-12-02')
            peer_store.receive(desktop, peer_store.missing(self.repo, []))
            desktop.save_graph_start(['Battery'], '2026-12-02 08:30:00')
            peer_store.receive(self.repo, peer_store.missing(desktop, peer_store.inventory(self.repo)))
            self.assertEqual(self.repo.graph_start(['Battery']), '2026-12-02 08:30:00')
            self.assertEqual(peer_store.seed(self.repo), seed)
            with self.assertRaises(SyncConflict):
                self.store.history.undo()
            with closing(Repository(self.root / 'relay.sqlite3')) as relay:
                peer_store.join(relay, seed)
                peer_store.receive(relay, peer_store.missing(desktop, []))
                self.assertEqual(relay.load_graph_starts(), self.repo.load_graph_starts())
            with closing(sqlite3.connect(desktop.path)) as raw:
                with self.assertRaisesRegex(sqlite3.OperationalError, 'flow_peer_write_allowed'):
                    raw.execute("UPDATE graph_starts SET start='2020-01-01 00:00:00'")

    def test_existing_shared_file_adds_empty_table_without_changing_history(self):
        peer_store.share(self.repo, 'Energy')
        self.flow('2026-12-02 12:00:00', '1')
        seed, events, records = peer_store.seed(self.repo), peer_store.missing(self.repo, []), self.repo.list_flows()
        self.repo.conn.execute('DROP TABLE graph_starts')
        self.store.open('energy')
        self.repo = self.store.repo
        self.assertEqual(self.repo.load_graph_starts(), {})
        self.assertEqual(peer_store.seed(self.repo), seed)
        self.assertEqual(peer_store.missing(self.repo, []), events)
        self.assertEqual(self.repo.list_flows(), records)
        self.save('2026-12-01')
        self.assertEqual(self.repo.graph_start(['Battery']), '2026-12-01 00:00:00')

    def test_invalid_metadata_rejected_before_open_or_relay(self):
        for key, start in [('[]', '2026-12-01 00:00:00'),
                           ('["battery","battery"]', '2026-12-01 00:00:00'),
                           ('["Battery"]', '2026-12-01 00:00:00'),
                           ('["battery"]', '2026-12-01')]:
            with self.subTest(key=key, start=start):
                entity = dict(table='graph_starts', key=[key], row=dict(account_set=key, start=start))
                with self.assertRaises(ValueError):
                    SyncState._validate_entity(entity)
        self.repo.conn.execute('INSERT INTO graph_starts VALUES(?,?)', ('[]', '2026-12-01 00:00:00'))
        self.store.close()
        target = self.store.path('energy')
        before = target.read_bytes()
        with self.assertRaisesRegex(ValueError, 'graph account set'):
            Repository(target)
        self.assertEqual(target.read_bytes(), before)


if __name__ == '__main__':
    unittest.main()
