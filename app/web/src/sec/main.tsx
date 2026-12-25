import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { Toaster } from "@/components/ui/sonner";
import { SecApp } from "@/sec/app";
import { watchTheme } from "@/lib/theme";
import "../index.css";

watchTheme();
document.documentElement.classList.add("sec");  // index.css 裡只給資安中心用的規則（手機上加大可以點的範圍）

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <SecApp />
    <Toaster />
  </StrictMode>,
);
