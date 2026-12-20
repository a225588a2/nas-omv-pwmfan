# nas-omv-pwmfan

Personal maintained edition of `openmediavault-pwmfan` for OpenMediaVault 8 (Debian 13), forked from [Ashcal9669/openmediavault-pwmfan](https://github.com/Ashcal9669/openmediavault-pwmfan) under **GPL-3.0**.

The Debian package name intentionally remains `openmediavault-pwmfan` so upgrades over upstream `8.0.1-5` apply cleanly in place.

## Key Improvement: Active-Low PWM Output Inversion (`pwm_invert`)

Upstream assumes Active-High PWM (`100%` duty cycle = full speed). For hardware controllers or fan wiring that use Active-Low PWM (`0%` duty cycle = full speed, `100%` = stop/minimum), users previously had to invert their temperature curve and set `failsafe_speed` to `0%`.

Version `8.1.0-1` adds a **software** `pwm_invert` option (`Invert PWM output (Active-Low)`) that computes:

```text
duty_percent = 100 - logical_speed   (when pwm_invert = true)
duty_cycle   = int((duty_percent / 100.0) * period)
```

- Works reliably even on PWM drivers that do not support sysfs `polarity`.
- Applies consistently to both normal temperature control and `failsafe_speed` (both runtime sensor loss and service stop).
- Keeps `/run/openmediavault-pwmfan-status.json` and the OMV Dashboard showing the **logical** fan speed (`speed`), while also recording `pwm_invert` and physical `pwm_duty_percent` for debugging.
- Defaults to `false` (`0`) so upgrading from `8.0.1-5` never flips fan behavior unexpectedly.

### Migrating an Inverted Workaround Curve

After installing `8.1.0-1` and applying changes in the OMV WebUI (**Services → PWM Fan → Settings**):

1. Enable **Invert PWM output (Active-Low)**.
2. Convert your inverted curve back to a normal monotonic curve (example):
   - Old workaround (`pwm_invert = false`): `temp1/2/3 = 25/30/40`, `speed1/2/3/4 = 90/70/35/0`, `failsafe_speed = 0`
   - New normal curve (`pwm_invert = true`): `temp1/2/3 = 25/30/40`, `speed1/2/3/4 = 10/30/65/100`, `failsafe_speed = 100`
3. Save and apply changes. Check `journalctl -u openmediavault-pwmfan -n 10` to confirm both logical speed and inverted physical duty cycle.

## Testing

```bash
python3 -m unittest discover -s tests -v
```

## Build

Standalone build (works without `debhelper`):

```bash
# Build into build/openmediavault-pwmfan_<version>_all.deb
./scripts/build_deb.sh

# Build and publish into docs/ with updated Packages, Packages.gz, and Release
./scripts/build_deb.sh --publish-docs
```

Standard Debian build (requires `debhelper >= 13`):

```bash
dpkg-buildpackage -b -us -uc
```

## Install on OMV 8

Direct `.deb` installation:

```bash
sudo dpkg -i openmediavault-pwmfan_8.1.0-1_all.deb
```

Optional GitHub Pages APT repository (enable Settings → Pages → Deploy from `/docs` on `a225588a2/nas-omv-pwmfan`):

```text
deb [trusted=yes] https://a225588a2.github.io/nas-omv-pwmfan ./
```

```bash
sudo apt update
sudo apt install openmediavault-pwmfan
```

If it does not appear in the OMV Plugins UI, run:

```bash
sudo omv-salt deploy run apt
```

## License

GPL-3.0 (see `LICENSE` and `debian/copyright`).
