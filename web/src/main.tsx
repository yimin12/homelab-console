import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { AnimatePresence, motion, MotionConfig } from "motion/react";
import "./styles.css";
import { Shell } from "./components/Shell";
import { CommandPalette } from "./components/CommandPalette";
import { usePage } from "./lib/router";
import { spring } from "./lib/motion";
import Home from "./pages/Home";
import Ai from "./pages/Ai";
import Infra from "./pages/Infra";
import Agents from "./pages/Agents";

function App() {
  const page = usePage();
  return (
    // reducedMotion="user": transforms are dropped for people who ask the OS for less motion.
    <MotionConfig reducedMotion="user" transition={spring.soft}>
      <Shell>
        <AnimatePresence mode="wait" initial={false}>
          <motion.div
            key={page.id}
            initial={{ opacity: 0, y: 18, scale: 0.99 }}
            animate={{ opacity: 1, y: 0, scale: 1, transition: spring.soft }}
            exit={{ opacity: 0, y: -10, scale: 0.99, transition: { duration: 0.16 } }}
          >
            {page.id === "home" ? <Home /> : page.id === "ai" ? <Ai /> : page.id === "agents" ? <Agents /> : <Infra />}
          </motion.div>
        </AnimatePresence>
      </Shell>
      <CommandPalette />
    </MotionConfig>
  );
}

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <App />
  </StrictMode>,
);
