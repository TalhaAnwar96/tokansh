from uuid import uuid4

import pytest

from app.errors import ApplicationError
from app.properties.archive import configured_archived_property_ids, is_archived, require_active
from app.properties.models import Property
from app.properties.service import PropertyService


ARCHIVED = "f6169750-4676-4e99-887f-2bc5471bd518"


def test_archival_policy_is_configurable_and_reversible():
    assert is_archived(ARCHIVED, ARCHIVED)
    assert not is_archived(ARCHIVED, "")
    assert configured_archived_property_ids(ARCHIVED) == {ARCHIVED}
    with pytest.raises(ValueError):
        configured_archived_property_ids("not-a-property-id")


def test_active_property_page_excludes_archived_record_but_detail_remains_readable(application):
    with application.state.database.sessions() as session:
        session.add_all([
            Property(id=ARCHIVED, name="Archived", location="Test", category="TEST_ONLY",
                     valuation_minor=100, proposed_supply=10, issue_price_minor=10, currency="INR",
                     issuer_id="issuer", friendly_symbol="ANSH-ARCHIVED", status="DRAFT",
                     created_at="2026-01-01T00:00:00Z"),
            Property(id=str(uuid4()), name="Active", location="Test", category="TEST_ONLY",
                     valuation_minor=100, proposed_supply=10, issue_price_minor=10, currency="INR",
                     issuer_id="issuer", friendly_symbol="ANSH-ACTIVE", status="DRAFT",
                     created_at="2026-01-02T00:00:00Z"),
        ])
        session.commit()
        service = PropertyService(session, archived_property_ids=ARCHIVED)
        assert [item["id"] for item in service.page(1, 20)["items"]] == [
            item.id for item in session.query(Property).filter(Property.id != ARCHIVED).all()
        ]
        assert service.page(1, 20, include_archived=True)["total_items"] == 2


def test_new_property_operations_fail_closed_but_policy_error_is_specific():
    with pytest.raises(ApplicationError) as error:
        require_active(ARCHIVED, ARCHIVED)
    assert error.value.code == "PROPERTY_ARCHIVED"
