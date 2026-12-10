# Bootloader Handler

The `firmware_updater` tool provides access to the bootloader and firmware update
of the Spektralwerk. If necessary, a factory reset of a Spektralwerk cen be
triggered as well.

## Network access

- **Application mode:** The updater always connects to SCPI on TCP port `5025`.
  Use `--host` to specify the device's application IP address or hostname
  (default: `192.168.0.83`).
- **Bootloader mode:** The updater uses the fixed address `192.168.0.83`, with
  TCP port `5301` for control and port `5300` for firmware uploads. `--host`
  does not change these endpoints. Make sure the machine running Hatch can
  reach this address through the network connected to the device.

## Actions

The available actions are:

- access bootloader context
- access application context
- get current firmware version
- upload firmware releases
- reset a lost device to factory settings

Use `--quiet` to suppress status messages, upload progress, and action errors, or
`--verbose` to see detailed diagnostics in addition to normal output. The flags
are mutually exclusive. Errors go to stderr; status and progress go to stdout.
In quiet mode, command-line help and argument errors are still displayed, and the
exit status still indicates success or failure.

Additional help can be obtained from `hatch run firmware-updater --help`.

### Access Bootloader Context

```sh
hatch run firmware-updater --host <TARGET_ADDRESS> --verbose enter-bootloader
```

Replace `172.16.42.120` with the device's application address. If the device is
already in bootloader mode, the command succeeds without switching modes.
Otherwise, it requests the switch over SCPI, then polls the bootloader control
port with a 120-second startup deadline and a 5-second socket timeout per probe.
SCPI is unavailable in bootloader mode.

With `--verbose`, you may see a probe time out while the network interface is
starting. `Accessed bootloader context.` confirms that a subsequent probe
succeeded. If all probes fail, check that the machine can reach
`192.168.0.83:5301`.

### Access Application Context

```sh
hatch run firmware-updater --host <TARGET_ADDRESS> --verbose enter-application
```

After the bootloader acknowledges the exit command, the updater polls the
application's SCPI endpoint with `*IDN?`. It exits successfully as soon as the
application responds, without a fixed delay or another bootloader probe. If the
application does not respond before the 80-second startup deadline, the command
exits with an error.

### Retrieve Current Firmware Version

The current Spektralwerk firmware version can be obtained using

```sh
hatch run firmware-updater --host <TARGET_ADDRESS> get-firmware-version
```

### Update Spektralwerk Firmware

The Spektralwerk firmware can be updated.

```sh
hatch run firmware-updater --host <TARGET_ADDRESS> --upload-file <FIRMWARE_FILE> upload-application
```
