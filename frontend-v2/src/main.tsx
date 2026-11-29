import { StrictMode } from "react";
import { createRoot } from "react-dom/client";

import App from "./App";
import RendererLab from "./RendererLab";
import "./brand.css";
import "./styles.css";

const rendererLab = new URLSearchParams(window.location.search).has("renderer_lab");

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    {rendererLab ? <RendererLab /> : <App />}
  </StrictMode>
);
