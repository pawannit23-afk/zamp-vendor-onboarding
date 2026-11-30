"""Unit tests for SQLite duplicate detection (TEST 4 & TEST 10)."""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from database import init_db, promote_application_to_vendor, upsert_application
from modules.duplicate_detector import check_duplicates


def test_duplicate_gstin_and_repeated_application(tmp_path):
    test_db = str(tmp_path / "test_dup.db")
    init_db(test_db)

    # Insert and promote an approved vendor
    upsert_application(
        {
            "application_id": "APP-001",
            "legal_name": "Infosense Technologies Pvt Ltd",
            "gstin": "29AABCI9921K1Z3",
            "pan": "AABCI9921K",
            "status": "APPROVED",
        },
        db_path=test_db,
    )
    promote_application_to_vendor("APP-001", db_path=test_db)

    # Exact duplicate GSTIN -> FAIL
    res_dup = check_duplicates("APP-002", "Infosense Technologies Pvt Ltd", "29AABCI9921K1Z3", "AABCI9921K", db_path=test_db)
    assert res_dup["result"] == "FAIL"
    assert res_dup["is_confirmed_duplicate"] is True

    # Repeated pending application -> WARNING
    upsert_application(
        {
            "application_id": "APP-003",
            "legal_name": "Unique Corp Pvt Ltd",
            "gstin": "29AABCU1111K1Z5",
            "pan": "AABCU1111K",
            "status": "PENDING",
        },
        db_path=test_db,
    )
    res_rep = check_duplicates("APP-004", "Unique Corp Pvt Ltd", "29AABCU1111K1Z5", "AABCU1111K", db_path=test_db)
    assert res_rep["result"] == "WARNING"
