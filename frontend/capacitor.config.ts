import type { CapacitorConfig } from "@capacitor/cli";

const config: CapacitorConfig = {
  appId: "io.raypacket.app",
  appName: "RayPacket",
  webDir: "../raypacket/web",
  server: {
    androidScheme: "http",
    cleartext: true,
  },
  android: {
    allowMixedContent: true,
    backgroundColor: "#0b0e12",
  },
  ios: {
    contentInset: "automatic",
    backgroundColor: "#0b0e12",
  },
};

export default config;
