"""Tests for NarwalCoordinator map refresh logic.

Covers MAP-04 (post-cleaning map refresh) validation gaps:
  - _on_state_update triggers _fetch_missing_map when map_data is None
  - _was_cleaning / _prev_working_status tracks state transitions
  - Return-to-dock transition triggers dock status refresh
"""

from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock

import pytest

# Install HA stubs before any custom_components import
import tests.ha_stubs  # noqa: E402

tests.ha_stubs.install()

from custom_components.narwal.coordinator import NarwalCoordinator  # noqa: E402
from custom_components.narwal.narwal_client import NarwalState  # noqa: E402
from custom_components.narwal.narwal_client.const import WorkingStatus  # noqa: E402


class TestCoordinatorMapRefresh:
    """Tests for coordinator map fetch and state transition detection."""

    def _make_coordinator(self) -> NarwalCoordinator:
        """Create a NarwalCoordinator with mocked hass and entry."""
        mock_hass = MagicMock()
        mock_entry = MagicMock()
        mock_entry.data = {
            "host": "10.0.0.100",
            "port": 9002,
            "device_id": "test_device",
            "product_key": "QoEsI5qYXO",
        }

        coordinator = NarwalCoordinator.__new__(NarwalCoordinator)
        coordinator.hass = mock_hass
        coordinator.config_entry = mock_entry
        coordinator.client = MagicMock()
        coordinator.client.state = NarwalState()
        coordinator.client.get_map = AsyncMock()
        coordinator.client.subscribe_to_topics = AsyncMock()
        coordinator.client.get_status = AsyncMock()
        coordinator._consecutive_failures = 0
        coordinator._max_failures = 5
        coordinator._fast_poll_remaining = 0
        coordinator._listen_task = None
        coordinator._map_fetch_pending = False
        coordinator._last_display_map_resub = 0.0
        coordinator._prev_working_status = WorkingStatus.UNKNOWN
        coordinator.trail = []
        coordinator._trail_last = None
        coordinator._was_cleaning_session = False
        coordinator.swath_quads = []
        coordinator._swath_seen = set()
        coordinator.rail_trail = []
        coordinator.rail_trail_split = 0
        coordinator.lidar_cells = []
        coordinator._lidar_seen = set()
        coordinator._lidar_map_ts = 0
        coordinator.update_interval = None
        coordinator.async_set_updated_data = MagicMock()
        mock_entry.async_create_background_task = MagicMock()
        # Prevent TypeError on display_map dropout check when is_cleaning
        coordinator.client.last_display_map_age = 0.0
        return coordinator

    async def test_missing_map_triggers_fetch(self) -> None:
        """When map_data is None and not already pending, schedule map fetch."""
        coordinator = self._make_coordinator()
        state = NarwalState()
        state.map_data = None  # no map
        state.working_status = WorkingStatus.STANDBY

        coordinator._on_state_update(state)

        assert coordinator._map_fetch_pending is True
        coordinator.config_entry.async_create_background_task.assert_called_once()
        _, fetch, name = coordinator.config_entry.async_create_background_task.call_args.args
        await fetch
        assert "map_fetch" in name
        coordinator.client.get_map.assert_awaited_once_with()
        coordinator.client.subscribe_to_topics.assert_awaited_once_with()

    def test_map_present_no_fetch(self) -> None:
        """When map_data exists, no map fetch is triggered."""
        coordinator = self._make_coordinator()
        state = NarwalState()
        state.map_data = MagicMock()  # map exists
        state.working_status = WorkingStatus.STANDBY

        coordinator._on_state_update(state)

        # No background task should be created for map fetch
        # (there might be other tasks, so check none have "map_fetch" in name)
        for call in coordinator.config_entry.async_create_background_task.call_args_list:
            assert "map_fetch" not in call[0][2]

    def test_map_fetch_not_duplicated(self) -> None:
        """When map fetch is already pending, don't schedule another."""
        coordinator = self._make_coordinator()
        coordinator._map_fetch_pending = True
        state = NarwalState()
        state.map_data = None
        state.working_status = WorkingStatus.STANDBY

        coordinator._on_state_update(state)

        # No new background task created
        coordinator.config_entry.async_create_background_task.assert_not_called()

    @pytest.mark.parametrize("previous", [WorkingStatus.CLEANING, WorkingStatus.CLEANING_ALT])
    async def test_cleaning_to_standby_triggers_dock_refresh(self, previous: WorkingStatus) -> None:
        """Returning to standby from either cleaning state refreshes dock status."""
        coordinator = self._make_coordinator()
        coordinator._prev_working_status = previous
        state = NarwalState()
        state.map_data = MagicMock()  # avoid map fetch
        state.working_status = WorkingStatus.STANDBY

        coordinator._on_state_update(state)

        coordinator.hass.async_create_task.assert_called_once()
        await coordinator.hass.async_create_task.call_args.args[0]
        coordinator.client.get_status.assert_awaited_once_with(full_update=True)
        assert coordinator._prev_working_status == WorkingStatus.STANDBY

    def test_standby_to_cleaning_no_dock_refresh(self) -> None:
        """Transition from STANDBY to CLEANING does NOT trigger dock refresh."""
        coordinator = self._make_coordinator()
        coordinator._prev_working_status = WorkingStatus.STANDBY
        state = NarwalState()
        state.map_data = MagicMock()
        state.working_status = WorkingStatus.CLEANING

        coordinator._on_state_update(state)

        coordinator.hass.async_create_task.assert_not_called()

    async def test_prev_working_status_tracks_transitions(self) -> None:
        """_prev_working_status updates after each _on_state_update call."""
        coordinator = self._make_coordinator()
        state = NarwalState()
        state.map_data = MagicMock()

        # UNKNOWN -> CLEANING
        state.working_status = WorkingStatus.CLEANING
        coordinator._on_state_update(state)
        assert coordinator._prev_working_status == WorkingStatus.CLEANING

        # CLEANING -> STANDBY
        state.working_status = WorkingStatus.STANDBY
        coordinator._on_state_update(state)
        assert coordinator._prev_working_status == WorkingStatus.STANDBY
        coordinator.hass.async_create_task.assert_called_once()
        await coordinator.hass.async_create_task.call_args.args[0]

        # STANDBY -> DOCKED
        state.working_status = WorkingStatus.DOCKED
        coordinator._on_state_update(state)
        assert coordinator._prev_working_status == WorkingStatus.DOCKED

    def test_push_update_resets_fast_poll(self) -> None:
        """Push update during fast polling restores normal polling."""
        coordinator = self._make_coordinator()
        coordinator._fast_poll_remaining = 3

        from custom_components.narwal.coordinator import POLL_INTERVAL

        state = NarwalState()
        state.map_data = MagicMock()
        state.working_status = WorkingStatus.STANDBY

        coordinator._on_state_update(state)

        assert coordinator._fast_poll_remaining == 0
        assert coordinator.update_interval == POLL_INTERVAL
