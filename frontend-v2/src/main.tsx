import { StrictMode } from "react";
import { createRoot } from "react-dom/client";

import App from "./App";
import DrilldownLab from "./DrilldownLab";
import RendererLab from "./RendererLab";
import "./brand.css";
import "./styles.css";

const params = new URLSearchParams(window.location.search);
const rendererLab = params.has("renderer_lab");
const drilldownLab = params.has("drilldown_lab");

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    {rendererLab ? <RendererLab /> : drilldownLab ? <DrilldownLab /> : <App />}
  </StrictMode>
);
