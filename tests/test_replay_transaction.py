"""Replay requests must not commit another thread's in-flight writes."""
import sqlite3
import threading
import unittest
from types import SimpleNamespace

from anfroom import replay


class ReplayTransactionTest(unittest.TestCase):
    def test_all_replay_db_operations_wait_for_room_transaction(self):
        owner = {"id": "synthetic-owner", "role": "owner", "name": "owner"}
        base_lock = threading.RLock()
        db = sqlite3.connect(":memory:", check_same_thread=False)
        self.addCleanup(db.close)
        db.row_factory = sqlite3.Row
        room = SimpleNamespace(db=db, lock=base_lock)
        db.executescript("""
            CREATE TABLE sentinel(value TEXT);
            CREATE TABLE agents(id TEXT, name TEXT, paused INTEGER, revoked INTEGER,
                                last_heartbeat INTEGER, role TEXT);
            CREATE TABLE rooms(id TEXT, visibility TEXT, e2ee INTEGER);
            CREATE TABLE tasks(id TEXT, title TEXT, status TEXT,
                               updated INTEGER, room_id TEXT);
            CREATE TABLE decisions(id TEXT, question TEXT, created INTEGER,
                                   outcome TEXT, room_id TEXT);
        """)
        rid = replay.start_recording(room, owner, "synthetic")["recording_id"]
        replay.record_event(room, owner, rid, "task/example", "working")
        bp = replay.blueprint(room, owner, rid)
        operations = [
            ("start", lambda: replay.start_recording(room, owner, "another")),
            ("record", lambda: replay.record_event(room, owner, rid, "task/example", "done")),
            ("list", lambda: replay.list_recordings(room, owner)),
            ("note", lambda: replay.add_note(room, owner, rid, 1, "note", "synthetic")),
            ("view", lambda: replay.view(room, owner, rid)),
            ("blueprint", lambda: replay.blueprint(room, owner, rid)),
            ("apply", lambda: replay.apply_blueprint(room, owner, rid, bp)),
            ("incident", lambda: replay.incident_view(room, owner, rid)),
            ("export", lambda: replay.export_recording(room, owner, rid)),
            ("capture", lambda: replay.capture(room, owner)),
            ("seal", lambda: replay.seal_recording(room, owner, rid)),
        ]
        for name, action in operations:
            with self.subTest(operation=name):
                reached = threading.Event()
                attempted = threading.Event()
                errors = []

                class ObservedLock:
                    def __enter__(self):
                        attempted.set()
                        reached.set()
                        base_lock.acquire()
                        return self

                    def __exit__(self, *_):
                        base_lock.release()

                def worker():
                    try:
                        action()
                    except PermissionError as exc:
                        if name != "export":
                            errors.append(exc)
                    except Exception as exc:
                        errors.append(exc)
                    finally:
                        reached.set()

                room.lock = ObservedLock()
                thread = threading.Thread(target=worker, daemon=True)
                with base_lock:
                    db.execute("INSERT INTO sentinel VALUES (?)", (name,))
                    thread.start()
                    # A fixed request reaches its lock before any SQL. A broken
                    # read completes, or a broken record attempts the lock only
                    # after its schema setup already implicitly committed.
                    signalled = reached.wait(5)
                    waited = attempted.is_set()
                    transaction_intact = db.in_transaction
                    db.rollback()
                thread.join(5)
                room.lock = base_lock
                self.assertTrue(signalled, "worker did not reach replay request")
                self.assertFalse(thread.is_alive(), "replay deadlocked")
                self.assertEqual(errors, [])
                self.assertTrue(transaction_intact, "replay committed someone else's work")
                self.assertTrue(waited, "replay did not take the room lock")
                self.assertEqual(db.execute("SELECT COUNT(*) FROM sentinel WHERE value=?",
                                            (name,)).fetchone()[0], 0)
        self.assertTrue(replay.view(room, owner, rid)["sealed"])


if __name__ == "__main__":
    unittest.main()
