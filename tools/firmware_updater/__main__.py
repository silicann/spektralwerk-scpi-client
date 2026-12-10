import argparse
import enum
import sys
import time

from spektralwerk_scpi_client.exceptions import SpektralwerkError
from tools.firmware_updater.device_state import SpektralwerkState
from tools.firmware_updater.spektralwerk_core_bootloader import (
    SpektralwerkCoreBootloader,
)


class SpektralwerkAction(enum.Enum):
    ENTER_BOOTLOADER = "enter-bootloader"
    ENTER_APPLICATION = "enter-application"
    UPLOAD_APPLICATION = "upload-application"
    FIRMWARE_VERSION = "get-firmware-version"
    EMERGENCY_RESET = "reset-lost-device"

    def execute(self, spektralwerk: SpektralwerkCoreBootloader, args):
        # enter and stay in bootloader context
        if self is self.ENTER_BOOTLOADER:
            result = SpektralwerkState.BOOTLOADER.switch_to_state(spektralwerk)
            if result:
                spektralwerk.report("Spektralwerk is now in bootloader context.")
            return result

        # enter application context
        if self is self.ENTER_APPLICATION:
            result = SpektralwerkState.APPLICATION.switch_to_state(spektralwerk)
            if result:
                spektralwerk.report("Spektralwerk is now in application context.")
            return result

        # upload new application
        if self is self.UPLOAD_APPLICATION:
            upload_file = args.upload_file
            if upload_file is None:
                spektralwerk.report("Missing '--upload-file' argument for this action.", error=True)
                return False
            # switch to bootloader context to upload an application release
            # in bootloader context, the Spektralwerk is only reachable via default IPv4 address
            # 192.168.0.83.
            if not SpektralwerkState.BOOTLOADER.switch_to_state(spektralwerk):
                spektralwerk.report(
                    "Failed to enter bootloader state before uploading firmware.",
                    error=True,
                )
                return False
            if not spektralwerk.upload_firmware(upload_file):
                return False
            return spektralwerk.reboot_from_bootloader()

        # get the current firmware version using SCPI interface
        # switch to application context if necessary.
        if self is self.FIRMWARE_VERSION:
            if not SpektralwerkState.APPLICATION.switch_to_state(spektralwerk):
                spektralwerk.report(
                    "Failed to enter application context before requesting the firmware version.",
                    error=True,
                )
                return False
            spektralwerk.report(f"Current firmware version: {spektralwerk.get_firmware_version()}")
            return True

        # resets a lost Spektralwerk to factory settings
        # the Spektralwerk must be rebooted while the script runs
        if self is self.EMERGENCY_RESET:
            spektralwerk.report(
                f"Waiting 30 seconds for bootloader at {spektralwerk.BOOTLOADER_IPV4}. Ensure this host can access "
                "192.168.0.0/24, then disconnect and reconnect the device power (PoE)."
            )
            deadline = time.monotonic() + 30
            while time.monotonic() < deadline:
                if spektralwerk.is_bootloader_available(timeout=0.5):
                    spektralwerk.report("Bootloader reached; resetting to factory settings.")
                    return spektralwerk.reset_to_factory_settings()
                time.sleep(min(0.5, max(0, deadline - time.monotonic())))
            spektralwerk.report("Bootloader was not reachable within 30 seconds.", error=True)
            return False
        error_msg = f"Missing implementation for action: {self}"
        raise NotImplementedError(error_msg)


def get_parsed_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(allow_abbrev=False)

    parser.add_argument(
        "--host",
        default="192.168.0.83",
        help="IP address or hostname of the Spektralwerk Core.",
    )
    parser.add_argument(
        "--port",
        default=5025,
        type=int,
        help="SCPI port of the Spektralwerk Core.",
    )
    output = parser.add_mutually_exclusive_group()
    output.add_argument("--quiet", action="store_true", help="Suppress status, progress, and action errors.")
    output.add_argument(
        "--verbose",
        action="store_true",
        help="Show detailed diagnostics as well as normal output.",
    )
    parser.add_argument(
        "--upload-file",
        type=argparse.FileType("rb"),
        help="Filename of a firmware image.",
    )
    parser.add_argument(
        "action",
        choices={item.value for item in SpektralwerkAction},
    )

    return parser.parse_args(argv)


def run(argv: list[str]) -> int:
    args = get_parsed_args(argv)
    spektralwerk = SpektralwerkCoreBootloader(host=args.host, port=5025, verbose=args.verbose, quiet=args.quiet)
    action = SpektralwerkAction(args.action)
    try:
        return 0 if action.execute(spektralwerk, args) else 1
    except SpektralwerkError as exc:
        spektralwerk.report(str(exc), error=True)
        return 1
    except KeyboardInterrupt:
        return 130


def main() -> int:
    return run(sys.argv[1:])


if __name__ == "__main__":
    sys.exit(main())
