"""One-time shared history cleanup keeps records and future edits intact."""
from contextlib import closing
from pathlib import Path
import json
import shutil
import sqlite3
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from flowledger.core import Repository
from flowledger import peer_projection, peer_store as store
from flowledger.sync import SyncState, _json
from discovery_test_support import isolate_discovery


def grouped_fields(table):
    fields = ORIGINAL_GROUPS(table)
    if table == 'flows':
        return [('amount', 'units')] + [g for g in fields if g not in [('amount',), ('units',)]]
    return fields


ORIGINAL_GROUPS = peer_projection._groups


class HistoryCleanupTests(unittest.TestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)

    def old_file(self, name='source.sqlite3'):
        path = self.root / name
        with patch.object(store, 'PROTOCOL', 3), patch.object(store, 'upgrade_history', return_value=False), \
                patch.object(peer_projection, '_groups', side_effect=grouped_fields), closing(Repository(path)) as repo:
            flow = repo.save_flow(dict(date='2026-12-01 12:30:15', from_account='Tank', to_account='Kitchen',
                                       amount='3', units='L', tags=['One'], notes='Original'))
            repo.save_account('Tank', units='L', opening_amount='50', opening_at='2026-12-01')
            store.share(repo, 'Water')
            repo.save_flow(dict(flow, amount='4', notes='Current', tags=['One', 'Two']))
            flow = repo.get_flow(flow['flow_id'])
            repo.save_flow(dict(flow, units='kg'))
            repo.save_map_positions({'Tank': (20.5, -70.0)}, ['L', 'kg'])
            repo.save_graph_start(['Tank'], '2026-12-01 10:00:00')
            rows = repo.sync._rows()
            original = store.seed(repo)
            baseline = store.genesis(repo)
            audit = repo.history()
            rowids = list(repo.conn.execute('SELECT rowid,flow_id FROM flows'))
        return path, rows, original, baseline, audit, [tuple(r) for r in rowids]

    def test_upgrade_preserves_records_identity_audit_and_rowids_then_merges_independent_fields(self):
        path, rows, original, baseline, audit, rowids = self.old_file()
        second = self.root / 'second.sqlite3'
        shutil.copyfile(path, second)
        with closing(Repository(path)) as a, closing(Repository(second)) as b:
            self.assertEqual(rows, a.sync._rows())
            self.assertEqual(audit, a.history())
            self.assertEqual(rowids, [tuple(r) for r in a.conn.execute('SELECT rowid,flow_id FROM flows')])
            self.assertEqual(original['dataset'], store.dataset(a))
            self.assertEqual(baseline, store.genesis(a))
            self.assertEqual(original['snapshot'], store.seed(a)['snapshot'])
            self.assertEqual(4, store.seed(a)['protocol'])
            self.assertEqual(1, len(store.inventory(a)))
            self.assertEqual(store.missing(a, []), store.missing(b, []))
            self.assertFalse(store.upgrade_history(a))
            record = a.list_flows()[0]
            a.save_flow(dict(record, amount='11'))
            b.save_flow(dict(record, units='Wh'))
            store.receive(a, store.missing(b, store.inventory(a)))
            store.receive(b, store.missing(a, store.inventory(b)))
            self.assertEqual(a.list_flows(), b.list_flows())
            self.assertEqual(('11', 'Wh'), (a.list_flows()[0]['amount'], a.list_flows()[0]['units']))
            current_seed, events = store.seed(a), store.missing(a, [])
        with closing(Repository(path)) as again:
            self.assertEqual(current_seed, store.seed(again))
            self.assertEqual(events, store.missing(again, []))

    def test_equal_states_with_different_old_edits_consolidate_identically(self):
        path, rows, *_ = self.old_file()
        second = self.root / 'second.sqlite3'
        shutil.copyfile(path, second)
        with patch.object(store, 'PROTOCOL', 3), patch.object(store, 'upgrade_history', return_value=False), \
                patch.object(peer_projection, '_groups', side_effect=grouped_fields), closing(Repository(second)) as repo:
            record = repo.list_flows()[0]
            repo.save_flow(dict(record, notes='Temporary'))
            repo.save_flow(record)
            self.assertEqual(rows, repo.sync._rows())
        with closing(Repository(path)) as a, closing(Repository(second)) as b:
            self.assertEqual(store.seed(a), store.seed(b))
            self.assertEqual(store.missing(a, []), store.missing(b, []))
            self.assertEqual(a.sync._versions(), b.sync._versions())

    @unittest.skipUnless(shutil.which('openssl'), 'test peer identities require OpenSSL')
    def test_three_upgraded_peers_relay_offline_fields_then_a_fresh_device_joins(self):
        from flowledger.peer_network import PeerNode

        isolate_discovery(self)
        path, expected, *_ = self.old_file()
        paths = [path, self.root / 'second.sqlite3', self.root / 'third.sqlite3']
        for copy in paths[1:]:
            shutil.copyfile(path, copy)
        nodes = [PeerNode(self.root / name, name=name, host='127.0.0.1',
                          port=0, discovery=False, interval=3600) for name in ('One', 'Two', 'Three', 'New')]
        for node in nodes:
            self.addCleanup(node.stop)
        # Register each existing copy using the old engine, exactly as before
        # the coordinated update. The catalog must not need to be rewritten.
        with patch.object(store, 'PROTOCOL', 3), patch.object(store, 'upgrade_history', return_value=False):
            datasets = [node.share(file, 'Water') for node, file in zip(nodes, paths)]
        self.assertEqual(1, len(set(datasets)))
        catalog = [node.local_files() for node in nodes[:3]]
        for node in nodes:
            node.start()
        def pair(client, server):
            client.nearby_open()
            server.nearby_open()
            client.nearby_lookup(server.status()['address'])
            client.nearby_request(server.status()['peer_id'])
            incoming = server.nearby_poll()['request']
            server.nearby_approve(incoming['id'])
            client.nearby_poll()
            client.nearby_close()
            server.nearby_close()
        a, b, c, newcomer = nodes
        pair(b, a)
        pair(c, b)
        repos = [Repository(file) for file in paths]
        for repo in repos:
            self.addCleanup(repo.close)
            self.assertEqual(expected, repo.sync._rows())
        self.assertEqual(catalog, [node.local_files() for node in nodes[:3]])
        record = repos[0].list_flows()[0]
        a.port = a.status()['port']
        a.stop()
        repos[0].save_flow(dict(record, amount='12.75'))
        repos[2].save_flow(dict(record, units='Wh'))
        b.sync_once()
        self.assertEqual('Wh', repos[1].list_flows()[0]['units'])
        a.start()
        b.sync_once()
        c.sync_once()
        final = repos[0].list_flows()
        self.assertEqual(('12.75', 'Wh'), (final[0]['amount'], final[0]['units']))
        for repo in repos[1:]:
            self.assertEqual(final, repo.list_flows())
        pair(newcomer, c)
        destination = self.root / 'fresh.sqlite3'
        newcomer.join(datasets[0], c.status()['peer_id'], destination)
        with closing(Repository(destination)) as joined:
            self.assertEqual(final, joined.list_flows())
            self.assertEqual(repos[0].sync._rows(), joined.sync._rows())
            self.assertEqual(set(store.inventory(repos[0])), set(store.inventory(joined)))

    def test_unchanged_empty_dataset_upgrades_without_a_synthetic_edit(self):
        path = self.root / 'empty.sqlite3'
        with patch.object(store, 'PROTOCOL', 3), closing(Repository(path)) as repo:
            shared = store.share(repo, 'Empty')
            original = store.seed(repo)['snapshot']
        with closing(Repository(path)) as repo:
            self.assertEqual(shared, store.dataset(repo))
            self.assertEqual(original, repo.sync._rows())
            self.assertEqual([], store.inventory(repo))
            with closing(Repository(self.root / 'empty-join.sqlite3')) as joined:
                store.join(joined, store.seed(repo))
                self.assertEqual([], joined.list_flows())

    def test_large_cleanup_uses_bounded_events_and_a_new_peer_can_receive_them(self):
        path, *_ = self.old_file()
        with patch.object(store, 'PROTOCOL', 3), patch.object(store, 'upgrade_history', return_value=False), \
                patch.object(peer_projection, '_groups', side_effect=grouped_fields), closing(Repository(path)) as old:
            for index in range(15):
                old.save_flow(dict(date='2026-12-01', from_account='Tank', to_account='Kitchen',
                                   amount=str(index), units='L', notes=str(index) + 'x' * 120))
            expected = old.sync._rows()
        copy = self.root / 'copy.sqlite3'
        shutil.copyfile(path, copy)
        with patch.object(store, 'BATCH_BYTES', 2500), closing(Repository(path)) as a, \
                closing(Repository(copy)) as b, closing(Repository(self.root / 'joined.sqlite3')) as joined:
            edits = store.inventory(a)
            self.assertGreater(len(edits), 1)
            self.assertEqual(edits, store.inventory(b))
            self.assertEqual(expected, a.sync._rows())
            store.join(joined, store.seed(a))
            while True:
                batch = store.missing(a, store.inventory(joined))
                if not batch:
                    break
                self.assertLessEqual(store._event_bytes(batch), 2500)
                store.receive(joined, batch)
            self.assertEqual(expected, joined.sync._rows())
            self.assertEqual(edits, store.inventory(joined))

    def test_oversized_individual_record_leaves_old_history_unchanged(self):
        path, *_ = self.old_file()
        with closing(sqlite3.connect(path)) as db:
            original = list(db.iterdump())
        with patch.object(store, 'BATCH_BYTES', 128):
            with self.assertRaisesRegex(ValueError, 'record is too large'):
                Repository(path)
        with closing(sqlite3.connect(path)) as db:
            self.assertEqual(original, list(db.iterdump()))

    def test_failed_cleanup_rolls_back_seed_events_tokens_and_guards(self):
        path, *_ = self.old_file()
        with closing(sqlite3.connect(path)) as db:
            original = list(db.iterdump())
        with patch.object(SyncState, '_write_versions', side_effect=OSError('Test disk failure')):
            with self.assertRaisesRegex(OSError, 'Test disk failure'):
                Repository(path)
        with closing(sqlite3.connect(path)) as db:
            self.assertEqual(original, list(db.iterdump()))
        with closing(Repository(path)) as repo:
            self.assertEqual(4, store.seed(repo)['protocol'])

    def test_old_writer_cannot_modify_an_upgraded_file(self):
        path, *_ = self.old_file()
        with closing(Repository(path)) as repo:
            expected = repo.list_flows()
        with closing(sqlite3.connect(path)) as old, old:
            old.create_function('flow_peer_write_allowed', 0, lambda: 3)
            with self.assertRaisesRegex(sqlite3.IntegrityError, 'Update flow'):
                old.execute("UPDATE flows SET amount='99'")
        with closing(Repository(path)) as repo:
            self.assertEqual(expected, repo.list_flows())

    def test_invalid_old_history_is_not_reinterpreted(self):
        path, *_ = self.old_file()
        with closing(sqlite3.connect(path)) as db, db:
            trigger = db.execute("SELECT sql FROM sqlite_master WHERE name='peer_immutable_peer_events_update'").fetchone()[0]
            db.execute('DROP TRIGGER peer_immutable_peer_events_update')
            key, payload = db.execute('SELECT id,payload FROM peer_events LIMIT 1').fetchone()
            event = json.loads(payload)
            del event['stamp']
            db.execute('UPDATE peer_events SET payload=? WHERE id=?', (_json(event), key))
            db.execute(trigger)
            original = list(db.iterdump())
        with self.assertRaisesRegex(ValueError, 'unsupported sharing history'):
            Repository(path)
        with closing(sqlite3.connect(path)) as db:
            self.assertEqual(original, list(db.iterdump()))


if __name__ == '__main__':
    unittest.main()
