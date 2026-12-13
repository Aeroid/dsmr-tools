# CLAUDE.md — dsmr-tools

Small Python services around DSMR TCP bridges (COM-1 boxes) for EasyMeter Q3D electricity
meters: they read the telegram stream once and distribute it to several consumers
(Home Assistant, evcc, MQTT). User-facing documentation → `README.md`.

Local, private notes (deployment, open items) may exist in `CLAUDE.local.md` (not in git).

## Files

- `tcp-tee-crc.py` — the distributor. Options: `-c` CRC16 + junk removal, `-e` evcc/GotSmart
  format (implies `-c`), `-w` keep power values in W in evcc mode. Replaces the former
  `tcp-tee.py` (= `tcp-tee-crc.py` without `-c`).
- `dsmr2mqtt.py` — publishes readings as JSON to `<topic>/EasyMeter_<serial>/state` and
  announces sensors via Home Assistant MQTT discovery. Config `dsmr2mqtt_config.yaml`
  (optional TLS keys `mqtt_tls`, `mqtt_tls_ca`, `mqtt_broker_port`, same semantics as in
  stecagrid_rs485).
- `dsmr_from_file.py`, `dsmr_server_from_file.py` (`port file`) — test tools; `*.dsmr` are
  recorded sample telegrams.
- `*.service` — systemd units as deployed by the author; paths/users are setup-specific.

## Conventions

- Telegrams are handled as `latin1` throughout.
- Keep `README.md` in sync with the argparse options and config keys.
- ⚠️ `dsmr2mqtt_config.yaml` holds the MQTT password and is gitignored; only
  `dsmr2mqtt_config.example.yaml` is versioned. Never commit credentials or private data.

## Gotchas

- **The COM-1 IR-to-TCP bridges accept only one TCP connection**; further connections are
  silently refused. That is why everything reads from a `tcp-tee-crc.py` instance, never
  directly from the bridge — including a second `tcp-tee-crc.py -e`, which reads from the first.
- EasyMeter Q3D reports feed-in as **negative** `1-0:1.7.0`; GotSmart/evcc expects a positive
  `1-0:2.7.0` and OBIS codes without `*255`, hence evcc mode.
