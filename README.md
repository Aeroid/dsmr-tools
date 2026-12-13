# dsmr-tools

Small Python services around two EasyMeter Q3D electricity meters: one meters the whole
house including the energy fed in by the solar panels, the other one is a private sub meter
for the heat pump. Both have optical (IR) interfaces that are bridged to Ethernet, TCP port
5000, by COM-1 boxes from co-met.info.

The COM-1 boxes have a few issues
([see also](https://github.com/ndokter/dsmr_parser/pull/92#issue-1052354779)). The most
annoying one: **they accept only one TCP connection** and silently refuse any further one.

The scripts here read the DSMR telegram stream once and hand it on to several consumers:

```
EasyMeter Q3D ─IR─ COM-1 :5000 ──> tcp-tee-crc.py :5001 ──┬──> Home Assistant (DSMR integration)
                                                          ├──> dsmr2mqtt.py ──> MQTT broker / Home Assistant
                                                          └──> tcp-tee-crc.py -e :5003 ──> evcc (optional)
```

- [Home Assistant](https://www.home-assistant.io/integrations/dsmr) reads from a
  `tcp-tee-crc.py` instance instead of the COM-1 box.
- [evcc](https://evcc.io/) can read from an instance in evcc mode, which rewrites the telegrams
  so that the [GotSmart](https://github.com/basvdlei/gotsmart) parser used by evcc accepts
  them ([see also](https://github.com/evcc-io/evcc/issues/11772)). Alternatively evcc can take
  the meter values from MQTT or Home Assistant; that is how it is used here now, so there is
  no systemd unit for evcc mode any more.
- `dsmr2mqtt.py` publishes the readings to MQTT, with Home Assistant MQTT discovery.

Nothing fancy. Requires Python 3; `dsmr2mqtt.py` additionally needs `paho-mqtt` and `pyyaml`.

## tcp-tee-crc.py

    usage: tcp-tee-crc.py [-h] [-c] [-w] [-e] remotehost remoteport serverport

    positional arguments:
      remotehost   host to read from
      remoteport   TCP port to read from
      serverport   TCP port to serve from

    options:
      -h, --help   show this help message and exit
      -c, --crc    Enable CRC mode and remove any junk
      -w, --watt   normalize values on Watts
      -e, --evcc   Enable EVCC mode (https://github.com/evcc-io/evcc/issues/11772)

Connects to `remotehost:remoteport` and accepts any number of clients on `serverport`
(all interfaces). Each client gets the latest telegram and every further one. If the
connection to the source drops, it reconnects every 5 seconds.

### Examples

    python3 tcp-tee-crc.py 192.168.180.98 5000 5002

Forwards the telegrams untouched, including any junk they contain or are padded with.

    python3 tcp-tee-crc.py 192.168.180.98 5000 5002 --crc

Removes the junk and appends a CRC16 to each telegram.

    python3 tcp-tee-crc.py 127.0.0.1 5001 5003 --evcc

Evcc mode (implies `--crc`) modifies the telegrams for GotSmart:
- marks the identification line with ` evcc`,
- turns negative consumption (`1.7.0`) into positive production (`2.7.0`),
- converts the power values from W to kW (with `-w` they stay in W),
- removes the `*255` from the OBIS codes,
- adds a CRC16.

The example reads from another `tcp-tee-crc.py` instance, so the COM-1 box keeps a single
connection.

## dsmr2mqtt.py

    usage: dsmr2mqtt.py [-h] [-v] [-c CONFIG] host port

    positional arguments:
      host                  TCP host to read DSMR from
      port                  TCP port to read DSMR from

    options:
      -h, --help            show this help message and exit
      -v, --verbose         Enable verbose output
      -c CONFIG, --config CONFIG
                            Load config from (default dsmr2mqtt_config.yaml)

Reads the DSMR telegrams of an EasyMeter Q3D from a TCP port (typically a `tcp-tee-crc.py`
instance), publishes them as JSON to `<topic>/EasyMeter_<serial>/state` and announces the
sensors via [Home Assistant MQTT discovery](https://www.home-assistant.io/integrations/mqtt/#mqtt-discovery)
(`homeassistant/sensor/EasyMeter_<serial>/<sensor>/config`, retained).

### Configuration

The configuration is read from `dsmr2mqtt_config.yaml` in the working directory, or from
the file given with `-c`. Copy `dsmr2mqtt_config.example.yaml` and fill in your broker.
The real config holds the password and is ignored by git.

| Key | Default | Meaning |
|---|---|---|
| `mqtt_broker_address` | – | Host name or IP of the MQTT broker |
| `mqtt_username`, `mqtt_password` | – | Broker credentials |
| `client` | – | Source type, `tcp` |
| `topic` | – | Base topic, e.g. `DS18/GRID/EasyMeterQ3D` |
| `mqtt_broker_port` | `1883`, or `8883` with TLS | Port of the MQTT broker |
| `mqtt_tls` | `true` if `mqtt_tls_ca` is set, otherwise `false` | Enables MQTT over TLS. An explicit `false` disables TLS even if `mqtt_tls_ca` is set. |
| `mqtt_tls_ca` | – | Path to a custom CA certificate file. Without it, the system CA certificates are used. |

The TLS keys work the same as in [stecagrid_rs485](https://github.com/Aeroid/stecagrid_rs485).
With TLS the broker certificate is always verified. Without any of the TLS keys the service
connects unencrypted on port 1883.

    mqtt_broker_address: 'broker.example.org'
    mqtt_tls: true

### Example

    python3 dsmr2mqtt.py 127.0.0.1 5002

## Test tools

### dsmr_from_file.py

    python3 dsmr_from_file.py heat.dsmr

Reads the DSMR telegrams stored in a file and prints them.

### dsmr_server_from_file.py

    python3 dsmr_server_from_file.py [-c] port file
    python3 dsmr_server_from_file.py 4002 heat.dsmr

Reads the DSMR telegrams stored in a file, accepts connections on the given port and serves
them round-robin, one every 2 seconds, to emulate a meter. `-c` appends a CRC16.

The `*.dsmr` files are recorded sample telegrams: `power.dsmr` (house), `heat.dsmr`
(heat pump), `pv.dsmr` (house while feeding in, negative `1.7.0`) and
`IS.dsmr`, a standard DSMR telegram of a different meter type (with CRC) for comparison.

## systemd units

The units run the scripts as services; adjust `WorkingDirectory`, `User` and the Python
path (here a virtualenv) to your setup, copy them to `/etc/systemd/system/` and enable them
with `systemctl enable --now <unit>`.

| Unit | Runs |
|---|---|
| `dsmr-power.service` | `tcp-tee-crc.py` for the house meter, serves port 5001 |
| `dsmr-heat.service` | `tcp-tee-crc.py` for the heat pump meter, serves port 5002 |
| `dsmr2mqtt.service` | `dsmr2mqtt.py` for the house meter (port 5001) |
| `dsmr2mqtt2.service` | `dsmr2mqtt.py` for the heat pump meter (port 5002) |

## License

MIT, see [LICENSE](LICENSE).
