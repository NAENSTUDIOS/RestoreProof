from __future__ import annotations

import unittest

from app.core import (
    canonical_json,
    chain_digest,
    make_payload,
    normalize_ebs_volume_id,
    payload_digest,
    resolve_nvme_device,
    validate_mount_contract,
)


class CanonicalJsonTests(unittest.TestCase):
    def test_key_order_and_spacing_are_canonical(self):
        self.assertEqual(canonical_json({"b": 2, "a": 1}), '{"a":1,"b":2}')
        self.assertEqual(canonical_json({"a": 1, "b": 2}), '{"a":1,"b":2}')

    def test_payload_is_deterministic(self):
        one = make_payload("00000000-0000-0000-0000-000000000001", 1, "seed")
        two = make_payload("00000000-0000-0000-0000-000000000001", 1, "seed")
        self.assertEqual(one, two)
        self.assertEqual(payload_digest(one), payload_digest(two))

    def test_chain_digest_is_order_sensitive(self):
        self.assertNotEqual(chain_digest([(1, "a"), (2, "b")]), chain_digest([(2, "b"), (1, "a")]))


class NvmeIdentityTests(unittest.TestCase):
    def test_normalizes_hyphenated_ebs_id(self):
        self.assertEqual(normalize_ebs_volume_id("vol-0abc1234"), "vol0abc1234")

    def test_normalizes_nvme_serial(self):
        self.assertEqual(normalize_ebs_volume_id("vol0abc1234"), "vol0abc1234")

    def test_resolves_exactly_one_device(self):
        devices = [("nvme1n1", "vol0abc1234"), ("nvme2n1", "vol0def5678")]
        self.assertEqual(resolve_nvme_device("vol-0abc1234", devices), "/dev/nvme1n1")

    def test_missing_or_ambiguous_device_fails_closed(self):
        with self.assertRaises(ValueError):
            resolve_nvme_device("vol-0abc1234", [("nvme1n1", "vol0def5678")])
        with self.assertRaises(ValueError):
            resolve_nvme_device("vol-0abc1234", [("nvme1n1", "vol0abc1234"), ("nvme2n1", "vol0abc1234")])

    def test_invalid_volume_id_is_rejected(self):
        with self.assertRaises(ValueError):
            normalize_ebs_volume_id("vol-not-a-volume-id")


class MountContractTests(unittest.TestCase):
    def test_valid_mount_contract(self):
        validate_mount_contract(
            pgdata="/pgdata-volume/cluster",
            pgwal="/pgwal-volume/wal",
            pg_wal_symlink_target="/pgwal-volume/wal",
            data_uid=999,
            data_gid=999,
            wal_uid=999,
            wal_gid=999,
            expected_uid=999,
            expected_gid=999,
            data_mode=0o700,
            wal_mode=0o700,
        )

    def test_wrong_owner_fails_closed(self):
        with self.assertRaises(ValueError):
            validate_mount_contract(
                pgdata="/pgdata-volume/cluster",
                pgwal="/pgwal-volume/wal",
                pg_wal_symlink_target="/pgwal-volume/wal",
                data_uid=1000,
                data_gid=1000,
                wal_uid=999,
                wal_gid=999,
                expected_uid=999,
                expected_gid=999,
                data_mode=0o700,
                wal_mode=0o700,
            )

    def test_wrong_wal_symlink_fails_closed(self):
        with self.assertRaises(ValueError):
            validate_mount_contract(
                pgdata="/pgdata-volume/cluster",
                pgwal="/pgwal-volume/wal",
                pg_wal_symlink_target="/tmp/unrelated",
                data_uid=999,
                data_gid=999,
                wal_uid=999,
                wal_gid=999,
                expected_uid=999,
                expected_gid=999,
                data_mode=0o700,
                wal_mode=0o700,
            )

    def test_wrong_permissions_fail_closed(self):
        with self.assertRaises(ValueError):
            validate_mount_contract(
                pgdata="/pgdata-volume/cluster",
                pgwal="/pgwal-volume/wal",
                pg_wal_symlink_target="/pgwal-volume/wal",
                data_uid=999,
                data_gid=999,
                wal_uid=999,
                wal_gid=999,
                expected_uid=999,
                expected_gid=999,
                data_mode=0o755,
                wal_mode=0o700,
            )


if __name__ == "__main__":
    unittest.main()
