import json
import os

import paho.mqtt.client as mqtt


class Bus:
    """Keeps the last reading of every zone and publishes set points."""

    def __init__(self):
        self.readings = {}
        self.client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id="climate-tools")
        self.client.username_pw_set(os.environ["MQTT_USER"], os.environ["MQTT_PASSWORD"])
        self.client.on_connect = lambda client, *_: client.subscribe("gh/+/reading")
        self.client.on_message = self._keep
        self.client.connect_async(os.environ.get("MQTT_HOST", "mqtt.example.com"), 1883)
        self.client.loop_start()

    def _keep(self, client, userdata, message):
        try:
            self.readings[message.topic.removesuffix("/reading")] = json.loads(message.payload)
        except ValueError:
            pass

    def publish(self, topic: str, value: dict) -> None:
        self.client.publish(topic, json.dumps(value), qos=1, retain=True).wait_for_publish(5)
