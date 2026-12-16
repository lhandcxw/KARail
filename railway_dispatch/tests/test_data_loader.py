"""Timetable fields supplied by data sources take precedence over inference."""
import unittest
from unittest.mock import patch

from models import data_loader


class TimetableLoadingTests(unittest.TestCase):
    def test_stop_fields_are_inferred_only_when_absent(self):
        base = dict(station_code="A", station_name="甲", arrival_time="24:00", departure_time="24:01:15")
        rows = [base, dict(base, is_stopped=False), dict(base, stop_duration=0),
                dict(base, is_stopped=True, stop_duration=30)]
        trains = [{"train_id": "X", "schedule": {"stops": rows}}]
        with patch.object(data_loader, "_cache", {}), patch.object(data_loader, "load_trains", return_value=trains):
            stops = data_loader.get_trains_pydantic()[0].schedule.stops
        self.assertEqual([(s.is_stopped, s.stop_duration) for s in stops],
                         [(True, 75), (False, 75), (False, 0), (True, 30)])
        self.assertNotIn("stop_duration", base)
