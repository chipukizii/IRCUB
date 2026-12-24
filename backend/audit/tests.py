"""Unit tests for append-only audit event creation."""
from django.contrib.auth import get_user_model
from django.test import TestCase

from audit.models import AuditEvent
from audit.services.events import record_audit_event
from payers.models import Payer


class AuditEventTests(TestCase):
    """Ensure audit snapshots retain an actor and safe entity-state metadata."""

    def test_records_actor_target_and_before_after_snapshots(self):
        """Persist the event's target identity and supplied transition snapshots."""
        user = get_user_model().objects.create_user(username="audit-actor")
        payer = Payer.objects.create(
            payer_type="INDIVIDUAL",
            full_name="Audit Example",
            tin="AUDIT1",
        )

        event = record_audit_event(
            actor=user,
            action="payer.updated",
            entity=payer,
            before={"full_name": "Old Example"},
            after={"full_name": payer.full_name},
            metadata={"source": "unit-test"},
        )

        self.assertEqual(event.actor, user)
        self.assertEqual(event.entity_type, "payers.payer")
        self.assertEqual(event.entity_id, str(payer.pk))
        self.assertEqual(event.before_data, {"full_name": "Old Example"})
        self.assertEqual(event.after_data, {"full_name": "Audit Example"})
        self.assertEqual(event.metadata, {"source": "unit-test"})
        self.assertEqual(AuditEvent.objects.count(), 1)

    def test_anonymous_actor_is_stored_as_null(self):
        """Store automated or anonymous events without inventing a user identity."""
        payer = Payer.objects.create(
            payer_type="INDIVIDUAL",
            full_name="System Example",
            tin="AUDIT2",
        )

        event = record_audit_event(
            actor=None,
            action="payer.imported",
            entity=payer,
        )

        self.assertIsNone(event.actor)
        self.assertEqual(event.before_data, {})
        self.assertEqual(event.after_data, {})
