import copy
import unittest

from kevoroom.session_tree import (FauxProvider, InputQueue, SessionTree,
                                   run_session)


def seeded():
    tree = SessionTree()
    root = tree.append(None, "message", "plan the release", role="user")
    reply = tree.append(root.id, "message", "draft plan", role="assistant",
                        provider="faux")
    return tree, root, reply


class BranchTests(unittest.TestCase):
    def test_appending_to_old_node_branches_without_rewriting(self):
        tree, root, reply = seeded()
        fork = tree.append(root.id, "message", "plan B", role="assistant",
                           provider="faux")
        self.assertEqual([n.id for n in tree.path_to(reply.id)],
                         [root.id, reply.id])
        self.assertEqual([n.id for n in tree.path_to(fork.id)],
                         [root.id, fork.id])
        self.assertEqual(tree.heads(), [reply.id, fork.id])
        self.assertEqual(tree.get(reply.id).text, "draft plan")

    def test_unknown_parent_and_bad_kind_rejected(self):
        tree, _, _ = seeded()
        with self.assertRaises(ValueError):
            tree.append("nope", "message", "x")
        with self.assertRaises(ValueError):
            tree.append(None, "heartbeat", "x")
        with self.assertRaises(ValueError):
            tree.append(None, "message", "   ")


class CompactionTests(unittest.TestCase):
    def test_compaction_shrinks_context_and_keeps_original(self):
        tree, root, reply = seeded()
        third = tree.append(reply.id, "message", "ship it", role="user")
        head = tree.compact(third.id, "planned; draft agreed", keep_last=1)
        context = tree.context_for(head.id)
        self.assertEqual([c["kind"] for c in context],
                         ["compaction", "message"])
        self.assertEqual(context[0]["text"], "planned; draft agreed")
        self.assertEqual(context[1]["text"], "ship it")
        # Original branch still reads in full, and is still a head.
        self.assertEqual(len(tree.context_for(third.id)), 3)
        self.assertIn(third.id, tree.heads())
        compaction = tree.path_to(head.id)[-2]
        self.assertEqual(compaction.meta["covers"], [root.id, reply.id])
        self.assertEqual(tree.get(head.id).meta["replay_of"], third.id)

    def test_compacting_nothing_is_rejected(self):
        tree, _, reply = seeded()
        with self.assertRaises(ValueError):
            tree.compact(reply.id, "summary", keep_last=2)
        with self.assertRaises(ValueError):
            tree.compact(reply.id, "  ", keep_last=0)


class QueueTests(unittest.TestCase):
    def test_steer_jumps_ahead_of_earlier_follow_up(self):
        queue = InputQueue()
        queue.follow_up("later work")
        queue.steer("stop, use plan B")
        queue.steer("and keep it short")
        self.assertEqual(queue.take_steers(),
                         ["stop, use plan B", "and keep it short"])
        self.assertEqual(queue.take_follow_up(), "later work")
        self.assertIsNone(queue.take_follow_up())


class RunSessionTests(unittest.TestCase):
    def test_faux_run_events_steer_follow_up_and_receipt(self):
        tree, root, _ = seeded()
        queue = InputQueue()
        queue.follow_up("now write the notes")
        queue.steer("shorter, please")
        provider = FauxProvider(["short plan", "notes written"])
        result = run_session(tree, root.id, provider, queue)
        self.assertEqual([e["type"] for e in result["events"]],
                         ["steer_applied", "turn_start",
                          "message_appended", "follow_up_applied",
                          "turn_start", "message_appended"])
        # The steer reached the provider before its first reply.
        self.assertEqual(provider.calls[0][-1]["text"], "shorter, please")
        self.assertEqual(provider.calls[1][-1]["text"],
                         "now write the notes")
        receipt = result["receipt"]
        self.assertEqual(receipt["head"], result["head"])
        self.assertEqual(receipt["providers"], ["faux"])
        self.assertEqual(len(receipt["sha256"]), 64)

    def test_faux_exhaustion_raises_instead_of_inventing(self):
        tree, root, _ = seeded()
        with self.assertRaises(RuntimeError):
            run_session(tree, root.id, FauxProvider([]))

    def test_max_turns_bounds_follow_up_loop(self):
        tree, root, _ = seeded()
        queue = InputQueue()
        for i in range(3):
            queue.follow_up("more %d" % i)
        with self.assertRaises(RuntimeError):
            run_session(tree, root.id,
                        FauxProvider(["a", "b", "c", "d"]), queue,
                        max_turns=2)


class RoundTripTests(unittest.TestCase):
    def test_export_import_round_trip_and_receipt_stable(self):
        tree, _, reply = seeded()
        head = tree.compact(reply.id, "summary", keep_last=1)
        clone = SessionTree.from_dict(copy.deepcopy(tree.to_dict()))
        self.assertEqual(clone.to_dict(), tree.to_dict())
        self.assertEqual(clone.receipt(head.id)["sha256"],
                         tree.receipt(head.id)["sha256"])
        # Appending after import never collides with imported ids.
        node = clone.append(head.id, "message", "next", role="user")
        self.assertNotIn(node.id,
                         [n["id"] for n in tree.to_dict()["nodes"]])

    def test_tampered_history_changes_receipt(self):
        tree, _, reply = seeded()
        data = tree.to_dict()
        data["nodes"][1]["text"] = "a different reply"
        clone = SessionTree.from_dict(data)
        self.assertNotEqual(clone.receipt(reply.id)["sha256"],
                            tree.receipt(reply.id)["sha256"])

    def test_invalid_imports_rejected_whole(self):
        tree, _, _ = seeded()
        good = tree.to_dict()
        for mutate in (
                lambda d: d.update(schema="other/9"),
                lambda d: d["nodes"].append(dict(d["nodes"][0])),
                lambda d: d["nodes"][1].update(parent_id="ghost"),
                lambda d: d["nodes"][0].update(
                    parent_id=d["nodes"][1]["id"]),
                lambda d: d["nodes"][0].update(kind="heartbeat"),
                lambda d: d["nodes"][0].update(surprise=True)):
            data = copy.deepcopy(good)
            mutate(data)
            with self.assertRaises(ValueError):
                SessionTree.from_dict(data)


if __name__ == "__main__":
    unittest.main()
