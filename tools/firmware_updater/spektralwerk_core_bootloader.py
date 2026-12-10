import json
import os
import socket
import sys
import time
import typing

from spektralwerk_scpi_client.devices import SpektralwerkCore
from spektralwerk_scpi_client.exceptions import (
    SpektralwerkConnectionError,
    SpektralwerkTimeoutError,
)
from spektralwerk_scpi_client.scpi.commands import SCPICommand

# Maximum time to wait for a bootloader command response during normal control requests.
BOOTLOADER_TIMEOUT = 10
# Short timeout used while polling for bootloader availability after a reset/context switch.
BOOTLOADER_DETECT_TIMEOUT = 1
# Delay between bootloader availability probes while waiting for context switches.
BOOTLOADER_POLL_INTERVAL = 0.5
# Delay between SCPI availability probes while waiting for application startup.
APPLICATION_POLL_INTERVAL = 1
# Per raw SCPI socket probe timeout while waiting for application startup.
APPLICATION_DETECT_TIMEOUT = 1
# Minimal SCPI query used to detect whether the application interface is available.
SCPI_IDENTITY_QUERY = "*IDN?\n"
# Maximum time to wait for an optional upload result from legacy-compatible bootloaders.
UPLOAD_RESPONSE_TIMEOUT = 30
# Maximum time to wait for the bootloader network interface after a context switch.
BOOTLOADER_STARTUP_DURATION = 120
# Maximum time to wait for the application to become reachable after a bootloader reboot.
REBOOT_DURATION = 80
MAX_RETRY_ATTEMPTS = 4

DEFAULT_CHUNK_SIZE = 4096
PROGRESS_STEP = 5


class SpektralwerkCoreBootloader(SpektralwerkCore):
    """
    Spektralwerk Core Bootloader class

    The Spektralwerk Core Bootloader class provides additional functionalities:
    - switch between application and bootloader context
    - upload firmware version
    - perform factory reset
    """

    STATE_BOOTLOADER: typing.Literal["bootloader"] = "bootloader"
    STATE_APPLICATION: typing.Literal["application"] = "application"

    BOOTLOADER_IPV4 = "192.168.0.83"
    SPEKTRALWERK_FIRMWARE_UPLOAD_PORT = 5300
    SPEKTRALWERK_BOOTLOADER_PORT = 5301
    FIRMWARE_CHUNK_SIZE = DEFAULT_CHUNK_SIZE

    BOOTLOADER_EXIT_MSG = '{"command": "bootloader-exit"}\n'
    BOOTLOADER_REBOOT_MSG = '{"command": "reboot"}\n'
    BOOTLOADER_HELP_MSG = '{"command": "help"}\n'
    BOOTLOADER_FACTORY_RESET_MSG = '{"command": "factory-reset"}\n'

    def __init__(self, host: str, port: int, *, verbose: bool = False, quiet: bool = False) -> None:
        super().__init__(host, port)
        self.verbose = verbose
        self.quiet = quiet

    def report(
        self,
        message: str = "",
        *,
        detail: bool = False,
        error: bool = False,
        end: str = "\n",
        flush: bool = False,
    ) -> None:
        if self.quiet or (detail and not self.verbose):
            return
        print(message, file=sys.stderr if error else sys.stdout, end=end, flush=flush)

    def is_bootloader_available(
        self, timeout: float = BOOTLOADER_DETECT_TIMEOUT
    ) -> bool:
        """
        Check whether the bootloader control interface responds.
        """
        response = self._send_to_bootloader(
            self.BOOTLOADER_HELP_MSG, timeout=timeout, probe=True
        )
        return response is not None and response.get("success") is True

    def get_state(self) -> typing.Literal["application", "bootloader"] | None:
        """
        Determine the current Spektralwerk state.

        The Spektralwerk cen be in one of two different states. In `application` state, the SCPI
        interface is available, while in `bootloader` state only few selected options are available.

        In a first step, the reachability of the bootloader control interface is checked. If it is
        unavailable, the SCPI interface is checked. If neither application nor bootloader context is
        responding, the device state is not known.

        Returns:
            current Spektralwerk state information
        """
        if self.is_bootloader_available(timeout=BOOTLOADER_TIMEOUT):
            return self.STATE_BOOTLOADER

        self.report(
            f"Bootloader context unavailable on {self.BOOTLOADER_IPV4}:{self.SPEKTRALWERK_BOOTLOADER_PORT}",
            detail=True,
        )
        try:
            # SCPI interface is not available right upon boot of the Spektralwerk. Therefore some additional time is
            # required and the timeout is increased.
            with self.apply_temporary_timeout(30):
                self.get_identity()
        except (SpektralwerkConnectionError, SpektralwerkTimeoutError) as exc:
            self.report(
                f"SCPI interface unavailable on {self._host}:{self._port}: {exc}",
                detail=True,
                error=True,
            )
            return None
        return self.STATE_APPLICATION

    def wait_for_bootloader(self, timeout: float = BOOTLOADER_STARTUP_DURATION) -> None:
        """
        Wait until the bootloader control interface responds.
        The device can reset quickly or slowly depending on network state.
        """
        deadline = time.monotonic() + timeout
        self.report(
            f"Waiting up to {timeout} seconds for bootloader on "
            f"{self.BOOTLOADER_IPV4}:{self.SPEKTRALWERK_BOOTLOADER_PORT}",
            detail=True,
        )
        while time.monotonic() < deadline:
            if self.is_bootloader_available():
                self.report("Accessed bootloader context.", detail=True)
                return
            time.sleep(BOOTLOADER_POLL_INTERVAL * 5)
        raise SpektralwerkConnectionError(
            self.BOOTLOADER_IPV4, self.SPEKTRALWERK_BOOTLOADER_PORT
        )

    def wait_for_application(self, timeout: float = REBOOT_DURATION) -> None:
        """
        Wait until the SCPI application interface responds.

        This replaces the old fixed reboot delay and returns as soon as the application answers a
        minimal raw SCPI identity query. The raw socket probe avoids pyvisa spinning or blocking
        indefinitely while the device is rebooting.
        """
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if self._is_application_available():
                return
            time.sleep(APPLICATION_POLL_INTERVAL)
        raise SpektralwerkConnectionError(self._host, self._port)

    def _is_application_available(self) -> bool:
        """
        Check whether the SCPI application socket answers a minimal identity query.
        """
        try:
            with socket.create_connection(
                (self._host, self._port), timeout=APPLICATION_DETECT_TIMEOUT
            ) as sock:
                sock.settimeout(APPLICATION_DETECT_TIMEOUT)
                sock.sendall(SCPI_IDENTITY_QUERY.encode("ascii"))
                return bool(sock.recv(DEFAULT_CHUNK_SIZE))
        except OSError:
            return False

    def enter_bootloader(self) -> None:
        """
        Enter bootloader context from application context

        A SCPI command is used in the application context to access bootloader context. The
        bootloader context provides additional functions, e.g. factory reset and firmware update.

        While in `bootloader` context, the SCPI interface is disabled and send messages will time
        out.
        """
        message = SCPICommand.SYSTEM_ACTION_BOOTLOADER_ENTER_COMMAND
        try:
            self.report("Switching to bootloader. This may take several seconds.")
            self._request_without_error_check(message=message)
        except (SpektralwerkTimeoutError, SpektralwerkConnectionError):
            # once the bootloader is entered, the existing connection will throw a timeout exception
            # which can be ignored.
            self.report(
                "SCPI interface unavailable while in bootloader context.", detail=True
            )
        self.wait_for_bootloader()

    def exit_bootloader(self) -> None:
        """
        Exit bootloader context and resume with application context
        """
        for attempt in range(1, 5):
            response = self._send_to_bootloader(self.BOOTLOADER_EXIT_MSG)
            if response is not None and response.get("success"):
                self.report(
                    "Leaving bootloader context and switching to application context.",
                    detail=True,
                )
                time.sleep(60)
                return
            if attempt < MAX_RETRY_ATTEMPTS:
                time.sleep(5)
                self.report(
                    f"Leaving bootloader context failed. Retry: {attempt}.",
                    detail=True,
                    error=True,
                )
            else:
                self.report("Leaving bootloader context failed.", error=True)

    def reboot_from_bootloader(self) -> bool:
        """
        Reboot the Spektralwerk from the bootloader context

        Rebooting is device will lead to normal application mode.
        """
        for attempt in range(1, 5):
            response = self._send_to_bootloader(self.BOOTLOADER_REBOOT_MSG)
            if response is not None and response.get("success"):
                self.report("Reboot command was successfully received.", detail=True)
                self.report(
                    "Rebooting to application context. This may take several seconds."
                )
                self.wait_for_application()
                return True
            if attempt < MAX_RETRY_ATTEMPTS:
                time.sleep(5)
                self.report(
                    f"Rebooting from bootloader context failed. Retry: {attempt}.",
                    detail=True,
                    error=True,
                )
            else:
                self.report("Rebooting failed.", error=True)
        return False

    def _send_to_bootloader(
        self,
        message: str,
        timeout: float = BOOTLOADER_TIMEOUT,
        *,
        probe: bool = False,
    ) -> dict[str, typing.Any] | None:
        """
        Send a message to the bootloader context of the Spektralwerk

        Returns:
            dict with at least a "success" key-value pair. The value is a boolean.
        """
        try:
            with socket.create_connection(
                (self.BOOTLOADER_IPV4, self.SPEKTRALWERK_BOOTLOADER_PORT),
                timeout=timeout,
            ) as sock:
                sock.sendall(message.encode("utf8"))
                try:
                    response = sock.recv(self.FIRMWARE_CHUNK_SIZE)
                except TimeoutError:
                    self.report(
                        "No response received before the timeout.",
                        detail=probe,
                        error=True,
                    )
                    return None
                else:
                    if response:
                        return json.loads(response.decode("utf-8", errors="replace"))
                    self.report(
                        "Connection closed without a response.",
                        detail=probe,
                        error=True,
                    )

        except OSError as exc:
            self.report(
                f"TCP connection to bootloader at {self.BOOTLOADER_IPV4}:{self.SPEKTRALWERK_BOOTLOADER_PORT} failed: {exc}",
                detail=probe,
                error=True,
            )
            return {"success": False}
        return None

    def upload_firmware(self, firmware_blob: typing.BinaryIO) -> bool:
        """
        Upload firmware blob.
        """
        if firmware_blob.closed:
            self.report("Firmware file is closed.", error=True)
            return False

        try:
            firmware_blob.seek(0)
            total_size = os.fstat(firmware_blob.fileno()).st_size

            with socket.create_connection(
                (self.BOOTLOADER_IPV4, self.SPEKTRALWERK_FIRMWARE_UPLOAD_PORT)
            ) as sock:
                sock.settimeout(UPLOAD_RESPONSE_TIMEOUT)
                sent = 0
                last_progress = -1
                try:
                    while chunk := firmware_blob.read(self.FIRMWARE_CHUNK_SIZE):
                        sock.sendall(chunk)
                        sent += len(chunk)
                        last_progress = self._print_progress(
                            sent, total_size, last_progress
                        )
                finally:
                    if sent:
                        self.report(flush=True)

                response = self.wait_for_upload_response(sock)
                if response is not None:
                    if response.get("success") is True:
                        self.report("Upload complete")
                        return True
                    self.report(f"Firmware upload failed: {response}", error=True)
                    return False

            self.report("Upload complete without a bootloader status response.")

        except (ConnectionError, TimeoutError) as exc:
            self.report(f"Network error during firmware upload: {exc}", error=True)
            return False
        except OSError as exc:
            self.report(f"Local file or system error: {exc}", error=True)
            return False
        else:
            return True

        finally:
            firmware_blob.close()

    def reset_to_factory_settings(self) -> bool:
        """
        Reset the Spektralwerk to it's default factory settings.

        The factory resets all user and network settings and configurations to their default values.

        Returns:
            boolean value indicating the success of the factory reset
        """

        if self.get_state() == "application":
            self.enter_bootloader()
        response = self._send_to_bootloader(message=self.BOOTLOADER_FACTORY_RESET_MSG)

        return bool(response is not None and response.get("success") is True)

    def wait_for_upload_response(
        self, sock: socket.socket
    ) -> dict[str, typing.Any] | None:
        received_buffer = ""
        while True:
            try:
                response = sock.recv(self.FIRMWARE_CHUNK_SIZE)
            except TimeoutError:
                return None

            if not response:
                return None

            received_buffer += response.decode("utf-8", errors="replace")
            while "\n" in received_buffer:
                line, received_buffer = received_buffer.split("\n", 1)
                line = line.strip()
                if not line:
                    continue
                try:
                    status = json.loads(line)
                except json.JSONDecodeError:
                    self.report(
                        f"Ignoring invalid upload response: {line}",
                        detail=True,
                        error=True,
                    )
                    continue
                if status.get("event") == "complete" or "success" in status:
                    return status

    def _print_progress(self, sent: int, total: int, last_progress: int) -> int:
        percent = 100.0 if total == 0 else min(sent / total * 100, 100.0)
        progress = int(percent // PROGRESS_STEP) * PROGRESS_STEP

        if sent < total and progress <= last_progress:
            return last_progress

        self.report(
            f"\rFirmware upload progress: {percent:.1f}% ({sent}/{total} bytes)",
            end="",
            flush=True,
        )
        return progress
