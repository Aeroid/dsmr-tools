#!/usr/bin/env python3
# 
# Python service to serve MQTT topics based on DSMR readings from an EasyMeter Q3D
#   Uses tcp port connection to listen for meter data
#   publishes the values to a (sub) topic via MQTT to a broker

import yaml                     # pip3 install pyyaml
import paho.mqtt.client as mqtt #  pip3 install paho-mqtt
import sys
import argparse
import re
import time
import socket
import json
import ssl

sys.stdout.reconfigure(encoding='latin1')

DEBUG = False
config_file = 'dsmr2mqtt_config.yaml'

global state_topic

# EasyMeter via COM-1 Ethernet Gateway
# Q3D Manual (german) https://www.easymeter.com/downloads/products/zaehler/Q3D/Easymeter_Q3D_DE_2016-06-15.pdf
#  - type code on page 8
#  - D0-Specs on page 20
#
# last two lines are added by the COM-1 Ethernet Gateway

EasyMeter_Q3D_Mapping = {
	'1-0:0.0.0*255': 	'eigentumsnummer',
	'1-0:1.8.0*255': 	'bezugsregister',
	'1-0:2.8.0*255': 	'lieferregister',
	'1-0:21.7.0*255': 	'momentanleistung_l1',
	'1-0:41.7.0*255': 	'momentanleistung_l2',
	'1-0:61.7.0*255': 	'momentanleistung_l3',
	'1-0:1.7.0*255': 	'momentanleistung',
	'1-0:96.5.5*255': 	'statusinformation',
	'0-0:96.1.255*255': 'fabriknummer',
}

EasyMeter_Q3D_Name_Mapping = {
'momentanleistung': 'Momentanleistung', 
'momentanleistung_l1': 'Momentanleistung L1', 
'momentanleistung_l2': 'Momentanleistung L2', 
'momentanleistung_l3': 'Momentanleistung L3', 
'bezugsregister': 'Bezugsregister', 
'lieferregister': 'Lieferregister', 
'statusinformation': 'Statusinformation',
}

EasyMeter_Q3D_State_name = [
	'bezugsregister',
	'lieferregister',
	'momentanleistung_l1',
	'momentanleistung_l2',
	'momentanleistung_l3',
	'momentanleistung',
	'statusinformation',
]

EasyMeter_Q3D_State_obis = [
	'1-0:1.8.0*255', 
	'1-0:2.8.0*255',
	'1-0:21.7.0*255',
	'1-0:41.7.0*255',
	'1-0:61.7.0*255',
	'1-0:1.7.0*255',
	'1-0:96.5.5*255',
]

def uom(dsmr_value):
    ast = dsmr_value.find('*') 
    if ast == -1:
        return ''
    return dsmr_value[ast+1:]
    
## https://developers.home-assistant.io/docs/core/entity/sensor/
def sensor_definition(mqtt_client, sn, device_class, state_class, name, value, dev): 
    if value != "":
        topic = 'homeassistant/sensor/EasyMeter_'+sn+'/'+name+'/config'
        sensor = {
            'name': EasyMeter_Q3D_Name_Mapping[name],
            'device_class': device_class,
            'state_class': state_class,
            'state_topic': state_topic,
            'value_template': '{{ value_json.' + name + ' }}',
            'unit_of_measurement': uom(value),
            'unique_id': name + sn,
            'device': dev,
        }
        # 22.11.2026: leere Felder weglassen - HA lehnt state_class '' ab (enum-Sensor
        # Statusinformation darf weder state_class noch unit_of_measurement haben)
        sensor = {k: v for k, v in sensor.items() if v != ''}
        value = json.dumps(sensor, indent=4)
        published = mqtt_client.publish(topic, payload=value, qos=0, retain=True)
        if DEBUG:
            print("MQTT: ", topic, value, " > ", published)
        published.wait_for_publish()            

def ha_configure(mqtt_client, lines):
    global ha_unconfigured
    global state_topic
    if ha_unconfigured:
        ha_unconfigured=False
        ids = [ "EasyMeter"+lines['1-0:0.0.0*255'] ]
        device = { "identifiers" : ids }
        device_full = { "identifiers" : ids }
        device_full["name"] = "Stromzähler"
        device_full["manufacturer"] = "EasyMeter GmbH"
        if lines['ID'] != "":
            (typ, vers) = lines['ID'].split()
            device_full['model'] = typ
            device_full['hw_version'] = vers
        if lines['0-0:96.1.255*255'] != "": 
            device_full['serial_number'] = lines['0-0:96.1.255*255']
            state_topic = config['topic'] + '/EasyMeter_'+device_full['serial_number']+'/state'
        print("state_topic =", state_topic)
        sensor_definition(mqtt_client, device_full['serial_number'], 'power', 'measurement', 'momentanleistung', lines['1-0:1.7.0*255'], device_full)
        sensor_definition(mqtt_client, device_full['serial_number'], 'power', 'measurement', 'momentanleistung_l1', lines['1-0:21.7.0*255'], device)
        sensor_definition(mqtt_client, device_full['serial_number'], 'power', 'measurement', 'momentanleistung_l2', lines['1-0:41.7.0*255'], device)
        sensor_definition(mqtt_client, device_full['serial_number'], 'power', 'measurement', 'momentanleistung_l3', lines['1-0:61.7.0*255'], device)
        sensor_definition(mqtt_client, device_full['serial_number'], 'energy', 'total_increasing', 'bezugsregister', lines['1-0:1.8.0*255'], device)
        if '1-0:2.8.0*255' in lines:
            sensor_definition(mqtt_client, device_full['serial_number'], 'energy', 'total_increasing', 'lieferregister', lines['1-0:2.8.0*255'], device)
        sensor_definition(mqtt_client, device_full['serial_number'], 'enum', '', 'statusinformation', lines['1-0:96.5.5*255'], device)
    return
 
def dsmr_mini_parser(mqtt_client, dsmr_packet):
    dsmr_items = {}
    lines = dsmr_packet.splitlines(keepends=False)
    for line in lines:
        if DEBUG:
            print("dsmr_mini_parser:",line)        
        name = ""
        value = ""
        obis_re = re.search(r'(.+\*255)\((.+)\)', line)
        if obis_re:
            # if obis_re.group(1) in EasyMeter_Q3D_Mapping:
                # name = EasyMeter_Q3D_Mapping[obis_re.group(1)]
            # else:
            name = obis_re.group(1)
            value = obis_re.group(2)
        else: 
            if len(line) > 0:
                if line[0] == '/':
                    name = 'ID'
                    value = line[1:]
                elif line[0] == '!':
                    True
                # elif int(line) > 0:
                    # name = 'SEQUENCE'
                    # value = line
                else:
                    if DEBUG:
                        print("DSMR dropped line:[", line, "]")
        if name != "":
            dsmr_items[name]=value
    ha_configure(mqtt_client, dsmr_items)
    return dsmr_items

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description='Feed MQTT based on DSMR readings from an EasyMeter Q3D')
    parser.add_argument('host', help='TCP host to read DSMR from')
    parser.add_argument('port', help='TCP port to read DSMR from')
    parser.add_argument('-v', '--verbose', action='store_true', help='Enable verbose output')
    parser.add_argument('-c', '--config', help='Load config from (default '+config_file+')')
    args = parser.parse_args()
    DEBUG = args.verbose
    if args.config:
        config_file = args.config
 
    with open(config_file) as file:
        config = yaml.safe_load(file)
        if config:
            if DEBUG:
                print(config) 

            mqtt_client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2)
            if 'mqtt_username' in config:
                mqtt_client.username_pw_set(config['mqtt_username'], password=config['mqtt_password'])
            mqtt_client.reconnect_delay_set(min_delay=1, max_delay=30)
            # MQTT over TLS, same keys as stecagrid_rs485/steca_mqtt.py.
            # An explicit mqtt_tls wins; if it is absent, a CA file enables TLS.
            # Without a CA file the broker is verified against the system CAs.
            mqtt_default_port = 1883
            if config.get('mqtt_tls', 'mqtt_tls_ca' in config):
                mqtt_default_port = 8883
                if 'mqtt_tls_ca' in config:
                    mqtt_client.tls_set(config['mqtt_tls_ca'])
                else:
                    mqtt_client.tls_set_context(ssl.create_default_context(purpose=ssl.Purpose.SERVER_AUTH))
                mqtt_client.tls_insecure_set(False)
            mqtt_broker_port = int(config.get('mqtt_broker_port', mqtt_default_port))
            is_connected = False
            while not is_connected:
                print("MQTT not connected")
                try:
                    mqtt_client.connect(config['mqtt_broker_address'], mqtt_broker_port)
                    is_connected = True
                except Exception as e:
                    print("Can't connect to MQTT Broker (", config['mqtt_broker_address'] ,"):", e)
                    time.sleep(5)            
                
            mqtt_client.loop_start()
            state_topic = config['topic'] + '/state'

            if 'client' in config:
                if config['client'] == 'tcp':
                    try:
                        while True:
                            try:
                                dsmr = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
                                dsmr.connect((args.host, int(args.port)))
                                ha_unconfigured = True
                                while True:
                                    state = {}
                                    datagram = dsmr.recv(4000)                        
                                    # dsmr_packet = dsmr_mini_parser("""/ESY5Q3DB1024 V3.04

# 1-0:0.0.0*255(0272031312565)
# 1-0:1.8.0*255(00066982.7369255*kWh)
# 1-0:2.8.0*255(00025261.5976087*kWh)
# 1-0:21.7.0*255(000210.92*W)
# 1-0:41.7.0*255(000225.08*W)
# 1-0:61.7.0*255(000144.75*W)
# 1-0:1.7.0*255(000580.75*W)
# 1-0:96.5.5*255(80)
# 0-0:96.1.255*255(1ESY1313002565)
# !
# 1260543726

# """)
                                    if len(datagram) == 0:
                                        raise socket.error("Lost connection, receiving zero data.")
                                    dsmr_packet = dsmr_mini_parser(mqtt_client, datagram.decode('latin1'))
                                    for line in EasyMeter_Q3D_State_obis:
                                        name = EasyMeter_Q3D_Mapping[line]
                                        if line in dsmr_packet:
                                            value = dsmr_packet[line]
                                            # MQTT value and topic cannot contain wildcards.
                                            name = re.sub(r'\*', r' ', name)
                                            if line != '1-0:96.5.5*255':
                                                value = float(re.sub(r'\*.*', r'', value))
                                            
                                            if name != "":
                                                state[name]=value
                                    value = json.dumps(state, indent=4)                                  
                                    try:
                                        published = mqtt_client.publish(state_topic, payload=value, qos=0)
                                        if DEBUG:
                                            print("MQTT: ", state_topic, value, " > ", published)
                                        published.wait_for_publish() 
                                    except Exception as e:
                                        print("MQTT failed to publish ", state_topic, value, " > ", published, " Exception: ", e)
                                        while not mqtt_client.is_connected():
                                            print("MQTT: waiting for reconnect ")
                                            time.sleep(5)
                            except socket.error as exc:
                                print("Caught exception socket.error : %s" % exc)
                                dsmr.close()
                                time.sleep(1)
                    except KeyboardInterrupt:
                        print()
                    finally:
                        mqtt_client.loop_stop()
                        dsmr.close()
