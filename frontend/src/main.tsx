import "@openuidev/react-ui/index.css";
import "./styles.css";
import React from "react";
import { createRoot } from "react-dom/client";
import App from "./App";
import { isNativeApp } from "./apiBase";

const rootEl = document.getElementById("root");
if (rootEl) {
  createRoot(rootEl).render(
    <React.StrictMode>
      <App />
    </React.StrictMode>
  );
}

if (!isNativeApp() && typeof navigator !== "undefined" && "serviceWorker" in navigator) {
  window.addEventListener("load", () => {
    navigator.serviceWorker.register("/sw.js").catch(() => {});
  });
}
