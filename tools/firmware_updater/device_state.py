import enum

from spektralwerk_scpi_client.exceptions import SpektralwerkError
from tools.firmware_updater.spektralwerk_core_bootloader import (
    SpektralwerkCoreBootloader,
)


class SpektralwerkState(enum.Enum):
    BOOTLOADER = "bootloader"
    APPLICATION = "application"
    UNKNOWN = "unknown"

    @classmethod
    def get_current_state(cls, client: SpektralwerkCoreBootloader, attempts=3):
        """
        Detect the current context of Spektralwerk Core
        """
        for _ in range(attempts):
            try:
                state = client.get_state()
                if state is None:
                    client.report("Current state is unknown. Retry.", detail=True, error=True)
                    continue
                break
            except SpektralwerkError:
                state = None
        else:
            state = None

        response = {
            client.STATE_BOOTLOADER: cls.BOOTLOADER,
            client.STATE_APPLICATION: cls.APPLICATION,
            None: cls.UNKNOWN,
        }[state]
        client.report(f"Current Spektralwerk state is: {response.value}", detail=True)
        return response

    def switch_to_state(self, spektralwerk: SpektralwerkCoreBootloader):
        current_state = self.get_current_state(spektralwerk)
        wanted_state = self

        if current_state is SpektralwerkState.UNKNOWN:
            spektralwerk.report(
                f"Cannot switch to {wanted_state.value} because the current device state is unknown.",
                error=True,
            )
            return False
        if current_state is wanted_state:
            return True

        # Both transitions wait for the target interface to respond.
        self._switch_state_incrementally(current_state, wanted_state, spektralwerk)
        spektralwerk.report(
            f"Switched from {current_state.value} to {wanted_state.value}.",
            detail=True,
        )
        return True

    @classmethod
    def _switch_state_incrementally(
        cls,
        current_state: "SpektralwerkState",
        target_state: "SpektralwerkState",
        spektralwerk: SpektralwerkCoreBootloader,
    ):
        spektralwerk.report(
            f"Trying to switch from {current_state.value} to {target_state.value}.",
            detail=True,
        )
        if current_state is cls.APPLICATION:
            if target_state is cls.BOOTLOADER:
                # switch from application state to bootloader state
                spektralwerk.enter_bootloader()
        elif current_state is cls.BOOTLOADER:
            if target_state is cls.APPLICATION:
                spektralwerk.exit_bootloader()
        else:
            error_msg = f"I have no idea how to switch from '{current_state}' to {target_state}."
            raise NotImplementedError(error_msg)
