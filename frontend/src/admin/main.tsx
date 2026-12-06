import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import "../styles.css";
import "./admin.css";
import "../theme/theme.css";
import Admin from "./Admin";

document.documentElement.dataset.theme = matchMedia("(prefers-color-scheme: light)").matches ? "light" : "dark";
createRoot(document.getElementById("root")!).render(<StrictMode><Admin /></StrictMode>);
