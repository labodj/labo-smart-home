import assert from "node:assert/strict";
import { LaboSmartHomeCoordinator } from "labo-smart-home-coordinator";

// Replay one relay from the starter. The controller performs the local toggle.
const panel = new LaboSmartHomeCoordinator({
  systemConfig: { devices: [{ name: "panel" }] },
  protocol: "json",
});
await panel.start();
try {
  await panel.processMqttMessage({ topic: "homie/5/panel/$state", payload: "ready" });
  await panel.processMqttMessage({
    topic: "LSH/panel/conf",
    payload: { p: 1, v: 3, n: "panel", a: [1], b: [1] },
  });
  for (const packed of [0, 1]) {
    if (packed === 1) console.log("Simulated press of panel/wall_button");
    await panel.processMqttMessage({ topic: "LSH/panel/state", payload: { p: 2, s: [packed] } });
    const device = panel.getDeviceRegistry().panel;
    const light = device.actuatorStates[device.actuatorIndexes[1]];
    assert.equal(light, Boolean(packed));
    console.log(`panel/light ${light ? "ON" : "OFF"}`);
  }
} finally {
  await panel.stop();
}
