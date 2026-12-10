import enum

from spektralwerk_scpi_client.exceptions import (
    SpektralwerkConnectionError,
    SpektralwerkError,
)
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
                    client.report(
                        "Current state is unknown. Retry.", detail=True, error=True
                    )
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
        original_state = current_state
        wanted_state = self

        if current_state is SpektralwerkState.UNKNOWN:
            spektralwerk.report(
                f"Cannot switch to {wanted_state.value} because the current device state is unknown.",
                error=True,
            )
            return False
        if current_state is wanted_state:
            return True

        for attempt in range(1, 5):
            try:
                self._switch_state_incrementally(
                    current_state, wanted_state, spektralwerk
                )
            except SpektralwerkConnectionError as exc:
                raise SpektralwerkConnectionError(
                    spektralwerk._host,
                    spektralwerk._port,
                ) from exc
            # enter_bootloader() already waits for a successful bootloader response.
            # An immediate second connection can fail while the device is settling.
            if original_state is self.APPLICATION and wanted_state is self.BOOTLOADER:
                spektralwerk.report(
                    f"Switched from {original_state.value} to {wanted_state.value}.",
                    detail=True,
                )
                return True

            current_state = self.get_current_state(spektralwerk)

            if current_state is wanted_state:
                spektralwerk.report(
                    f"Switched from {original_state.value} to {wanted_state.value} in {attempt} steps.",
                    detail=True,
                )
                return True

        spektralwerk.report(
            f"Could not reach the target state after {attempt} attempts.", error=True
        )
        return False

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
                # switch from bootloader state to application state
                # bootloader mode can be left by rebooting Spektralwerk
                spektralwerk.exit_bootloader()
                # spektralwerk.reboot_from_bootloader()
        else:
            error_msg = f"I have no idea how to switch from '{current_state}' to {target_state}."
            raise NotImplementedError(error_msg)
