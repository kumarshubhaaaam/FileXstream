import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import App from "./App";
import "./styles.css";
import "./cinema-theme.css";
import { warmupMega } from "./lib/mega";

warmupMega(); // registers the Mega streaming worker early so the first Mega video starts instantly
createRoot(document.getElementById("root")!).render(<StrictMode><App /></StrictMode>);
