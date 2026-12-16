import React from "react";
import { createRoot } from "react-dom/client";
import { App } from "./App";
import "./theme.css";
import "./styles.css";
import "./components.css";
import "./modules.css";

const root = document.getElementById("root");
if (!root) throw new Error("Không tìm thấy phần tử root của ứng dụng.");
createRoot(root).render(
  <React.StrictMode>
    <App />
  </React.StrictMode>,
);
