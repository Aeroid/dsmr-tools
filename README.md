# dsmr-tools

I use an EasyMeter Q3D for my main energy incl delivery of solar panel generated energy, the second one is a "private" one just to meter my main consumption by a heat pump. Both have IR interfaces which are bridged to ethernet TCP Port 5000 by COM-1 boxes from co-met.info. These COM-1 boxes have a few issues. [see also](https://github.com/ndokter/dsmr_parser/pull/92#issue-1052354779)

One very annoying issue that they only accept one TCP connection. Further connections are simply not accepted. 

Here are few very simple scripts to run services that connect and read the stream of DSMR packets and serve the last one and any any further one to clients that connect to it. This allows multiple clients to consume the DMSR data streams in parallel.

Nothing fancy. My [Home Assistant](https://www.home-assistant.io/integrations/dsmr) is now redirected to receive from this service. 
My [evcc](https://evcc.io/) is connected to a separate instance of the service utilizing a tranformation of the dsmr telegrams to make the suitable for the [GotSmart](https://github.com/basvdlei/gotsmart) parser used by evcc. [see also](https://github.com/evcc-io/evcc/issues/11772)

## tcp-tee-crc.py

    usage: tcp-tee-crc.py [-h] [-c] [-e] remotehost remoteport serverport
    
    DMSR bridge to re-format DSMR suitable for evcc.
    
    positional arguments:
      remotehost  host to read from
      remoteport  TCP port to read from
      serverport  TCP port to serve from

    options:
      -h, --help  show this help message and exit
      -c, --crc   Enable CRC mode and removes any junk
      -e, --evcc  Enable EVCC mode (https://github.com/evcc-io/evcc/issues/11772)

### Example
    python3 tcp-tee-crc.py 192.168.180.98 5000 5002

Connects to 192.168.180.98 port 5000/tcp and accepts connections on port 5002. The telegrams a forwarded untouched, incl all junk they might contain or are padded with.

    python3 tcp-tee-crc.py 192.168.180.98 5000 5003 --evcc

Removes any junk and modifies the telegrams:
- adds CRC16, 
- turns negative consumption (1.7.0) into positive production (2.7.0), 
- removes "*255", 
- turns watts into kilo watts.

## dsmr2mqtt.py

    usage: dsmr2mqtt.py [-h] [-v] [-c CONFIG] host port

Reads DSMR telegrams of an EasyMeter Q3D from a TCP port (typically a `tcp-tee-crc.py`
instance), publishes them as JSON to `<topic>/EasyMeter_<serial>/state` and announces the
sensors via Home Assistant MQTT discovery.

Configuration is read from `dsmr2mqtt_config.yaml` in the working directory (or `-c`).
Copy `dsmr2mqtt_config.example.yaml` and fill in your broker; the real config holds the
password and is ignored by git.

### Example
    python3 dsmr2mqtt.py 127.0.0.1 5002

`dsmr2mqtt2.service` runs it for the heat pump meter (port 5002, fed by `dsmr-heat.service`),
`dsmr2mqtt.service` for the mains meter (port 5001, fed by `dsmr-power.service`).

### MQTT over TLS

Optional keys, the same as in [stecagrid_rs485](https://github.com/Aeroid/stecagrid_rs485):

| Key | Default | Meaning |
|---|---|---|
| `mqtt_broker_port` | `1883`, or `8883` with TLS | Port of the MQTT broker |
| `mqtt_tls` | `true` if `mqtt_tls_ca` is set, otherwise `false` | Enables MQTT over TLS. An explicit `false` disables TLS even if `mqtt_tls_ca` is set. |
| `mqtt_tls_ca` | – | Path to a custom CA certificate file. Without it, the system CA certificates are used. |

The broker certificate is always verified. Without any of these keys the service connects
unencrypted on port 1883 as before.

    mqtt_broker_address: 'broker.example.org'
    mqtt_tls: true

## dsmr_from_file.py

    python3 dsmr_from_file.py heat.dsmr 

Reads DSMR packets stored in a file and outputs them.

## dsmr_server_from_file.py

    python3 dsmr_server_from_file.py heat.dsmr 4002

Reads DSMR packets stored in a file, accepts connections on port 4002 and serves them round-robin to emulate a DSMR source.

