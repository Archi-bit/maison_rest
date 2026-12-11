from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from threading import Barrier

from django.db import close_old_connections, connection
from django.test import TransactionTestCase
from django.utils import timezone

from apps.reservations.models import Reservation, Table
from apps.reservations.services import ReservationConflict, confirm_reservation


class ReservationConcurrencyTest(TransactionTestCase):
    def test_only_one_concurrent_confirmation_for_a_slot_succeeds(self):
        table = Table.objects.create(number=1)
        starts_at = timezone.now() + timedelta(hours=1)
        reservations = Reservation.objects.bulk_create([
            Reservation(
                table=table, guest_name=guest_name, party_size=2,
                starts_at=starts_at, ends_at=starts_at + timedelta(hours=1),
            )
            for guest_name in ("Мария", "Камила")
        ])
        barrier = Barrier(2)

        def confirm(reservation_id):
            close_old_connections()
            try:
                barrier.wait(timeout=10)
                confirm_reservation(reservation_id)
            except ReservationConflict:
                return False
            finally:
                connection.close()
            return True

        with ThreadPoolExecutor(max_workers=2) as executor:
            pending = [executor.submit(confirm, item.pk) for item in reservations]
            self.assertCountEqual(
                [attempt.result(timeout=15) for attempt in pending], [True, False]
            )
        self.assertCountEqual(
            Reservation.objects.values_list("status", flat=True),
            [Reservation.Status.CONFIRMED, Reservation.Status.PENDING],
        )
