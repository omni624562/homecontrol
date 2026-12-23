import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { Toaster } from "@/components/ui/sonner";
import { SecApp } from "@/sec/app";
import { watchTheme } from "@/lib/theme";
import "../index.css";

watchTheme();

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <SecApp />
    <Toaster />
  </StrictMode>,
);
